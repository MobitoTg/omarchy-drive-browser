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
  required property string uri
  required property int index

  property bool hovered: hover.hovered
  property bool focused: false           // the keyboard ring; set by the grid
  property bool canDrag: false           // the drive is live and the grid allows it
  property bool selected: false          // part of the multi-selection; set by the grid
  // The grid's answer to "what does a drag from this tile carry": text/uri-list, CRLF lines
  property var payloadFor: function(i) { return root.uri + "\r\n" }
  signal activated(string q, bool dir)   // plain click
  signal hoverChanged(bool over)         // for Space on the tile under the mouse
  signal toggled(int index)              // Ctrl+click
  signal ranged(int index)               // Shift+click
  signal dragStarted()
  signal dragEnded()

  // Files leave by their address on the card (already percent-encoded by the helper), one or the
  // whole selection. Only text/uri-list leaves: a path as plain text could carry a newline into a
  // terminal.
  readonly property bool draggable: canDrag && !dir && uri.indexOf("file:///") === 0

  readonly property int gap: Style.space(4)

  Rectangle {
    anchors.fill: parent
    anchors.margins: root.gap / 2
    radius: Style.cornerRadius > 0 ? Style.space(6) : 0
    // selected: a tinted accent fill and a thin accent edge, like the current drive tab; the
    // keyboard ring stays the thicker solid accent, and hover the neutral fill
    color: root.selected ? Commons.Util.alpha(Commons.Color.accent, root.hovered ? 0.3 : 0.22)
      : (root.hovered || root.focused ? Style.hoverFillFor(Commons.Color.popups.text, Commons.Color.accent) : "transparent")
    border.width: root.focused ? 2 : (root.selected ? 1 : 0)
    border.color: root.focused ? Commons.Color.accent : Commons.Util.alpha(Commons.Color.accent, 0.6)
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

  // a tick in the corner of a selected thumbnail
  Rectangle {
    visible: root.selected
    anchors.top: thumb.top
    anchors.right: thumb.right
    anchors.margins: Style.space(4)
    width: Style.space(18)
    height: width
    radius: width / 2
    color: Commons.Color.accent
    Text {
      anchors.centerIn: parent
      text: "\u{F012C}"
      color: Commons.Color.background
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
    }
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

  HoverHandler {
    id: hover
    cursorShape: root.dir ? Qt.PointingHandCursor : Qt.ArrowCursor
    // the drag picture is taken before the press, so the drag starts with it ready
    onHoveredChanged: {
      root.hoverChanged(hovered)
      if (hovered && root.draggable && !root.shot) root.grabShot()
    }
  }
  // Exact modifier match: Ctrl and Shift each get their own handler, a plain click the third.
  TapHandler { acceptedModifiers: Qt.NoModifier; onTapped: root.activated(root.q, root.dir) }
  TapHandler { acceptedModifiers: Qt.ControlModifier; onTapped: root.toggled(root.index) }
  TapHandler { acceptedModifiers: Qt.ShiftModifier; onTapped: root.ranged(root.index) }

  // ---- drag out
  property url shot: ""
  function grabShot() {
    thumb.grabToImage(function(r) { root.shot = r.url }, Qt.size(Math.min(thumb.width, 120), Math.min(thumb.height, 120)))
  }
  onUriChanged: shot = ""     // the delegate is reused for another file

  // The payload is built when the drag starts, so a selection costs nothing while it just sits.
  Drag.dragType: Drag.Automatic
  Drag.supportedActions: Qt.CopyAction
  Drag.imageSource: root.shot
  // The result code is unreliable on Wayland (a drop that worked reports 0), so it only ends
  // the gesture; nothing is decided from it.
  Drag.onDragStarted: root.dragStarted()
  Drag.onDragFinished: root.dragEnded()

  DragHandler {
    id: dragHandler
    target: null
    enabled: root.draggable
    dragThreshold: 6
    cursorShape: Qt.DragCopyCursor
    onActiveChanged: {
      if (active) {
        root.Drag.mimeData = { "text/uri-list": root.payloadFor(root.index) }
        root.Drag.active = true
      } else {
        root.Drag.active = false
      }
    }
  }
}
