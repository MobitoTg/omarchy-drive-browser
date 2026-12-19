.pragma library

// Pure helpers for the panel. No QML types here so tests/model_test.js can run them under node.

// Paths from the helper are plain file-system paths; a URL needs every segment percent-encoded
// (names can contain # ? % and spaces).
function fileUrl(path) {
  if (typeof path !== "string" || path.charAt(0) !== "/") return ""
  return "file://" + path.split("/").map(encodeURIComponent).join("/")
}

// EXIF orientation -> rotation (degrees, clockwise) and horizontal mirror, applied to the picture
// as stored to get it upright. A flip comes first, then the rotation (EXIF 5 and 7 are mirror + 270 / 90).
function orientation(o) {
  switch (o) {
  case 2: return { rot: 0, flip: true }
  case 3: return { rot: 180, flip: false }
  case 4: return { rot: 180, flip: true }
  case 5: return { rot: 270, flip: true }
  case 6: return { rot: 90, flip: false }
  case 7: return { rot: 90, flip: true }
  case 8: return { rot: 270, flip: false }
  default: return { rot: 0, flip: false }
  }
}

// How big to draw a cropped, rotated thumbnail inside a square box: the size of the *unrotated*
// image (the item is rotated afterwards), so the rotated result fits the box.
function fitThumb(cw, ch, orient, box) {
  if (!(cw > 0) || !(ch > 0)) return { w: box, h: box }
  var turned = orientation(orient).rot % 180 !== 0
  var dw = turned ? ch : cw, dh = turned ? cw : ch
  var s = Math.min(box / dw, box / dh)
  return { w: cw * s, h: ch * s }
}

// Control and bidi characters never reach the UI from the helper, but a breadcrumb is rebuilt
// from the encoded path here, so it gets the same treatment.
var BAD = /[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]/g

function decodeSegment(seg) {
  var s
  try { s = decodeURIComponent(seg) } catch (e) {
    // invalid UTF-8 in the name: decode what can be, show U+FFFD for the rest
    s = seg.replace(/(?:%[0-9A-Fa-f]{2})+/g, function(run) {
      try { return decodeURIComponent(run) } catch (e2) { return "�" }
    })
  }
  return s.replace(BAD, "")
}

// "DCIM/100CANON" -> [{name: root, q: ""}, {name: "DCIM", q: "DCIM"}, {name: "100CANON", q: "DCIM/100CANON"}]
function crumbs(q, rootName) {
  var out = [{ name: rootName, q: "" }]
  var parts = q ? q.split("/") : []
  for (var i = 0; i < parts.length; i++)
    out.push({ name: decodeSegment(parts[i]), q: parts.slice(0, i + 1).join("/") })
  return out
}

function parentOf(q) {
  var i = q.lastIndexOf("/")
  return i < 0 ? "" : q.substring(0, i)
}

// Which of the panel's screens to show.
//   v: the volume (or null), err: last volume.error for it (or null)
function screenFor(v, err, hasContent) {
  if (!v) return hasContent ? "browse" : "none"
  switch (v.state) {
  case "mounted": return "browse"
  case "unsupported": return "unsupported"
  case "locked": return "locked"
  case "available": return err ? "error" : "mounting"
  default: return "mounting"            // mounting, ejecting
  }
}

// Visible tiles first: the helper works lowest number first.
function thumbPriority(index) {
  return index < 48 ? 0 : index < 240 ? 1 : 2
}

function wantsThumb(it) {
  return !it.dir && (it.kind === "image" || it.kind === "raw" || it.kind === "video")
}

// offset: how many rows came before this batch, so priorities follow the position in the folder.
function thumbRequests(items, offset) {
  var out = []
  for (var i = 0; i < items.length; i++) {
    if (!wantsThumb(items[i])) continue
    out.push({ q: items[i].q, prio: thumbPriority((offset || 0) + i) })
  }
  return out
}

function chunk(list, n) {
  var out = []
  for (var i = 0; i < list.length; i += n) out.push(list.slice(i, i + n))
  return out
}

// Nerd Font glyphs: folder, image, video, camera raw, file, lock, usb stick, sd card
function glyph(kind, dir) {
  if (dir) return "\u{F024B}"
  switch (kind) {
  case "image": return "\u{F02E9}"
  case "raw": return "\u{F0100}"
  case "video": return "\u{F0567}"
  default: return "\u{F0214}"
  }
}

function columnsFor(width, cell) {
  return Math.max(1, Math.floor(width / cell))
}

function driveGlyph(camera) {
  return camera ? "\u{F07DC}" : "\u{F0553}"
}

// Where an arrow key lands in a grid of `n` cells, `cols` wide. The first press only puts the
// ring on the first cell. Left and right stop at the ends of the list; down from a short last
// row goes to the last cell rather than nowhere.
function moveIndex(idx, dx, dy, cols, n) {
  if (n <= 0) return -1
  if (idx < 0 || idx >= n) return 0
  var next = idx + dx + dy * cols
  if (dy > 0 && next >= n) {
    var lastRow = Math.floor((n - 1) / cols)
    return Math.floor(idx / cols) < lastRow ? n - 1 : idx
  }
  return Math.max(0, Math.min(n - 1, next))
}

