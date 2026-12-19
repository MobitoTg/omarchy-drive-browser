"""Everything that comes from a card (file names, labels) is hostile text. Clean it before it goes on.

Adapted from the Agent Corner helper (mbito, MIT).
"""
import re

# control characters, plus bidi/direction overrides that can disguise a name
_BAD = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]")
MAX_NAME = 255


def display(s, cap=MAX_NAME):
    """Plain, single-line, valid-UTF-8 text for display. Never used to rebuild a path."""
    if isinstance(s, bytes):
        s = s.decode("utf-8", "replace")
    if not isinstance(s, str):
        return ""
    # os.fsdecode() leaves undecodable bytes as lone surrogates; show them as U+FFFD
    s = "".join("�" if 0xD800 <= ord(c) <= 0xDFFF else c for c in s)
    s = _BAD.sub("", s)
    if len(s) > cap:
        s = s[:cap - 1] + "…"
    return s
