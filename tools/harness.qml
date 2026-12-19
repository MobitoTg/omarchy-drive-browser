import QtQuick
import Quickshell
import qs.Commons as Commons
import "scenarios.js" as Scenarios

// Offscreen renderer for PanelContent. Driven by tools/preview.sh, which sets
// DD_PLUGIN (the plugin dir), DD_THUMBS (synthetic pictures) and DD_OUT (where the PNGs go).
ShellRoot {
  id: root
  property var list: []
  property int at: -1
  property int phase: 0
  property var view

  readonly property string plugin: Quickshell.env("DD_PLUGIN")
  readonly property string thumbs: Quickshell.env("DD_THUMBS")
  readonly property string outDir: Quickshell.env("DD_OUT")

  readonly property var dark: ({ foreground: "#d7dae0", background: "#1a1b26", accent: "#7aa2f7", urgent: "#f7768e", warning: "#e0af68", muted: "#565f89" })
  readonly property var light: ({ foreground: "#2b2f38", background: "#f4f1ea", accent: "#2f6db3", urgent: "#c23a3a", warning: "#b7791f", muted: "#8a8f9b" })

  function theme(t) {
    var p = t === "light" ? light : dark
    // a user's theme may pin the popup colors, so set those too
    Commons.Color.shellValues = ({ "popups.background": p.background, "popups.text": p.foreground, "popups.border": p.accent })
    for (var k in p) Commons.Color[k] = p[k]
  }

  FloatingWindow {
    id: win
    implicitWidth: 360
    implicitHeight: 830
    color: Commons.Color.background
    Rectangle {
      id: frame
      anchors.horizontalCenter: parent.horizontalCenter
      y: 10
      width: 340
      // content-sized, capped at three quarters of a 1080 px screen, as Panel.qml does
      height: root.view ? Math.min(root.view.implicitHeight + 28, 810) : 200
      radius: Commons.Style.cornerRadius
      color: Commons.Color.popups.background
      border.width: 2
      border.color: Commons.Color.popups.border
      Item { id: host; anchors.fill: parent; anchors.margins: 14 }
    }
  }

  Component.onCompleted: {
    list = Scenarios.build(thumbs)
    var comp = Qt.createComponent("file://" + plugin + "/PanelContent.qml")
    var fake = Qt.createComponent("file://" + plugin + "/tools/FakeStore.qml")
    if (comp.status !== Component.Ready || fake.status !== Component.Ready) {
      console.log("PREVIEW_ERROR " + comp.errorString() + fake.errorString())
      Qt.quit()
      return
    }
    store = fake.createObject(host, { visible: false })
    view = comp.createObject(host, { store: store })
    view.anchors.fill = host
  }
  property var store

  function apply(sc) {
    theme(sc.theme || "dark")
    store.volume = sc.volume || null
    store.lastVolume = sc.lastVolume || null
    if (sc.name) store.volumeName = sc.name
    else store.volumeName = Qt.binding(function() { return store.volume ? (store.volume.label || store.volume.name || "") : "" })
    store.path = sc.path || ""
    store.listError = sc.listError || null
    store.removed = sc.removed === true
    store.removedInfo = sc.removedInfo || null
    store.ejectState = sc.ejectState || ""
    store.ejectError = sc.ejectError || null
    store.listing = false
    view.closePreview()
    store.tabs = sc.tabs || []
    store.canPreview = sc.removed !== true
    store.screen = sc.screen
    store.truncated = sc.truncated === true
    store.load(sc.items || [])
    view.keyNav = sc.focus !== undefined
    view.focusIndex = sc.focus !== undefined ? sc.focus : -1
    if (sc.preview) {
      view.previewIndex = sc.preview.index
      view.previewInfo = sc.preview.info
      view.placePreview()
    }
    var sel = ({})
    for (var i = 0; sc.selected && i < sc.selected.length; i++) sel[sc.items[sc.selected[i]].q] = true
    view.selected = sel
    view.settingsOpen = sc.settings === true
    view.helpOpen = sc.help === true
    view.autoDrop = sc.autoDrop !== false
    view.alwaysShow = sc.alwaysShow === true
  }

  // Two ticks per scenario: set it up, then give the async images time to arrive before the grab.
  Timer {
    interval: 900
    repeat: true
    running: true
    onTriggered: {
      if (root.phase === 0) {
        root.at++
        if (root.at >= root.list.length) { console.log("PREVIEW_DONE"); Qt.quit(); return }
        root.apply(root.list[root.at])
        root.phase = 1
      } else {
        var sc = root.list[root.at]
        var file = root.outDir + "/" + sc.file + ".png"
        frame.grabToImage(function(result) {
          result.saveToFile(file)
          console.log("PREVIEW_SAVED " + file)
        })
        root.phase = 0
      }
    }
  }
}
