"""Exit-test benchmark: thumbnails for a big folder, cold (empty thumbnail cache) then warm.

    python3 tests/bench.py [N]     N files (default 1200), built from real T3i files in ~/Pictures/Adjust

The page cache stays warm (dropping it needs root), so "cold" here means an empty thumbnail cache; a
real card adds its own read latency on top. Runs the real Service, so this includes listing and sorting.
"""
import glob
import json
import os
import shutil
import sys
import tempfile
import threading
import time

import support  # noqa: F401
from service import Service
from thumbcache import Cache


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1200
    src = sorted(glob.glob(os.path.expanduser("~/Pictures/Adjust/*.CR2")) + glob.glob(os.path.expanduser("~/Pictures/Adjust/*.JPG")))
    if not src:
        sys.exit("need real files in ~/Pictures/Adjust")
    tmp = tempfile.mkdtemp(prefix="drive-browser-bench-")
    try:
        d = os.path.join(tmp, "mnt", "DCIM", "100CANON")
        os.makedirs(d)
        for i in range(n):
            s = src[i % len(src)]
            os.link(s, os.path.join(d, f"IMG_{i:04d}{os.path.splitext(s)[1]}")) if _same_dev(s, d) else \
                shutil.copyfile(s, os.path.join(d, f"IMG_{i:04d}{os.path.splitext(s)[1]}"))
        vol = {"id": "uuid:BENCH", "device": "/dev/null", "uuid": "BENCH", "label": "B", "size": 1, "mountpoint": os.path.join(tmp, "mnt")}
        out = []
        svc = Service(lambda line: out.append(json.loads(line)), udisks=object(), cache=Cache(os.path.join(tmp, "cache")),
                      automount=False, workers=4)
        svc.vols["uuid:BENCH"] = vol
        t0 = time.perf_counter()
        items, _ = __import__("fsview").list_dir(vol["mountpoint"], "DCIM/100CANON")
        print(f"files={len(items)} list+sort={time.perf_counter() - t0:.3f}s")
        for label in ("cold", "warm"):
            done, ev = [0], threading.Event()
            t0 = time.perf_counter()
            res = {}
            for it in items:
                svc.pool.submit(1, "uuid:BENCH", None, lambda q=it["q"]: (res.__setitem__(q, svc.thumb(vol, q)), done.__setitem__(0, done[0] + 1), ev.set() if done[0] >= len(items) else None))
            ev.wait(120)
            dt = time.perf_counter() - t0
            ok = sum(1 for r in res.values() if r["status"] == "ok")
            print(f"{label}: {dt:.3f}s  ok={ok}/{len(items)}  cached={sum(1 for r in res.values() if r.get('cached'))}")
        svc.pool.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _same_dev(a, b):
    return os.stat(a).st_dev == os.stat(b).st_dev


if __name__ == "__main__":
    main()
