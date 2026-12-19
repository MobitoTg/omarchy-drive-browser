import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "helper", "lib"))
sys.path.insert(0, HERE)

# Keep test runs out of the real log and thumbnail cache.
import tempfile as _tempfile
_SANDBOX = _tempfile.mkdtemp(prefix="drive-browser-tests-")
os.environ["XDG_STATE_HOME"] = os.path.join(_SANDBOX, "state")
os.environ["XDG_CACHE_HOME"] = os.path.join(_SANDBOX, "cache")
