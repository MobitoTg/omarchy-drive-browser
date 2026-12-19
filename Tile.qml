import QtQuick
import qs.Commons
import qs.Commons as Commons

// A cell of the grid: thumbnail over a one-line name. Names come off the drive, so they are
// shown as plain text and never interpreted.
Item {
  id: root

  required property string name
  required property string q
  required property bool dir
  required property string kind
  required property string tstate
  required property string tpath
  required property int orient
  required property int cx
  required property int cy
  required property int cw
  required property int ch
  required property string reason

  property bool hovered: hover.hovered
  signal activated(string q, bool dir)   // hook: M3 selection and drag, M4 preview

  readonly property int gap: Style.space(4)

  Rectangle {
    anchors.fill: parent
    anchors.margins: root.gap / 2
    radius: Style.cornerRadius > 0 ? Style.space(6) : 0
    color: root.hovered ? Style.hoverFillFor(Commons.Color.popups.text, Commons.Color.accent) : "transparent"
  }

  Thumb {
    id: thumb
    x: root.gap + Style.space(2)
    y: root.gap + Style.space(2)
    width: root.width - 2 * x
    height: root.width - 2 * x
    tstate: root.tstate
    tpath: root.tpath
    orient: root.orient
    cx: root.cx
    cy: root.cy
    cw: root.cw
    ch: root.ch
    kind: root.kind
    dir: root.dir
    reason: root.reason
  }

  Text {
    anchors.top: thumb.bottom
    anchors.topMargin: Style.space(3)
    anchors.left: thumb.left
    anchors.right: thumb.right
    text: root.name
    textFormat: Text.PlainText
    elide: Text.ElideMiddle
    maximumLineCount: 1
    horizontalAlignment: Text.AlignHCenter
    color: Commons.Color.popups.text
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  HoverHandler { id: hover; cursorShape: root.dir ? Qt.PointingHandCursor : Qt.ArrowCursor }
  TapHandler { onTapped: root.activated(root.q, root.dir) }
}
