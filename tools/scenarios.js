.pragma library

// Every state the panel can be in, as data for tools/harness.qml. Thumbnails are the synthetic
// pictures tools/preview.sh draws; nothing here comes from a real card.

var ROLES = { dir: false, kind: "image", size: 0, mtime: 0, uri: "", tstate: "pending", tpath: "", orient: 1,
              cx: 0, cy: 0, cw: 0, ch: 0, tw: 0, th: 0, reason: "" }

function fileUrl(p) { return "file://" + p.split("/").map(encodeURIComponent).join("/") }

function row(name, extra) {
  var r = {}
  for (var k in ROLES) r[k] = ROLES[k]
  r.name = name
  r.q = name
  for (var e in extra) r[e] = extra[e]
  return r
}

// Slots 2, 4 and 5 hold pictures stored turned, which these EXIF orientations put upright.
var SLOT_ORIENT = { 2: 6, 4: 3, 5: 8 }

function photo(name, dir, n) {
  return row(name, { tstate: "ok", tpath: fileUrl(dir + "/t" + n + ".jpg"), orient: SLOT_ORIENT[n] || 1,
                     cx: 0, cy: 0, cw: 160, ch: 120, tw: 160, th: 120 })
}

function camera(label, state) {
  return { id: "sdb1", label: label, name: label, fstype: "exfat", state: state || "mounted", readonly: true, camera: true, mountpoint: "/run/media/user/" + label }
}
function usb(label, ro, state) {
  return { id: "sdc1", label: label, name: label, fstype: "vfat", state: state || "mounted", readonly: !!ro, camera: false, mountpoint: "/run/media/user/" + label }
}

function cameraItems(dir) {
  var out = []
  for (var i = 0; i < 30; i++) {
    var name = "IMG_" + (5120 - i) + ".JPG"
    if (i === 4) { out.push(row("IMG_" + (5120 - i) + ".CR2", { kind: "raw", tstate: "none", reason: "unsupported-raw" })); continue }
    if (i === 7) { out.push(row(name, { tstate: "pending" })); continue }
    if (i === 9) { out.push(row(name, { tstate: "none", reason: "corrupt" })); continue }
    if (i === 11) { out.push(row("MVI_" + (5120 - i) + ".MOV", { kind: "video", tstate: "none", reason: "no-preview" })); continue }
    if (i === 13) { out.push(row(name, { tstate: "decode", tpath: fileUrl(dir + "/original.jpg") })); continue }
    out.push(photo(name, dir, (i % 6) + 1))
  }
  return out
}

function many(dir, n) {
  var out = []
  for (var i = 0; i < n; i++) out.push(photo("IMG_" + (9999 - i) + ".JPG", dir, (i % 6) + 1))
  return out
}

function folders(names) {
  return names.map(function(n) { return row(n, { dir: true, kind: "dir", tstate: "dir", reason: "" }) })
}

