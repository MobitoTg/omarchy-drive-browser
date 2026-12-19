import QtQuick
import "../Model.js" as Model

// Stands in for Store.qml in the offscreen previews: the same properties and functions
// PanelContent uses, with the state set by hand instead of by the helper.
Item {
  id: root
  property string screen: "none"
  property var volume: null
  property var lastVolume: null
  property string volumeName: volume ? (volume.label || volume.name || "") : ""
  property string path: ""
  readonly property var crumbs: Model.crumbs(path, volumeName)
  property alias model: rows
  property int count: 0
  property bool listing: false
  property bool truncated: false
  property var listError: null
  property bool removed: false
  property var removedInfo: null
  property string ejectState: ""
  property var ejectError: null
  property bool canDrag: true
  property bool canPreview: true
  property var tabs: []
  readonly property bool showTabs: tabs.length >= 2
  property real scrollY: 0
  property real restoreScrollY: -1
  property string currentId: ""

  ListModel { id: rows }

  function load(items) {
    rows.clear()
    for (var i = 0; i < items.length; i++) rows.append(items[i])
    count = rows.count
  }

  function goTo(q) {}
  function openFolder(q) {}
  function goUp() {}
  function retry() {}
  function retryMount() {}
  function startEject() {}
  function dismissEject() {}
  function dismissRemoved() {}
  function select(id) {}
  function preview(vol, q, cb) { return 1 }
}
