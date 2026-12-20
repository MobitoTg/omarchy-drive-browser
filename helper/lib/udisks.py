"""Find, mount and eject removable volumes through udisks2.

Detection rules (never offer the system disk, skip virtual devices, an eMMC's boot areas, and a
booted installer stick) follow the approach in omarchy-removable-drives by Wian Schoeman (MIT),
re-done here against udisks D-Bus objects instead of lsblk.

Pure parsing (`classify`, `classify_error`, `decide_mount_readonly`) is separate from the
command runner so it can be tested against recorded data.
"""
import json
import os
import re
import subprocess

from sanitize import display

SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/efi", "/home", "/var", "/usr", "/nix", "/nix/store"}
SYSTEM_PREFIXES = ("/run/archiso", "/run/initramfs", "/run/live")   # booted installer / live media
VIRTUAL = re.compile(r"^(zram|loop|ram|dm-|md|sr|fd|mmcblk\d+(boot|rpmb))")
REMOVABLE_BUSES = {"usb", "sdio", "mmc"}
MOUNT_TIMEOUT = 15
IFACE = "org.freedesktop.UDisks2."
READER_MODEL = re.compile(r"\b(card|cf|sd|mmc|multi|storage)[\s_/-]*(card[\s_/-]*)?reader|\breader\b|\bsd[\s_/-]*mmc\b|\bcompact[\s_]?flash\b",
                          re.I)
DEV_RE = re.compile(r"^/dev/[A-Za-z0-9_.+-]+$")


# ---------------------------------------------------------------- decoding

def _unwrap(v):
    t, d = v.get("type"), v.get("data")
    if t == "ay":
        return bytes(d).rstrip(b"\0").decode("utf-8", "surrogateescape")
    if t == "aay":
        return [bytes(x).rstrip(b"\0").decode("utf-8", "surrogateescape") for x in d]
    return d


def decode_managed(doc):
    """`busctl --json=short call ... GetManagedObjects` output -> {path: {iface: {prop: value}}}."""
    out = {}
    data = doc["data"]
    if data and isinstance(data[0], list):
        data = data[0]
    for obj in data:
        for path, ifaces in obj.items():
            out[path] = {i.removeprefix(IFACE): {k: _unwrap(v) for k, v in props.items()}
                         for i, props in ifaces.items()}
    return out


def read_ro_mounts(path="/proc/self/mountinfo"):
    """Mount points that are mounted read-only."""
    ro = set()
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                p = line.split(" ")
                if len(p) > 5 and "ro" in p[5].split(","):
                    ro.add(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), p[4]))
    except OSError:
        pass
    return ro


# ---------------------------------------------------------------- classify

def _drive_of(objs, bpath, depth=0):
    b = objs[bpath].get("Block", {})
    drive = b.get("Drive", "/")
    if drive != "/":
        return drive
    back = b.get("CryptoBackingDevice", "/")      # an unlocked LUKS volume lives on its backing disk
    if back != "/" and back in objs and depth < 4:
        return _drive_of(objs, back, depth + 1)
    return None


def _holds_system(block, fs):
    mps = (fs or {}).get("MountPoints") or []
    return any(m in SYSTEM_MOUNTS or m.startswith(SYSTEM_PREFIXES) for m in mps)


def is_card_reader(drv):
    """A reader outlives its card: powering it off would leave the next card unseen until the reader
    is replugged. udisks says nothing definite, so go by its media types and the model name."""
    if any(str(m).startswith("flash") for m in drv.get("MediaCompatibility") or []):
        return True
    return bool(READER_MODEL.search(f"{drv.get('Vendor', '')} {drv.get('Model', '')}"))


def empty_drives(objs):
    """Drives attached with no medium in them. Only a reader does that; a stick is its own medium."""
    return {p for p, o in objs.items() if "Drive" in o and o["Drive"].get("MediaAvailable") is False}