function build(dir) {
  var cam = camera("EOS_DIGITAL")
  return [
    { file: "01-no-drive", screen: "none" },
    { file: "02-mounting", screen: "mounting", volume: camera("EOS_DIGITAL", "mounting") },
    { file: "03-camera-grid", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir) },
    { file: "04-usb-readonly-folders", screen: "browse", volume: usb("TRAVEL_USB", true), path: "Trip/Day 2",
      items: folders(["Sunset", "Raw"]).concat([photo("panorama.jpg", dir, 2), photo("market.jpg", dir, 4), photo("harbour.jpg", dir, 5),
        row("notes.txt", { kind: "other", tstate: "none", reason: "not-media" })]) },
    { file: "05-dcim-folder-list", screen: "browse", volume: cam, path: "DCIM", items: folders(["102CANON", "101CANON", "100CANON"]) },
    { file: "06-empty-folder", screen: "browse", volume: usb("BLANK"), path: "", items: [] },
    { file: "07-unsupported-filesystem", screen: "unsupported", volume: { id: "sdd1", label: "BACKUP", fstype: "ntfs-corrupt", state: "unsupported", camera: false } },
    { file: "08-locked", screen: "locked", volume: { id: "sde1", label: "Vault", fstype: "crypto_LUKS", state: "locked", camera: false } },
    { file: "09-mount-error", screen: "error", volume: { id: "sdf1", label: "CARD", fstype: "vfat", state: "available", camera: false } },
    { file: "10-removed-mid-browse", screen: "browse", volume: null, name: "EOS_DIGITAL", path: "DCIM/100CANON", items: cameraItems(dir),
      removed: true, removedInfo: { name: "EOS_DIGITAL", ejected: false, unsafe: false }, lastVolume: cam },
    { file: "11-removed-unsafe", screen: "browse", volume: null, name: "TRAVEL_USB", path: "Trip", items: folders(["Day 1", "Day 2"]).concat([photo("a.jpg", dir, 1), photo("b.jpg", dir, 3)]),
      removed: true, removedInfo: { name: "TRAVEL_USB", ejected: false, unsafe: true } },
    { file: "12-many-files", screen: "browse", volume: cam, path: "DCIM/100CANON", items: many(dir, 1240) },
    { file: "13-folder-read-error", screen: "browse", volume: usb("TRAVEL_USB"), path: "Trip", items: [], listError: { code: "io", message: "read failed" } },
    { file: "14-light-camera-grid", theme: "light", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir) },
    { file: "17-settings", settings: true, screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), alwaysShow: false },
    { file: "17-settings-light", theme: "light", settings: true, screen: "none", alwaysShow: true, autoDrop: false },
    { file: "18-eject-busy", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), ejectState: "busy",
      ejectError: { code: "busy", message: "target is busy", holders: [{ pid: 4211, name: "vlc" }, { pid: 977, name: "darktable" }] } },
    { file: "18-eject-busy-light", theme: "light", screen: "browse", volume: usb("TRAVEL_USB"), path: "Trip", items: folders(["Day 1", "Day 2"]).concat([photo("a.jpg", dir, 1), photo("b.jpg", dir, 3)]),
      ejectState: "busy", ejectError: { code: "busy", message: "target is busy", holders: [{ pid: 1, name: "a" }, { pid: 2, name: "b" }, { pid: 3, name: "c" }, { pid: 4, name: "d" }, { pid: 5, name: "e" }] } },
    { file: "19-ejecting", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), ejectState: "ejecting" },
    { file: "20-safe-to-remove", screen: "browse", volume: null, name: "EOS_DIGITAL", lastVolume: cam, path: "DCIM/100CANON", items: cameraItems(dir),
      ejectState: "safe", removed: true, removedInfo: { name: "EOS_DIGITAL", ejected: true, unsafe: false } },
    { file: "20-safe-to-remove-light", theme: "light", screen: "browse", volume: null, name: "TRAVEL_USB", lastVolume: usb("TRAVEL_USB"), path: "Trip", items: [],
      ejectState: "safe", removed: true, removedInfo: { name: "TRAVEL_USB", ejected: true, unsafe: false } },
    { file: "21-focused-tile", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), focus: 3 },
    { file: "21-focused-tile-light", theme: "light", screen: "browse", volume: usb("TRAVEL_USB", true), path: "Trip/Day 2",
      items: folders(["Sunset", "Raw"]).concat([photo("panorama.jpg", dir, 2), photo("market.jpg", dir, 4), photo("harbour.jpg", dir, 5)]), focus: 1 },
    { file: "22-tabs", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir),
      tabs: [{ id: "sdb1", name: "EOS_DIGITAL", camera: true, readonly: true, gone: false, current: true },
             { id: "sdc1", name: "TRAVEL_USB", camera: false, readonly: false, gone: false, current: false }] },
    { file: "22-tabs-light", theme: "light", screen: "browse", volume: usb("TRAVEL_USB"), path: "Trip", items: folders(["Day 1", "Day 2"]).concat([photo("a.jpg", dir, 1), photo("b.jpg", dir, 3)]),
      tabs: [{ id: "sdb1", name: "EOS_DIGITAL", camera: true, readonly: true, gone: false, current: false },
             { id: "sdc1", name: "TRAVEL_USB", camera: false, readonly: false, gone: false, current: true },
             { id: "sdd1", name: "A very long drive label here", camera: false, readonly: true, gone: false, current: false }] },
    { file: "23-tab-pulled", screen: "browse", volume: null, name: "EOS_DIGITAL", lastVolume: cam, path: "DCIM/100CANON", items: cameraItems(dir),
      removed: true, removedInfo: { name: "EOS_DIGITAL", ejected: false, unsafe: false },
      tabs: [{ id: "sdc1", name: "TRAVEL_USB", camera: false, readonly: false, gone: false, current: false },
             { id: "sdb1", name: "EOS_DIGITAL", camera: true, readonly: true, gone: true, current: true }] },
    { file: "24-preview-jpg", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), focus: 1,
      preview: { index: 1, info: { status: "original", path: dir + "/preview-r6.jpg", orient: 6 } } },
    { file: "24-preview-jpg-light", theme: "light", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), focus: 0,
      preview: { index: 0, info: { status: "original", path: dir + "/preview-r6.jpg", orient: 6 } } },
    { file: "25-preview-none", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), focus: 10,
      preview: { index: 10, info: { status: "none", reason: "no-preview" } } },
    { file: "26-selected-3", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), selected: [0, 1, 4] },
    { file: "26-selected-3-light", theme: "light", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), selected: [0, 1, 4] },
    { file: "27-selected-with-focus-ring", screen: "browse", volume: usb("TRAVEL_USB"), path: "Trip/Day 2",
      items: folders(["Sunset", "Raw"]).concat([photo("panorama.jpg", dir, 2), photo("market.jpg", dir, 4), photo("harbour.jpg", dir, 5),
        photo("dock.jpg", dir, 1)]), selected: [2, 3, 4], focus: 3 },
    { file: "28-help", help: true, screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir) },
    { file: "28-help-light", theme: "light", help: true, screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir) },
    { file: "30-helper-down", screen: "helper" },
    { file: "30-helper-down-light", theme: "light", screen: "helper" },
    { file: "31-selected-1", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), selected: [2] },
    { file: "32-truncated", screen: "browse", volume: cam, path: "DCIM/100CANON", items: cameraItems(dir), truncated: true },
    { file: "15-light-no-drive", theme: "light", screen: "none" },
    { file: "16-light-usb-readonly-folders", theme: "light", screen: "browse", volume: usb("TRAVEL_USB", true), path: "Trip/Day 2",
      items: folders(["Sunset", "Raw"]).concat([photo("panorama.jpg", dir, 2), photo("market.jpg", dir, 4)]) }
  ]
}
