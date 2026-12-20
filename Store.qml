import QtQuick
import Quickshell.Io
import "Model.js" as Model

// Service layer: owns the helper process, the drive being browsed and its file list.
// Paths only ever travel as the helper's opaque `q` strings; nothing here builds a shell command.
Item {
  id: root

  property bool active: true
  property bool connected: false
  property int helperFails: 0         // starts in a row that died before saying anything
  readonly property bool helperDown: helperFails >= 3
  property var volumes: []            // [{id,label,state,readonly,camera,...}]
  property int nextId: 1
  property var waiting: ({})          // request id -> callback(reply)

  // ---- what the panel shows
  property string currentId: ""
  readonly property var volume: byId(currentId)
  readonly property string volumeName: volume ? (volume.label || volume.name || "") : lastName
  property var lastVolume: null       // the volume as last seen, for the header after it is pulled
  property string lastName: ""        // kept so "<name> was removed" can still name it
  property string path: ""            // q of the folder on screen
  readonly property var crumbs: Model.crumbs(path, volumeName)
  property alias model: rows
  property int count: 0
  property bool listing: false
  property bool truncated: false
  property var listError: null        // {code, message} of a failed open/list
  property var volumeError: null      // last volume.error for the current volume
  property bool removed: false        // the drive went away while its files were on screen
  property var removedInfo: null      // {name, ejected, unsafe}
  // eject: "" | "ejecting" | "busy" (something holds the drive) | "failed" | "safe" (can be taken out)
  property string ejectState: ""
  property var ejectError: null       // {code, message, holders} of the last refused eject
  // Files may be dragged out only while the drive is really there: not once it is being ejected,
  // is ejected, or was pulled.
  readonly property bool canDrag: !!volume && !removed && ejectState !== "ejecting" && ejectState !== "safe"
  readonly property bool canEject: !!volume && volume.state === "mounted" && !removed
    && ejectState !== "ejecting" && ejectState !== "safe"
  // Opening a large preview follows the same rule as dragging: only while the drive is really there.
  readonly property bool canPreview: canDrag
  // One tab per mounted drive; the drive just pulled stays as a greyed tab until it is dismissed.
  readonly property var tabs: Model.tabsFor(volumes, currentId,
    removed && !byId(currentId) ? { name: lastName, camera: !!lastVolume && lastVolume.camera === true,
                                    readonly: !!lastVolume && lastVolume.readonly === true } : null)
  readonly property bool showTabs: tabs.length >= 2
  property var tabState: ({})         // volume id -> {path, scrollY}, so a tab comes back as it was left
  property real scrollY: 0            // reported by the panel; saved with the tab
  property real restoreScrollY: -1    // asked of the panel once the folder has listed; -1 = none
  readonly property string screen: helperDown ? "helper" : Model.screenFor(volume, volumeError, rows.count > 0 || removed)

  signal driveArrived(var volume)     // a drive appeared after startup; the panel may drop open

  property string group: ""
  property int seq: 0
  property int listReq: -1
  property var index: ({})            // q -> row, for thumbnails that arrive later
  property var known: ({})            // volume ids seen in the last snapshot
  property bool baselined: false      // the first snapshot after start is not an arrival
  property string browsedKey: ""      // volume id + mountpoint we have already opened

  readonly property string helper: Qt.resolvedUrl("helper/drive-browser").toString().replace("file://", "")

  ListModel { id: rows }

  function byId(id) {
    for (var i = 0; i < volumes.length; i++) if (volumes[i].id === id) return volumes[i]
    return null
  }

  function request(op, args, callback) {
    if (!proc.running) return -1
    var id = nextId++
    var m = Object.assign({}, args || {}, { id: id, op: op })
    if (callback) waiting[id] = callback
    proc.write(JSON.stringify(m) + "\n")
    return id
  }

  function mount(vol, cb) { return request("mount", { vol: vol }, cb) }
  function open(vol, cb) { return request("open", { vol: vol }, cb) }
  function list(vol, q, grp, cb) { return request("list", { vol: vol, q: q, group: grp }, cb) }
  function thumbs(vol, grp, items) { return request("thumbs", { vol: vol, group: grp, items: items }) }
  function preview(vol, q, cb) { return request("preview", { vol: vol, q: q }, cb) }
  function cancel(vol, grp) { return request("cancel", { vol: vol, group: grp }) }
  function eject(vol, cb) { return request("eject", { vol: vol }, cb) }

  // ---- eject
  // Stops this drive's reads first (the helper cancels its jobs too), then unmounts and powers
  // off (a card reader stays on). A busy drive stays as it was: the card names what holds it and offers another try.
  function startEject() {
    if (!canEject) return
    var id = currentId
    if (group) cancel(id, group)
    ejectError = null
    ejectState = "ejecting"
    var req = eject(id, function(r) {
      if (root.ejectState !== "ejecting" || r.duplicate) return
      if (r.ok) {
        root.ejectState = r.safe_to_remove ? "safe" : "failed"
        if (!r.safe_to_remove) root.ejectError = { code: "notsafe", message: "", holders: [] }
        return
      }
      var code = r.error ? r.error.code : "unknown"
      if (code === "gone") { root.ejectState = ""; return }   // pulled while we asked: the removed banner says so
      root.ejectError = r.error || { code: code, message: "", holders: [] }
      root.ejectState = code === "busy" ? "busy" : "failed"
      root.retry()            // the attempt stopped this drive's reads; the folder is still there, so read it again
    })
    if (req < 0) { ejectState = "failed"; ejectError = { code: "nohelper", message: "", holders: [] } }
  }

  function dismissEject() {
    var wasSafe = ejectState === "safe"
    ejectState = ""
    ejectError = null
    if (wasSafe) dismissRemoved()
  }

  // ---- browsing

  function clearRows() {
    rows.clear()
    index = ({})
    count = 0
    truncated = false
  }

  function browse(q) {
    if (!currentId) return
    if (group) cancel(currentId, group)
    seq++
    var g = "s" + seq
    group = g
    clearRows()
    listError = null
    path = q
    listing = true
    listReq = list(currentId, q, g, function(r) {
      if (g !== root.group) return
      root.listing = false
      if (r.ok) root.truncated = r.truncated === true
      else root.listError = r.error
    })
    if (listReq < 0) listing = false
  }

  // The first folder worth looking at: a camera card opens straight into its photos.
  function openCurrent() {
    var id = currentId
    var saved = tabState[id]
    clearRows()
    path = ""
    listError = null
    open(id, function(r) {
      if (id !== root.currentId) return
      if (!r.ok) { root.listError = r.error; return }
      if (saved && saved.path !== "") { root.restoreScrollY = saved.scrollY; root.browse(saved.path) }
      else { root.restoreScrollY = -1; root.browse(r.q || "") }
    })
  }

  function openFolder(q) { browse(q) }
  function goUp() { if (path !== "") browse(Model.parentOf(path)) }
  function goTo(q) { if (q !== path) browse(q) }
  function retry() { if (path !== "") browse(path); else openCurrent() }

  // Remember where this tab is, to come back to it. A pulled drive has nothing to come back to.
  function saveTab() {
    if (!currentId || removed || !byId(currentId) || path === "") return
    var t = Object.assign({}, tabState)
    t[currentId] = { path: path, scrollY: scrollY }
    tabState = t
  }

  function forgetGoneTabs(ids) {
    var t = ({}), changed = false
    for (var k in tabState) { if (ids[k]) t[k] = tabState[k]; else changed = true }
    if (changed) tabState = t
  }

  function selectOffset(dir) {
    var id = Model.nextTab(tabs, currentId, dir)
    if (id) select(id)
  }

  // Browse another inserted drive (a tab).
  function select(id) {
    if (id === currentId || !byId(id)) return
    saveTab()
    if (group) cancel(currentId, group)
    restoreScrollY = -1
    currentId = id
    ejectState = ""
    ejectError = null
    removed = false
    volumeError = null
    browsedKey = ""
    clearRows()
    path = ""
    syncBrowse()
  }

  function retryMount() { volumeError = null; if (currentId) mount(currentId) }

  function dismissRemoved() {
    ejectState = ""
    ejectError = null
    removed = false
    removedInfo = null
    clearRows()
    path = ""
    pickCurrent()
  }

  function pickCurrent() {
    if (byId(currentId)) return
    var next = ""
    for (var i = 0; i < volumes.length; i++) {
      if (!next || volumes[i].camera) next = volumes[i].id
    }
    currentId = next
    browsedKey = ""
  }

  // Open the drive once per mount: a remount of the same drive starts over.
  function syncBrowse() {
    var v = volume
    if (!v || v.state !== "mounted") return
    var key = v.id + "|" + v.mountpoint
    if (key === browsedKey) return
    browsedKey = key
    removed = false
    volumeError = null
    openCurrent()
  }

  function applyVolumes(list) {
    var ids = ({})
    var arrivals = []
    for (var i = 0; i < list.length; i++) {
      ids[list[i].id] = true
      if (baselined && !known[list[i].id]) arrivals.push(list[i])
    }
    var before = volume
    if (before) { lastName = before.label || before.name || ""; lastVolume = before }
    known = ids
    baselined = true
    volumes = list

    if (currentId && !ids[currentId] && !removed && rows.count > 0) {
      // gone without a volume.removed event first: keep what was on screen
      removed = true
      removedInfo = removedInfo || { name: lastName, ejected: false, unsafe: false }
    }
    if (arrivals.length > 0) {
      // a new drive replaces the one being looked at, including a removed one
      saveTab()
      removed = false
      removedInfo = null
      ejectState = ""
      ejectError = null
      restoreScrollY = -1
      currentId = arrivals[arrivals.length - 1].id
      browsedKey = ""
      volumeError = null
      clearRows()
      path = ""
    } else if (!removed) {
      pickCurrent()
    }
    forgetGoneTabs(ids)
    syncBrowse()
    for (var k = 0; k < arrivals.length; k++) driveArrived(arrivals[k])
  }

  function onBatch(m) {
    if (m.req !== listReq || m.vol !== currentId) return
    var items = m.items || []
    var start = rows.count
    for (var i = 0; i < items.length; i++) {
      var it = items[i]
      var wants = Model.wantsThumb(it)
      index[it.q] = start + i
      rows.append({
        name: it.name, q: it.q, dir: it.dir === true, kind: it.kind || "other",
        size: it.size || 0, mtime: it.mtime || 0, uri: it.uri || "",
        tstate: wants ? "pending" : (it.dir ? "dir" : "none"),
        tpath: "", orient: 1, cx: 0, cy: 0, cw: 0, ch: 0, tw: 0, th: 0,
        reason: wants ? "" : "not-media"
      })
    }
    count = rows.count
    var wanted = Model.thumbRequests(items, start)
    var chunks = Model.chunk(wanted, 500)
    for (var c = 0; c < chunks.length; c++) thumbs(currentId, group, chunks[c])
  }

  function onThumb(m) {
    if (m.group !== group || m.vol !== currentId) return
    var row = index[m.q]
    if (row === undefined || row >= rows.count) return
    if (m.status === "ok") {
      var crop = m.crop || [0, 0, m.tw || 0, m.th || 0]
      rows.set(row, { tstate: "ok", tpath: Model.fileUrl(m.path), orient: m.orient || 1,
                      cx: crop[0], cy: crop[1], cw: crop[2], ch: crop[3], tw: m.tw || 0, th: m.th || 0 })
    } else if (m.status === "decode") {
      // the UI decodes the helper's checked private copy, sized down (never the card file itself)
      rows.set(row, { tstate: "decode", tpath: Model.fileUrl(m.path) })
    } else {
      rows.set(row, { tstate: "none", reason: m.reason || "unreadable" })
    }
  }

  function handle(line) {
    var m
    try { m = JSON.parse(line) } catch (e) { return }
    helperFails = 0                 // it is talking, so it did start
    if (m.id !== undefined && m.id !== null) {
      var cb = waiting[m.id]
      delete waiting[m.id]
      if (m.volumes) applyVolumes(m.volumes)
      if (cb) cb(m)
      return
    }
    switch (m.event) {
    case "volumes": applyVolumes(m.volumes || []); break
    case "volume.removed":
      if (m.vol === currentId) {
        removedInfo = { name: m.name || lastName, ejected: m.ejected === true, unsafe: m.unsafe === true }
        if (rows.count > 0 || listing) removed = true
      }
      break
    case "volume.error":
      if (m.vol === currentId) volumeError = m
      break
    case "list.batch": onBatch(m); break
    case "thumb": onThumb(m); break
    }
  }

  Process {
    id: proc
    command: ["python3", "-I", root.helper]
    running: root.active
    stdinEnabled: true
    stdout: SplitParser {
      splitMarker: "\n"
      onRead: function(data) { root.handle(data) }
    }
    onStarted: { root.connected = true; root.baselined = false; root.request("hello", {}) }
    onExited: {
      root.connected = false
      if (root.active) root.helperFails++
      // answer whoever is still waiting (an open preview, a list) so nothing stays on "Loading"
      var pending = root.waiting
      root.waiting = ({})
      for (var id in pending) pending[id]({ ok: false, error: { code: "helper-exited", message: "" } })
      if (root.active) retry.start()
    }
  }

  Timer {
    id: retry
    interval: 2000
    onTriggered: if (root.active && !proc.running) proc.running = true
  }
}
