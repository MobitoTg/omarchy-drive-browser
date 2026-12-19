// Run with: node tests/model_test.js   (the python suite runs it when node is installed)
const fs = require("fs"), vm = require("vm"), assert = require("assert")
const ctx = {}
vm.createContext(ctx)
vm.runInContext(fs.readFileSync(__dirname + "/../Model.js", "utf8").replace(".pragma library", ""), ctx)
const M = ctx
// objects made inside the vm context have another prototype; compare by value
const same = (a, b) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b))

assert.strictEqual(M.fileUrl("/run/media/u/a b#c%d?.jpg"), "file:///run/media/u/a%20b%23c%25d%3F.jpg")
assert.strictEqual(M.fileUrl("relative"), "")
assert.strictEqual(M.fileUrl(null), "")

// orientation: 6 and 8 turn the picture, so a 4:3 thumb is fitted as 3:4
same({ ...M.orientation(1) }, { rot: 0, flip: false })
assert.strictEqual(M.orientation(6).rot, 90)
assert.strictEqual(M.orientation(8).rot, 270)
assert.strictEqual(M.orientation(99).rot, 0)
let f = M.fitThumb(160, 107, 1, 100)
assert.ok(Math.abs(f.w - 100) < 1e-9 && f.h < 100)
f = M.fitThumb(160, 107, 6, 100)            // turned: the long side must end up vertical and fit
assert.ok(Math.abs(f.w - 160 * (100 / 160)) < 1e-9 && f.w <= 100 && f.h <= 100 && f.w > f.h)
same({ ...M.fitThumb(0, 0, 1, 80) }, { w: 80, h: 80 })

// breadcrumbs rebuilt from an encoded path
let c = M.crumbs("DCIM/100CANON", "EOS")
same(c.map(x => x.name), ["EOS", "DCIM", "100CANON"])
same(c.map(x => x.q), ["", "DCIM", "DCIM/100CANON"])
assert.strictEqual(M.crumbs("a%20b/%E2%80%AEevil", "r")[2].name, "evil")   // bidi override stripped
assert.strictEqual(M.crumbs("bad%FFname", "r")[1].name, "bad�name")
assert.strictEqual(M.parentOf("a/b/c"), "a/b")
assert.strictEqual(M.parentOf("a"), "")

// which screen
const v = s => ({ state: s })
assert.strictEqual(M.screenFor(null, null, false), "none")
assert.strictEqual(M.screenFor(null, null, true), "browse")          // pulled mid-browse keeps the view
assert.strictEqual(M.screenFor(v("available"), null, false), "mounting")
assert.strictEqual(M.screenFor(v("available"), { code: "failed" }, false), "error")
assert.strictEqual(M.screenFor(v("unsupported"), null, false), "unsupported")
assert.strictEqual(M.screenFor(v("locked"), null, false), "locked")
assert.strictEqual(M.screenFor(v("mounted"), null, false), "browse")

// thumbnail requests: files only, nearest first, never folders or text files
const items = [{ dir: true, q: "d", kind: "dir" }, { q: "a.jpg", kind: "image" }, { q: "n.txt", kind: "other" },
  ...Array.from({ length: 300 }, (_, i) => ({ q: "f" + i, kind: "raw" }))]
const r = M.thumbRequests(items)
assert.strictEqual(r.length, 301)
assert.strictEqual(r[0].prio, 0)
assert.strictEqual(r[r.length - 1].prio, 2)
same(M.chunk([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]])
assert.strictEqual(M.columnsFor(50, 100), 1)
// arrow keys in a 2-wide grid of 5
assert.strictEqual(M.moveIndex(-1, 0, 1, 2, 5), 0)
assert.strictEqual(M.moveIndex(0, 1, 0, 2, 5), 1)
assert.strictEqual(M.moveIndex(1, 1, 0, 2, 5), 2)       // right runs on to the next row
assert.strictEqual(M.moveIndex(0, -1, 0, 2, 5), 0)
assert.strictEqual(M.moveIndex(1, 0, 1, 2, 5), 3)
assert.strictEqual(M.moveIndex(3, 0, 1, 2, 5), 4)       // short last row
assert.strictEqual(M.moveIndex(4, 0, 1, 2, 5), 4)
assert.strictEqual(M.moveIndex(2, 0, -1, 2, 5), 0)
assert.strictEqual(M.moveIndex(0, 0, -1, 2, 5), 0)
assert.strictEqual(M.moveIndex(3, 0, 0, 2, 0), -1)
// who is holding the drive
same(M.holderSummary([{ name: "vlc" }, { name: "vlc" }, { name: "mpv" }, { name: "a" }, { name: "b" }], 3), { names: ["vlc", "mpv", "a"], more: 1 })
same(M.holderSummary([{ name: "x\u0007\ny" }, { name: "" }], 3), { names: ["xy"], more: 0 })
same(M.holderSummary(null, 3), { names: [], more: 0 })
// tabs
const vols = [{ id: "a", label: "EOS", state: "mounted", camera: true, readonly: true },
  { id: "b", label: "USB", state: "mounted" }, { id: "c", label: "X", state: "available" }]
