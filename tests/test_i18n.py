import json, pathlib, re, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
KEYS = json.loads((ROOT / "i18n" / "en.json").read_text())
SOURCES = "\n".join(p.read_text() for p in list(ROOT.glob("*.qml")) + list(ROOT.glob("*.js")))


class I18n(unittest.TestCase):
    def test_every_string_is_used(self):
        unused = [k for k in KEYS if f'"{k}"' not in SOURCES]
        self.assertEqual(unused, [])

    def test_every_used_key_exists(self):
        used = set(re.findall(r'\bt[nr]?\("([a-zA-Z0-9_.]+)"', SOURCES))
        self.assertEqual(sorted(used - set(KEYS)), [])


if __name__ == "__main__":
    unittest.main()