def classify(objs, ro_mounts=frozenset()):
    """Decoded udisks objects -> list of volumes worth showing. See module doc for the rules."""
    blocks = {p: o for p, o in objs.items() if "Block" in o and "/block_devices/" in p}
    by_drive = {}
    for p in blocks:
        d = _drive_of(objs, p)
        if d:
            by_drive.setdefault(d, []).append(p)

    # blocks that have an unlocked cleartext child are not shown as "locked"
    unlocked = {b["Block"].get("CryptoBackingDevice") for b in blocks.values()}

    vols = []
    for dpath, bpaths in by_drive.items():
        drv = objs.get(dpath, {}).get("Drive")
        if drv is None:
            continue
        if any(_holds_system(blocks[b]["Block"], blocks[b].get("Filesystem")) or
               blocks[b].get("Swapspace", {}).get("Active") for b in bpaths):
            continue                      # the disk the machine runs from, whatever it claims to be
        bus = drv.get("ConnectionBus", "")
        if not (drv.get("Removable") or drv.get("MediaRemovable") or bus in REMOVABLE_BUSES):
            continue
        if not drv.get("MediaAvailable", True):
            continue                      # card reader with no card

        whole = [b for b in bpaths if "Partition" not in blocks[b]]
        mount_peers = [b for b in bpaths if (blocks[b].get("Filesystem") or {}).get("MountPoints")]
        for bp in sorted(bpaths):
            o = blocks[bp]
            b = o["Block"]
            dev = b.get("Device", "")
            if VIRTUAL.match(os.path.basename(dev)) or b.get("HintIgnore") or b.get("HintSystem"):
                continue
            size = b.get("Size", 0)
            if not size or bp in {x for x in unlocked if x}:
                continue
            has_fs = "Filesystem" in o
            if "PartitionTable" in o and not has_fs:
                continue                  # the container, its partitions are the volumes
            usage, fstype = b.get("IdUsage", ""), b.get("IdType", "")
            if "Swapspace" in o or usage == "other":
                continue
            if usage == "crypto":
                state = "locked"
            elif has_fs:
                state = "mounted" if o["Filesystem"].get("MountPoints") else "available"
            else:
                state = "unsupported"     # no filesystem udisks can mount (unknown or unformatted)
            mps = (o.get("Filesystem") or {}).get("MountPoints") or []
            mp = mps[0] if mps else None
            uuid = b.get("IdUUID", "")
            label = display(b.get("IdLabel", ""))
            vols.append({
                "id": ("uuid:" + uuid) if uuid else "dev:" + dev,
                "device": dev,
                "name": label or display(" ".join(x for x in (drv.get("Vendor"), drv.get("Model")) if x)) or os.path.basename(dev),
                "label": label,
                "uuid": uuid,
                "fstype": fstype,
                "size": size,
                "bus": bus,
                "state": state,
                "mountpoint": mp,
                "readonly": bool(b.get("ReadOnly")) or (mp in ro_mounts if mp else False),
                "media_readonly": bool(b.get("ReadOnly")),
                "can_power_off": bool(drv.get("CanPowerOff")),
                "card_reader": is_card_reader(drv),
                "_drive": dpath,
                "_drive_dev": next((blocks[w]["Block"].get("Device") for w in whole), None),
                "_siblings_mounted": len([m for m in mount_peers if m != bp]),
            })
    vols.sort(key=lambda v: v["device"])
    return vols


def public(vol):
    return {k: v for k, v in vol.items() if not k.startswith("_")}


def decide_mount_readonly(camera, media_readonly=False):
    """Camera cards (DCIM present) are mounted read-only; so is any card whose write-protect
    switch is on. Everything else is read-write."""
    return bool(camera or media_readonly)


# ---------------------------------------------------------------- errors

def classify_error(text):
    """udisksctl stderr -> (code, human message). Codes the UI maps to states."""
    t = (text or "").lower()
    if "already mounted" in t:
        return "already_mounted", "Already mounted"
    if "not mounted" in t:
        return "not_mounted", "Not mounted"
    if "busy" in t:
        return "busy", "In use"
    if "notauthorized" in t or "not authorized" in t or "authentication" in t:
        return "denied", "Not allowed to do that"
    if any(s in t for s in ("unknown filesystem", "wrong fs type", "notsupported", "not supported",
                            "unknown file system", "bad superblock")):
        return "unsupported", "This filesystem can't be opened"
    if any(s in t for s in ("no such", "not found", "does not exist", "no block device", "no device")):
        return "gone", "The drive is gone"
    return "failed", display(text.strip().splitlines()[-1] if text and text.strip() else "Failed", 200)


