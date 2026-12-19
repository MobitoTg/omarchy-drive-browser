# Drive Drop

An Omarchy shell plugin (`mbito.drivedrop`): insert an SD card or USB drive, see its files as
thumbnails, drag one out. MIT licensed.

**Status: milestone M2.** The helper, `Store.qml` and the browsing panel are done. Drag-out,
selection, Copy to, the eject flow, tabs and preview are M3/M4; the hooks for them are noted below.

![Camera card](docs/previews/03-camera-grid.png)

## Layout

- `helper/drivedrop` is a stdlib-only Python helper that talks JSON lines on stdin/stdout.
  - `lib/udisks.py` finds drives via udisks (system disks are never offered), mounts and ejects.
  - `lib/fsview.py` lists a folder (newest first, ties by name descending, folders first).
  - `lib/exifthumb.py` reads the embedded thumbnail out of JPG and CR2 files without decoding the photo.
  - `lib/thumbcache.py` keeps thumbnails in `~/.cache/drivedrop/thumbs`, capped at 200 MB (LRU).
  - `lib/jobs.py` cancellable prioritised jobs; `lib/service.py` ties it together.
- `Store.qml` runs the helper and exposes volumes, listings and thumbnails to QML.
- `BarWidget.qml` is the bar icon (only shown while a removable drive exists); `Panel.qml` is the
  keyboard panel; `PanelContent.qml` is the panel body (plain Item, so it can be rendered offscreen),
  built from `Tile`, `Thumb`, `Message`. `Model.js` holds the pure logic (tested under node).
- `tools/preview.sh` renders every state offscreen with synthetic images into `docs/previews/`.
- `tests/` run with `python3 -m unittest discover -s tests`; `tests/bench.py` times 1,200 files.

## Behaviour

- Camera cards (a `DCIM` folder) are mounted read-only; other drives are mounted read-write
  (unless write-protected). A camera card with one picture folder opens straight into it.
- File names from a card are hostile input. The helper has no shell; paths cross the boundary
  only as percent-encoded relative paths, symlinks are never followed, and every name shown goes
  through a sanitiser. QML must render names as `Text.PlainText`.
- Pulled drives cancel their jobs; eject reports which process is holding the drive busy.

## Panel

- A newly inserted drive drops the panel down without taking keyboard focus; click it to type, Esc or
  an outside click closes it. Rescans never reopen it. Settings: `autoDrop` (default on) and
  `alwaysShow` (keep the icon when no drive is present), both switchable from the gear in the card header
  (saved through the shell into this entry of shell.json, applied live).
- The card hangs flush under the bar icon, 340 px wide with two columns, as tall as the folder needs (up to
  75% of the screen, then it scrolls), and slides down out of the bar. See `docs/previews/_mock-vertical.png`.
- A camera card opens into its picture folder; several `DCIM` subfolders show as a plain folder list
  with a breadcrumb. Keys: Left/Backspace up a folder, Up/Down scroll.
- Grid is virtualized, newest first; thumbnails are requested per batch, first screen first.
- Hooks left for later milestones: `Tile.activated(q, dir)`, `Store.select(id)` (tabs), the
  per-volume `removed` state, and the key catcher's activate/text signals.
- The passive-focus override on the layer-shell keyboard focus can only be checked live.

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
