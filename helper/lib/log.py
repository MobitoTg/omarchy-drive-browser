"""Helper log: event names, ids and codes only. Never file names or contents."""
import os
import time

_MAX = 256 * 1024


def log_path():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "drivedrop", "helper.log")


def log(event, **kv):
    try:
        p = log_path()
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        if os.path.exists(p) and os.path.getsize(p) > _MAX:
            os.replace(p, p + ".1")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        parts = " ".join(f"{k}={str(v)[:(240 if k == 'stderr' else 60)]!r}" for k, v in kv.items())
        with os.fdopen(fd, "a") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {event} {parts}\n")
    except OSError:
        pass