def holders(mountpoint):
    """Processes with files, cwd or root under `mountpoint` -> [{"pid", "name"}]. Reads /proc;
    processes of other users are invisible to us, as they are to fuser."""
    mp = os.fsencode(mountpoint).rstrip(b"/")
    out = {}

    def inside(p):
        return p == mp or p.startswith(mp + b"/")

    try:
        pids = [d for d in os.listdir("/proc") if d.isdigit()]
    except OSError:
        return []
    for pid in pids:
        base = f"/proc/{pid}"
        hit = False
        for link in ("cwd", "root"):
            try:
                if inside(os.readlink(os.fsencode(f"{base}/{link}"))):
                    hit = True
                    break
            except OSError:
                pass
        if not hit:
            try:
                for fd in os.listdir(f"{base}/fd"):
                    try:
                        if inside(os.readlink(os.fsencode(f"{base}/fd/{fd}"))):
                            hit = True
                            break
                    except OSError:
                        pass
            except OSError:
                pass
        if hit:
            try:
                with open(f"{base}/comm", encoding="utf-8", errors="replace") as f:
                    name = display(f.read().strip(), 40)
            except OSError:
                name = "?"
            out[int(pid)] = {"pid": int(pid), "name": name or "?"}
    return sorted(out.values(), key=lambda h: h["pid"])


# ---------------------------------------------------------------- commands

def run(args, timeout=MOUNT_TIMEOUT):
    """-> (returncode, stdout, stderr). No shell; args is always a list."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, "LC_ALL": "C"}, errors="replace")
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as e:
        return 127, "", str(e)


class Udisks:
    def __init__(self, runner=run):
        self.run = runner
        self.seen_empty = set()           # drives once attached without a medium: card readers
        self.last_stderr = ""             # raw text of the last failed unmount, for the log

    def snapshot(self):
        rc, out, err = self.run(["busctl", "--system", "--json=short", "call", "org.freedesktop.UDisks2",
                                 "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager",
                                 "GetManagedObjects"], 10)
        if rc != 0:
            raise OSError("udisks unavailable: " + err.strip()[:120])
        objs = decode_managed(json.loads(out))
        self.seen_empty = {p for p in self.seen_empty if p in objs} | empty_drives(objs)
        vols = classify(objs, read_ro_mounts())
        for v in vols:
            v["card_reader"] = v["card_reader"] or v["_drive"] in self.seen_empty
        return vols

    def mount(self, device, readonly):
        """-> (ok, code, message, mountpoint)."""
        if not DEV_RE.match(device):
            return False, "failed", "bad device", None
        args = ["udisksctl", "mount", "--no-user-interaction", "-b", device]
        if readonly:
            args += ["-o", "ro"]
        rc, out, err = self.run(args, MOUNT_TIMEOUT)
        if rc == 124:
            return False, "timeout", "Mounting took too long", None
        m = re.search(r" at (.+?)\.?\s*$", out.strip())
        if rc == 0:
            return True, "ok", "", m[1] if m else None
        code, msg = classify_error(err or out)
        mm = re.search(r"already mounted at `(.+?)'", err or "")
        return code == "already_mounted", code, msg, mm[1] if mm else None

    def unmount(self, device):
        if not DEV_RE.match(device):
            return False, "failed", "bad device"
        rc, out, err = self.run(["udisksctl", "unmount", "--no-user-interaction", "-b", device], MOUNT_TIMEOUT)
        if rc == 0:
            return True, "ok", ""
        self.last_stderr = display((err or out or "").strip(), 240)
        code, msg = classify_error(err or out)
        return code == "not_mounted", code, msg

    def power_off(self, device):
        if not DEV_RE.match(device or ""):
            return False, "failed", "bad device"
        rc, out, err = self.run(["udisksctl", "power-off", "--no-user-interaction", "-b", device], MOUNT_TIMEOUT)
        if rc == 0:
            return True, "ok", ""
        code, msg = classify_error(err or out)
        return False, code, msg
