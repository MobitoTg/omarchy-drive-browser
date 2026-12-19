import QtQuick
import Quickshell.Io

// Service layer: owns the helper process and turns its JSON lines into properties and signals.
// No panel UI yet (milestone M2). Paths only ever travel as the helper's opaque `q` strings.
Item {
  id: root

  property bool active: true
  property bool connected: false
  property var volumes: []            // [{id,label,state,readonly,camera,...}]
  property var lastError: null        // {vol, code, message} from the last volume.error
  property int nextId: 1
  property var waiting: ({})          // request id -> callback(reply)

  readonly property string helper: Qt.resolvedUrl("helper/drivedrop").toString().replace("file://", "")

  signal listBatch(var msg)
  signal thumb(var msg)
  signal volumeRemoved(var msg)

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
  function list(vol, q, group, cb) { return request("list", { vol: vol, q: q, group: group }, cb) }
  function thumbs(vol, group, items) { return request("thumbs", { vol: vol, group: group, items: items }) }
  function preview(vol, q, cb) { return request("preview", { vol: vol, q: q }, cb) }
  function cancel(vol, group) { return request("cancel", { vol: vol, group: group }) }
  function eject(vol, cb) { return request("eject", { vol: vol }, cb) }

  function handle(line) {
    var m
    try { m = JSON.parse(line) } catch (e) { return }
    if (m.id !== undefined && m.id !== null) {
      var cb = waiting[m.id]
      delete waiting[m.id]
      if (m.volumes) volumes = m.volumes
      if (cb) cb(m)
      return
    }
    switch (m.event) {
    case "volumes": volumes = m.volumes; break
    case "volume.removed": volumeRemoved(m); break
    case "volume.error": lastError = m; break
    case "list.batch": listBatch(m); break
    case "thumb": thumb(m); break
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
    onStarted: { root.connected = true; root.request("hello", {}) }
    onExited: { root.connected = false; root.waiting = ({}); if (root.active) retry.start() }
  }

  Timer {
    id: retry
    interval: 2000
    onTriggered: if (root.active && !proc.running) proc.running = true
  }
}
