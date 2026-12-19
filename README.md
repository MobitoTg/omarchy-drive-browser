# Drive Drop

An Omarchy shell plugin (`mbito.drivedrop`): insert an SD card or USB drive, see its files as
thumbnails, drag one out. MIT licensed.

**Status: milestone M1.** The helper and a thin service layer (`Store.qml`) are done. The panel UI
is M2. `BarWidget.qml` is only a stub showing that a drive is present.

## Layout

- `helper/drivedrop` is a stdlib-only Python helper that talks JSON lines on stdin/stdout.
  - `lib/udisks.py` finds drives via udisks (system disks are never offered), mounts and ejects.
  - `lib/fsview.py` lists a folder (newest first, ties by name descending, folders first).
  - `lib/exifthumb.py` reads the embedded thumbnail out of JPG and CR2 files without decoding the photo.
  - `lib/thumbcache.py` keeps thumbnails in `~/.cache/drivedrop/thumbs`, capped at 200 MB (LRU).
  - `lib/jobs.py` cancellable prioritised jobs; `lib/service.py` ties it together.
- `Store.qml` runs the helper and exposes volumes, listings and thumbnails to QML.
- `tests/` run with `python3 -m unittest discover -s tests`; `tests/bench.py` times 1,200 files.

## Behaviour

- Camera cards (a `DCIM` folder) are mounted read-only; other drives are mounted read-write
  (unless write-protected). A camera card with one picture folder opens straight into it.
- File names from a card are hostile input. The helper has no shell; paths cross the boundary
  only as percent-encoded relative paths, symlinks are never followed, and every name shown goes
  through a sanitiser. QML must render names as `Text.PlainText`.
- Pulled drives cancel their jobs; eject reports which process is holding the drive busy.

## Protocol

Requests `{"id","op",...}` get one `{"id","ok":true,...}` or `{"id","ok":false,"error":{"code","message"}}`.
Ops: `hello refresh mount open list thumbs preview cancel eject shutdown`.
Events: `volumes volume.removed volume.error list.batch thumb`.
A `thumb` result is `ok` (cached JPEG plus orientation and crop), `decode` (the UI decodes the
original itself) or `none` with a `reason`, so the UI can show a glyph.

## Limits in v1

JPG and CR2 only for embedded previews. CR3, NEF, ARW and other raws, plus HEIC and AVIF, get a
glyph. Video thumbnails use `ffmpegthumbnailer` if installed. Single-file drag only, and it is
pointer-only, so keyboard-only users cannot pull files out yet.

## Credits

The udisks rules (which drives to offer, never the system disk) are borrowed from
[omarchy-removable-drives](https://github.com/Wian47/omarchy-removable-drives) by Wian47 (MIT).
The text sanitiser and Quickshell helper pattern come from mbito's Agent Corner plugin.
