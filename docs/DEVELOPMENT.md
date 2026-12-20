# Drive Browser: developer notes

An Omarchy shell plugin (`mbito.drive-browser`): insert an SD card or USB drive, see its files as
thumbnails, drag one out. MIT licensed. (Repo name when published: `omarchy-drive-browser`.)

**Status: milestone M4 (v1 feature complete).** The helper, `Store.qml`, the browsing panel,
multi-select and multi-file drag out, a Help page, keyboard navigation, the eject flow, drive tabs and the Space preview are done.
Left out of v1 on purpose: RAW+JPG pairing, Copy to, pinned folders.

![Camera card](previews/03-camera-grid.png)

## Layout

- `helper/drive-browser` is a stdlib-only Python helper that talks JSON lines on stdin/stdout.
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

- When the helper mounts a camera card (a `DCIM` folder) itself, it mounts it read-only. A drive
  already mounted by another tool, such as Omarchy's automounter, is used as it is. A camera card with one picture folder opens straight into it.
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
  with a breadcrumb.
- Keys (once the card has been clicked into; an auto-dropped card never takes the keyboard): arrows
  (and h/j/k/l) move a focus ring over the tiles, Enter or Space opens a folder or a file's preview,
  Backspace goes up, Ctrl+A selects all files, Ctrl+E ejects, Ctrl+Tab / Ctrl+Shift+Tab switch drive
  tabs, `?` opens Help, `,` opens Settings, Enter presses the button on a message or banner (Try again,
  Close, Not now). Esc closes the preview first, then Help or Settings, then clears the selection, then
  closes the card. Space previews the hovered file, or the last one clicked or reached with the arrows.
- Mouse: click a folder to open it; Ctrl+click adds or removes a file from the selection, Shift+click
  selects a range, a plain click on a file clears it. Dragging a selected file carries every selected
  file; dragging an unselected one carries only that file.
- If the helper dies three times in a row the card says "Drive Browser helper stopped"; it keeps retrying
  and recovers by itself. A preview or folder that was waiting on it fails instead of staying on Loading.
- Drive tabs appear when two or more drives are mounted: one per drive, a lock on read-only ones, each
  keeping its own folder and scroll position. The header eject acts on the current tab. Pulling the
  drive being viewed greys its tab and shows the "was removed" banner (cached thumbnails stay, drag and
  preview are off, the helper's jobs for it are cancelled; "removed without ejecting" only for
  read-write mounts); Close switches to a remaining drive. A pulled drive that is not on screen just
  loses its tab.
- Space preview: the file large inside the card, letterboxed, upright by EXIF orientation. JPG (and PNG, GIF, BMP, WebP) is
  decoded scaled to the card, from a private copy the helper made and checked; CR2 shows its embedded full-size JPEG (never a raw decode); anything else
  gets its glyph and name. Left and Right step through the folder's files, Space or Esc closes.
- Drag a file tile out of the grid into any app: it offers `text/uri-list` (the file's own address,
  copy only; no plain-text path, which could smuggle a newline into a terminal). A selection drags as
  several files. The card lets go of the keyboard and shrinks its window to the card while dragging, and
  stays open afterwards (the keyboard comes back). Its
  result code is not trusted (Wayland reports 0 for a drop that worked). Folders are not draggable, and
  nothing is once the drive is ejecting, ejected or pulled.
- Eject (button in the header, or Ctrl+E): stops this drive's reads, unmounts, powers off, then says
  "Safe to remove". A card reader is not powered off, so the next card is seen without replugging it;
  the ejected card is hidden until it is taken out. If something holds the drive, the card names up to three processes (from /proc) and
  offers "Try again"; there is no lazy unmount.
- Grid is virtualized, newest first; thumbnails are requested per batch, first screen first.
- Only checkable live, not offscreen: the passive-focus override, a drag landing in a real app, eject
  on a real card, the Ctrl+Tab shortcuts, and tabs with two real drives.

## Protocol

Requests `{"id","op",...}` get one `{"id","ok":true,...}` or `{"id","ok":false,"error":{"code","message"}}`.
Ops: `hello refresh mount open list thumbs preview cancel eject shutdown`.
Events: `volumes volume.removed volume.error list.batch thumb`.
A `thumb` result is `ok` (cached JPEG plus orientation and crop), `decode` (the UI decodes a size- and
pixel-checked private copy; the shell never opens a card file) or `none` with a `reason`, so the UI can show a glyph.

## Limits in v1

Every card file is opened once, beneath the mount root (`fsview.open_beneath`: openat with O_NOFOLLOW
at every component), and all reads, copies and ffmpegthumbnailer use that fd. Images reach the shell only
as cache copies whose header passed `imgsafe` (bytes and decoded-pixel limits). A symlink anywhere in a
path, even inside the card, is refused. TIFF originals are not decoded (embedded TIFF thumbnails still are).

JPG and CR2 only for embedded previews. CR3, NEF, ARW and other raws, plus HEIC and AVIF, get a
glyph. Video thumbnails use `ffmpegthumbnailer` if installed. Drag is pointer-only, so keyboard-only users cannot pull files out yet; dragging a file tile with the mouse
takes priority over scrolling by dragging (use the wheel).

## Credits

The udisks rules (which drives to offer, never the system disk) are borrowed from
[omarchy-removable-drives](https://github.com/Wian47/omarchy-removable-drives) by Wian47 (MIT).
The text sanitiser and Quickshell helper pattern come from mbito's Agent Corner plugin.
