import QtQuick
import qs.Commons
import qs.Commons as Commons
import "Model.js" as Model

// One thumbnail, drawn from the helper's cached JPEG (crop + EXIF orientation), from a checked copy
// of the original when the helper says the UI should decode it, or a glyph when there is nothing to show.
Item {
  id: root

  property string tstate: "pending"   // pending | ok | decode | none | dir
  property string tpath: ""
  property int orient: 1
  property int cx: 0
  property int cy: 0
  property int cw: 0
  property int ch: 0
  property string kind: "other"
  property bool dir: false
  property string reason: ""
  property color ink: Commons.Color.popups.text

  readonly property bool failed: tstate === "none" && (reason === "corrupt" || reason === "unreadable")
  readonly property var fit: Model.fitThumb(cw, ch, orient, Math.min(width, height))
  readonly property var turn: Model.orientation(orient)

  Rectangle {
    anchors.fill: parent
    radius: Style.cornerRadius > 0 ? Style.space(4) : 0
    color: Commons.Util.alpha(root.ink, root.tstate === "ok" || root.tstate === "decode" ? 0.04 : 0.07)
  }

  // From the cache: a small JPEG of the crop the helper chose.
  Image {
    id: cached
    visible: root.tstate === "ok"
    source: root.tstate === "ok" ? root.tpath : ""
    asynchronous: true
    cache: false
    smooth: true
    sourceClipRect: Qt.rect(root.cx, root.cy, root.cw, root.ch)
    width: root.fit.w
    height: root.fit.h
    anchors.centerIn: parent
    rotation: root.turn.rot
    transform: Scale { origin.x: cached.width / 2; xScale: root.turn.flip ? -1 : 1 }
  }

  // The helper's size-checked copy of the original, decoded here and sized down: it had no thumbnail to offer.
  Image {
    visible: root.tstate === "decode"
    source: root.tstate === "decode" ? root.tpath : ""
    asynchronous: true
    cache: false
    autoTransform: true
    fillMode: Image.PreserveAspectFit
    sourceSize: Qt.size(256, 256)
    anchors.fill: parent
  }

  Text {
    visible: root.tstate === "none" || root.tstate === "dir"
    anchors.centerIn: parent
    text: root.failed ? "\u{F0026}" : Model.glyph(root.kind, root.dir || root.tstate === "dir")
    color: root.failed ? Commons.Color.urgent : Commons.Util.alpha(root.dir || root.tstate === "dir" ? Commons.Color.accent : root.ink, root.dir || root.tstate === "dir" ? 0.9 : 0.5)
    font.family: Style.font.family
    font.pixelSize: Math.round(Math.min(root.width, root.height) * 0.42)
    renderType: Text.NativeRendering
  }
}