same(M.tabsFor(vols, "a", null).map(t => [t.id, t.current, t.gone]), [["a", true, false], ["b", false, false]])
const gh = M.tabsFor([vols[1]], "a", { name: "EOS", camera: true, readonly: true })
same(gh.map(t => [t.id, t.gone, t.readonly]), [["b", false, false], ["a", true, true]])
same(M.tabsFor([], "", null), [])
assert.strictEqual(M.nextTab(M.tabsFor(vols, "a", null), "a", 1), "b")
assert.strictEqual(M.nextTab(M.tabsFor(vols, "a", null), "b", 1), "a")      // wraps
assert.strictEqual(M.nextTab(M.tabsFor(vols, "a", null), "a", -1), "b")
assert.strictEqual(M.nextTab(gh, "b", 1), "")                               // the greyed tab is not a stop
assert.strictEqual(M.nextTab([], "", 1), "")
// preview steps over folders
const dirs = [true, false, false, true, false]
assert.strictEqual(M.nextFile(1, 1, 5, i => dirs[i]), 2)
assert.strictEqual(M.nextFile(2, 1, 5, i => dirs[i]), 4)
assert.strictEqual(M.nextFile(4, 1, 5, i => dirs[i]), -1)
assert.strictEqual(M.nextFile(1, -1, 5, i => dirs[i]), -1)
// selection
const rowsSel = [{ q: "d", dir: true, uri: "" }, { q: "a", uri: "file:///m/a" }, { q: "b", uri: "file:///m/b%20c" },
  { q: "e", dir: true, uri: "" }, { q: "c", uri: "file:///m/c" }, { q: "n", uri: "" }]
const keys = s => Object.keys(s).sort()
same(keys(M.toggleSel({}, rowsSel, 1)), ["a"])
same(keys(M.toggleSel({ a: true }, rowsSel, 2)), ["a", "b"])
same(keys(M.toggleSel({ a: true, b: true }, rowsSel, 1)), ["b"])           // toggled off
same(keys(M.toggleSel({ a: true }, rowsSel, 0)), ["a"])                    // a folder can't be toggled in
same(keys(M.toggleSel({ a: true }, rowsSel, 9)), ["a"])
const before = { a: true }
M.toggleSel(before, rowsSel, 2)
same(before, { a: true })                                                  // the argument is untouched
same(keys(M.rangeSel(rowsSel, 1, 4)), ["a", "b", "c"])                     // the folder between is skipped
same(keys(M.rangeSel(rowsSel, 4, 1)), ["a", "b", "c"])                     // either direction
same(keys(M.rangeSel(rowsSel, 0, 2)), ["a", "b"])                          // starting on a folder
same(keys(M.rangeSel(rowsSel, -1, 2)), ["b"])                              // no anchor
same(keys(M.rangeSel(rowsSel, 2, 2)), ["b"])
same(keys(M.rangeSel(rowsSel, 1, 7)), [])
same(keys(M.selectAll(rowsSel)), ["a", "b", "c", "n"])
same(M.selectAll([]), {})
assert.strictEqual(M.selCount({ a: true, b: false, c: true }), 2)
assert.strictEqual(M.indexOfQ(rowsSel, "c"), 4)
assert.strictEqual(M.indexOfQ(rowsSel, "zz"), -1)
// dragging: a selected tile carries the selection, an unselected one only itself
same(M.dragRows(rowsSel, { c: true, a: true }, 4).map(r => r.q), ["a", "c"])       // folder order, not click order
same(M.dragRows(rowsSel, { c: true, a: true }, 2).map(r => r.q), ["b"])
same(M.dragRows(rowsSel, {}, 1).map(r => r.q), ["a"])
same(M.dragRows(rowsSel, { a: true }, 0), [])                                      // a folder never drags
same(M.dragRows(rowsSel, { a: true, d: true, e: true }, 1).map(r => r.q), ["a"])  // stray folder keys are skipped
assert.strictEqual(M.uriList(M.dragRows(rowsSel, { a: true, b: true, c: true }, 1)),
  "file:///m/a\r\nfile:///m/b%20c\r\nfile:///m/c\r\n")
assert.strictEqual(M.uriList(M.dragRows(rowsSel, {}, 5)), "")                      // no address, nothing to drag
assert.strictEqual(M.uriList([{ uri: "file:///x\r\nfile:///etc/passwd" }, { uri: "http://x" }, { uri: "file:///ok" }]), "file:///ok\r\n")
assert.strictEqual(M.uriList([]), "")
// Space target
assert.strictEqual(M.spaceTarget(true, 3, 5, 10), 3)        // the ring wins after arrow keys
assert.strictEqual(M.spaceTarget(false, 3, 5, 10), 5)       // mouse over a tile
assert.strictEqual(M.spaceTarget(false, 3, -1, 10), 3)      // clicked, mouse since moved off
assert.strictEqual(M.spaceTarget(true, -1, 5, 10), 5)
assert.strictEqual(M.spaceTarget(false, -1, -1, 10), -1)
assert.strictEqual(M.spaceTarget(false, 12, 11, 10), -1)    // stale indexes past the end
console.log("model_test: ok")