// A few process names for the "in use by" line; the rest are counted. Names come from /proc, so
// they are only ever drawn as plain text.
function holderSummary(holders, max) {
  var seen = ({}), names = []
  for (var i = 0; i < (holders || []).length; i++) {
    var n = String(holders[i].name || "").replace(/[\u0000-\u001f\u007f]/g, "").trim().slice(0, 40)
    if (n && !seen[n]) { seen[n] = true; names.push(n) }
  }
  return { names: names.slice(0, max), more: Math.max(0, names.length - max) }
}

// The tab row: every mounted drive, plus the current one while it is being shown after it went
// away (`ghost`: {name, camera, readonly}), greyed. Names are plain text.
function tabsFor(volumes, currentId, ghost) {
  var out = [], seen = false
  for (var i = 0; i < (volumes || []).length; i++) {
    var v = volumes[i]
    if (v.state !== "mounted" && v.id !== currentId) continue
    if (v.id === currentId) seen = true
    out.push({ id: v.id, name: v.label || v.name || "", camera: v.camera === true,
               readonly: v.readonly === true, gone: false, current: v.id === currentId })
  }
  if (!seen && ghost && currentId)
    out.push({ id: currentId, name: ghost.name || "", camera: ghost.camera === true,
               readonly: ghost.readonly === true, gone: true, current: true })
  return out
}

// Ctrl+Tab and friends: the next live tab after `id` in `dir`, wrapping; "" when there is none.
function nextTab(tabs, id, dir) {
  var n = tabs.length
  if (n < 2) return ""
  var at = 0
  for (var i = 0; i < n; i++) if (tabs[i].id === id) at = i
  for (var k = 1; k <= n; k++) {
    var t = tabs[(at + (dir < 0 ? -k : k) + n * k) % n]
    if (!t.gone && t.id !== id) return t.id
  }
  return ""
}

// Left and Right in the preview: the next file (not folder) from `idx`, or -1 at the end.
// `isDir(i)` answers for row i.
function nextFile(idx, dir, n, isDir) {
  for (var i = idx + dir; i >= 0 && i < n; i += dir) if (!isDir(i)) return i
  return -1
}

// ---- selection. `sel` is a plain object used as a set of row keys (q); `items` are the rows of
// the folder on screen, in order ({q, dir, uri}). Folders are never selectable. Every function
// returns a new set and leaves its argument alone.

function selCount(sel) {
  var n = 0
  for (var k in sel) if (sel[k]) n++
  return n
}

function selectable(it) {
  return !!it && !it.dir
}

// Ctrl+click: add the tile, or take it out when it is already in.
function toggleSel(sel, items, i) {
  var out = {}
  for (var k in sel) if (sel[k]) out[k] = true
  if (i < 0 || i >= items.length || !selectable(items[i])) return out
  var q = items[i].q
  if (out[q]) delete out[q]
  else out[q] = true
  return out
}

// Shift+click: every file between the anchor and the clicked tile, both ends included, in folder
// order. Folders in between are skipped. With no anchor it is just the clicked tile.
function rangeSel(items, anchor, i) {
  var out = {}
  if (i < 0 || i >= items.length) return out
  var a = anchor >= 0 && anchor < items.length ? anchor : i
  var lo = Math.min(a, i), hi = Math.max(a, i)
  for (var j = lo; j <= hi; j++) if (selectable(items[j])) out[items[j].q] = true
  return out
}

// Ctrl+A
function selectAll(items) {
  var out = {}
  for (var i = 0; i < items.length; i++) if (selectable(items[i])) out[items[i].q] = true
  return out
}

// Index of the row with this key, or -1.
function indexOfQ(items, q) {
  for (var i = 0; i < items.length; i++) if (items[i].q === q) return i
  return -1
}

// What a drag from tile `i` carries: the whole selection when the tile is part of it, otherwise
// just that tile (the selection is left alone). Always in folder order.
function dragRows(items, sel, i) {
  if (i < 0 || i >= items.length || !selectable(items[i])) return []
  if (!sel[items[i].q]) return [items[i]]
  var out = []
  for (var j = 0; j < items.length; j++) if (selectable(items[j]) && sel[items[j].q]) out.push(items[j])
  return out
}

// text/uri-list: one file:// URI per line, every line ended by CRLF. Rows without a real address
// are left out. Never offered as plain text, which a terminal could take as typed commands.
function uriList(rows) {
  var s = ""
  for (var i = 0; i < rows.length; i++)
    if (typeof rows[i].uri === "string" && rows[i].uri.indexOf("file:///") === 0 && !/[\r\n]/.test(rows[i].uri))
      s += rows[i].uri + "\r\n"
  return s
}

// Which tile Space acts on. After arrow keys it is the ringed one. Otherwise the tile under the
// mouse, else the one last clicked. -1 when there is none.
function spaceTarget(keyNav, focusIndex, hoverIndex, n) {
  var ok = function(i) { return i >= 0 && i < n }
  if (keyNav && ok(focusIndex)) return focusIndex
  if (ok(hoverIndex)) return hoverIndex
  return ok(focusIndex) ? focusIndex : -1
}
