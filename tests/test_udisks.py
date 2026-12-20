import unittest

import support  # noqa: F401
import udisks as ud


def drive(removable=False, bus="", power=False, media=True, mediarem=False):
    return {"Drive": {"Removable": removable, "MediaRemovable": mediarem, "ConnectionBus": bus,
                      "CanPowerOff": power, "MediaAvailable": media, "Vendor": "Acme", "Model": "Reader"}}


def block(dev, drv, size=1 << 30, fs=None, mounts=(), usage="filesystem", typ="vfat", label="", uuid="",
          part=False, table=False, ro=False, **b):
    o = {"Block": {"Device": dev, "Drive": drv, "Size": size, "IdUsage": usage, "IdType": typ,
                   "IdLabel": label, "IdUUID": uuid, "ReadOnly": ro, **b}}
    if fs:
        o["Filesystem"] = {"MountPoints": list(mounts)}
    if part:
        o["Partition"] = {}
    if table:
        o["PartitionTable"] = {}
    return o


D = "/org/freedesktop/UDisks2/"


def machine():
    """A laptop with an internal NVMe, a USB-booted-style disk, an SD card in a reader, a LUKS
    stick, an unformatted stick, an empty reader slot, and an unlocked-by-someone-else stick."""
    return {
        D + "drives/nvme": drive(False, ""),
        D + "block_devices/nvme0n1": block("/dev/nvme0n1", D + "drives/nvme", usage="", typ="", table=True),
        D + "block_devices/nvme0n1p1": block("/dev/nvme0n1p1", D + "drives/nvme", fs=1, mounts=["/boot"], part=True),
        D + "block_devices/nvme0n1p2": block("/dev/nvme0n1p2", D + "drives/nvme", fs=1, mounts=["/home"], typ="ext4", part=True),
        # a USB disk the machine is running from: removable on paper, holds /
        D + "drives/bootusb": drive(True, "usb", True),
        D + "block_devices/sdz1": block("/dev/sdz1", D + "drives/bootusb", fs=1, mounts=["/"], typ="ext4", part=True),
        D + "block_devices/sdz2": block("/dev/sdz2", D + "drives/bootusb", fs=1, typ="ext4", part=True, uuid="boot2"),
        # SD card in a USB reader
        D + "drives/sd": drive(True, "usb", True),
        D + "block_devices/sdb": block("/dev/sdb", D + "drives/sd", usage="", typ="", table=True),
        D + "block_devices/sdb1": block("/dev/sdb1", D + "drives/sd", fs=1, label="EOS_DIGITAL<b>", uuid="AAAA-1111", part=True),
        # live installer stick
        D + "drives/iso": drive(True, "usb", True),
        D + "block_devices/sdc1": block("/dev/sdc1", D + "drives/iso", fs=1, mounts=["/run/archiso/bootmnt"], typ="iso9660", part=True),
        # LUKS stick, unformatted stick
        D + "drives/luks": drive(True, "usb", True),
        D + "block_devices/sdd1": block("/dev/sdd1", D + "drives/luks", usage="crypto", typ="crypto_LUKS", uuid="L1", part=True),
        D + "drives/raw": drive(True, "usb", True),
        D + "block_devices/sde": block("/dev/sde", D + "drives/raw", usage="", typ=""),
        # empty card reader slot, loop device, zram
        D + "drives/slot": drive(True, "usb", True, media=False),
        D + "block_devices/sdf": block("/dev/sdf", D + "drives/slot", fs=1),
        D + "block_devices/loop0": block("/dev/loop0", "/", fs=1),
        # eMMC boot area marked removable, like the rest of the chip
        D + "drives/emmc": drive(True, "sdio"),
        D + "block_devices/mmcblk0boot0": block("/dev/mmcblk0boot0", D + "drives/emmc", fs=1),
    }


