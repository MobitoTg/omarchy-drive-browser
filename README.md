# Drive Browser

Your SD card and USB drive files, right in the [Omarchy](https://omarchy.org) bar. Plug in a drive and your files drop down from the bar. Drag them into any app.

![Drive Browser on the Omarchy bar](assets/hero-desktop.png)

![Drive Browser in use](assets/demo.gif)

No file manager window takes over your screen. Plug in, and your photos are there under the bar, newest first. Drag them into a browser upload, a chat, an editor or anything else. When no drive is in, it takes no room on the bar.

## Features

- **Shows up when a drive does.** An icon appears when you plug in an SD card or USB drive. A narrow panel drops down on its own (you can turn that off in settings), or click the icon to open it with the files in two columns: folders first, then newest first.
- **Drag into anything.** Ctrl+click, Shift+click or Ctrl+A picks several to drag at once. The panel stays open, so you can keep going.
- **Built for camera cards.** A card with one picture folder opens straight into it. JPG thumbnails come from the preview the camera already saved in each file, so they load fast. CR2 files show their embedded preview. CR3 and NEF show a camera icon for now.
- **A closer look.** Space shows one file large inside the panel. Left and Right step through the folder.
- **Ejects properly.** If an app is holding the drive, it names the app and offers Try again, then says "Safe to remove". Pull a card out early and the panel tells you.
- **Two drives, two tabs.** Ctrl+Tab switches between them.
- **Fits in.** It follows your Omarchy theme, light or dark.

It doesn't import, copy or organize anything. It shows what's on the drive and lets you drag it where you need it.

## Requirements

- Omarchy 4.6 or later (built and tested on 4.6.1)
- Python 3 (standard library only)
- Optional: ffmpegthumbnailer, for video thumbnails

## Install

```bash
omarchy plugin add https://github.com/MobitoTg/omarchy-drive-browser.git --enable
```

Runs as your user. No admin password needed.

## Use

| Input | What happens |
| --- | --- |
| Click the icon | Opens or closes the panel. |
| Drag a file | Drops it into the app under the cursor. |
| Ctrl+click, Shift+click, Ctrl+A | Picks several files to drag together. |
| Arrows or hjkl | Move between files. |
| Enter / Backspace | Open a folder / go up a level. |
| Space | Shows the file large. Left and Right step through the folder. |
| Ctrl+Tab | Switches between drives. |
| Ctrl+E | Ejects the drive. |
| ? | Shows help. |
| , | Opens settings. |

Dragging out uses the mouse.

## Screenshots

| | | |
| :---: | :---: | :---: |
| <img src="assets/grid.png" width="240" alt="Photos as thumbnails"> | <img src="assets/selected.png" width="240" alt="Several files picked"> | <img src="assets/preview.png" width="240" alt="Space preview"> |
| Thumbnails, newest first | Pick several files | Space to preview |
| <img src="assets/help.png" width="240" alt="Help page"> | <img src="assets/eject-busy.png" width="240" alt="Drive still in use"> | <img src="assets/safe-to-remove.png" width="240" alt="Safe to remove"> |
| Help | Eject when something is using it | Safe to remove |

## Privacy and safety

- **No shell.** The helper is standard-library Python and never runs commands through a shell.
- **Safe file names.** Names read from the drive are cleaned before they're shown, and paths are passed as encoded data, never as text a program could misread.
- **No symlinks followed.** The panel never follows a link, and the helper opens every file beneath the drive's root, so a folder swapped on the card can't redirect what it reads.
- **System disk left alone.** It only offers removable drives, never the disk you boot from.
- **A private cache, and nothing else.** Files stay on the drive until you drag them somewhere. To show a picture, the helper keeps a private copy of it or its thumbnail in `~/.cache/drivedrop/thumbs`. The folder is capped at about 200 MB, oldest cleared first, and copies stay after the drive is removed. You can delete it at any time.
- **Read-only camera cards.** When Drive Browser mounts a camera card itself, it mounts it read-only. A card already mounted by another tool, such as Omarchy's automounter, is used as it is, usually read-write.
- **Images are decoded by Qt, after a size check.** The helper checks each picture's file size and pixel dimensions, and only a copy that passes reaches Qt. Pictures are decoded by Qt, and videos by ffmpegthumbnailer if you install it, like in any file browser.

## Remove

```bash
omarchy plugin remove mbito.drive-browser
```

## Credits

- [omarchy-removable-drives](https://github.com/Wian47/omarchy-removable-drives) by Wian47 (MIT): the udisks rules for which drives to offer.
- [omarchy-downloads](https://github.com/jankeesvw/omarchy-downloads) by jankeesvw (MIT): the approach to dragging files out of a panel.

## How this was built

Drive Browser started with my camera card. I didn't want a file manager window taking over my screen just to get to my photos. I run a team of AI agents on Claude Code, led by a chief-of-staff agent. Before anything was built, they went through the Omarchy plugin marketplace and found plugins that manage drives, but none built around seeing your photos and dragging them out. I set the scope: camera cards first, thumbnails and drag-out, and nothing that imports or organizes. I cut day groups, RAW+JPG pairing and import tracking to keep it to that one job. The agents wrote the design, listed every screen and edge case, built and tested it, and ran a security review before release. I tested it on my own card and drove the changes that followed: the narrow panel under the icon, picking several files at once, and keeping the panel open after a drag. I'm mbito, a product manager who builds production software with AI agents. Read more at [mbitopm.com](https://mbitopm.com).

Developer notes, the helper protocol and the test commands are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## License

[MIT](LICENSE)