class Detect(unittest.TestCase):
    def setUp(self):
        self.vols = {v["device"]: v for v in ud.classify(machine())}

    def test_only_real_removable_volumes_are_offered(self):
        self.assertEqual(sorted(self.vols), ["/dev/sdb1", "/dev/sdd1", "/dev/sde"])

    def test_system_disk_never_offered(self):
        for dev in ("/dev/nvme0n1", "/dev/nvme0n1p1", "/dev/nvme0n1p2", "/dev/sdz1", "/dev/sdz2", "/dev/sdc1"):
            self.assertNotIn(dev, self.vols, dev)

    def test_states(self):
        self.assertEqual(self.vols["/dev/sdb1"]["state"], "available")
        self.assertEqual(self.vols["/dev/sdd1"]["state"], "locked")
        self.assertEqual(self.vols["/dev/sde"]["state"], "unsupported")

    def test_label_is_plain_text_and_id_uses_uuid(self):
        v = self.vols["/dev/sdb1"]
        self.assertEqual(v["id"], "uuid:AAAA-1111")
        self.assertEqual(v["label"], "EOS_DIGITAL<b>")      # kept literal: the UI renders it as PlainText

    def test_mounted_and_readonly_flags(self):
        o = machine()
        o[D + "block_devices/sdb1"]["Filesystem"]["MountPoints"] = ["/run/media/u/CARD"]
        v = ud.classify(o, {"/run/media/u/CARD"})[0]
        self.assertEqual((v["state"], v["readonly"], v["mountpoint"]), ("mounted", True, "/run/media/u/CARD"))
        o[D + "block_devices/sdb1"]["Block"]["ReadOnly"] = True
        self.assertTrue(ud.classify(o)[0]["media_readonly"])

    def test_unlocked_luks_hides_the_locked_wrapper(self):
        o = machine()
        o[D + "block_devices/dm-0"] = block("/dev/mapper/x", "/", fs=1, typ="ext4", uuid="inner",
                                            CryptoBackingDevice=D + "block_devices/sdd1")
        devs = {v["device"] for v in ud.classify(o)}
        self.assertNotIn("/dev/sdd1", devs)
        self.assertIn("/dev/mapper/x", devs)


class CardReaders(unittest.TestCase):
    def test_known_by_name_or_media(self):
        for vendor, model in (("FNK TECH", "USB CARD READER"), ("Generic", "SD/MMC"), ("Generic-", "SD/MMC/MS PRO"),
                              ("Generic", "Compact Flash"), ("", "STORAGE_READER"), ("Generic", "MassStorage Reader")):
            self.assertTrue(ud.is_card_reader({"Vendor": vendor, "Model": model}), model)
        self.assertTrue(ud.is_card_reader({"MediaCompatibility": ["flash_sd"]}))
        for vendor, model in (("SanDisk", "Ultra"), ("Kingston", "DataTraveler 3.0"), ("Samsung", "PSSD T7"), ("", "")):
            self.assertFalse(ud.is_card_reader({"Vendor": vendor, "Model": model, "MediaCompatibility": ["thumb"]}), model)

    def test_a_drive_once_seen_empty_is_a_reader(self):
        real, state = ud.decode_managed, {}
        ud.decode_managed = lambda _: state["o"]
        try:
            u = ud.Udisks(runner=lambda args, t: (0, "{}", ""))
            o = {D + "drives/x": drive(True, "usb", True, media=False),
                 D + "block_devices/sdb1": block("/dev/sdb1", D + "drives/x", fs=1, uuid="C1", part=True)}
            o[D + "drives/x"]["Drive"]["Model"] = "Plain"
            state["o"] = o
            self.assertEqual(u.snapshot(), [])
            o[D + "drives/x"]["Drive"]["MediaAvailable"] = True
            self.assertTrue(u.snapshot()[0]["card_reader"])
            state["o"] = {}                                         # unplugged: forgotten
            u.snapshot()
            state["o"] = o
            self.assertFalse(u.snapshot()[0]["card_reader"])
        finally:
            ud.decode_managed = real


class Decisions(unittest.TestCase):
    def test_readonly_decision(self):
        self.assertTrue(ud.decide_mount_readonly(camera=True))
        self.assertFalse(ud.decide_mount_readonly(camera=False))
        self.assertTrue(ud.decide_mount_readonly(camera=False, media_readonly=True))     # write-protect switch

    def test_error_classification(self):
        c = ud.classify_error
        self.assertEqual(c("Error mounting /dev/sdb1: ... wrong fs type, bad option")[0], "unsupported")
        self.assertEqual(c("GDBus.Error:org.freedesktop.UDisks2.Error.DeviceBusy: target is busy")[0], "busy")
        self.assertEqual(c("Error: GDBus.Error:org.freedesktop.UDisks2.Error.NotAuthorizedCanObtain")[0], "denied")
        self.assertEqual(c("Error looking up object for device /dev/sdb1")[0], "failed")
        self.assertEqual(c("Object /dev/sdq not found")[0], "gone")
        self.assertEqual(c("")[0], "failed")

    def test_ro_mountinfo_parse(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w") as t:
            t.write("1 2 8:17 / /run/media/u/MY\\040CARD ro,nosuid,relatime - vfat /dev/sdb1 ro\n"
                    "3 2 8:33 / /run/media/u/RW rw,nosuid - vfat /dev/sdc1 rw\n")
            t.flush()
            self.assertEqual(ud.read_ro_mounts(t.name), {"/run/media/u/MY CARD"})

    def test_device_must_look_like_a_device(self):
        calls = []
        u = ud.Udisks(lambda a, t: calls.append(a) or (0, "", ""))
        for bad in ("-o", "/dev/sdb1; rm", "sdb1", "/etc/passwd"):
            self.assertFalse(u.mount(bad, True)[0])
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
