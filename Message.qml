import QtQuick
import qs.Commons
import qs.Commons as Commons

// A centred status: big glyph, a line, an optional hint and button. Fills its parent.
Item {
  id: msg

  property string glyph: ""
  property string title: ""
  property string hint: ""
  property string action: ""
  property color tone: Commons.Util.alpha(Commons.Color.popups.text, 0.62)
  signal acted

  readonly property color ink: Commons.Color.popups.text

  anchors.fill: parent

  Column {
    anchors.centerIn: parent
    width: Math.min(parent.width - Style.space(48), Style.space(360))
    spacing: Style.space(8)

    Text {
      anchors.horizontalCenter: parent.horizontalCenter
      text: msg.glyph
      color: msg.tone
      font.family: Style.font.family
      font.pixelSize: Style.font.display
    }
    Text {
      width: parent.width
      horizontalAlignment: Text.AlignHCenter
      text: msg.title
      textFormat: Text.PlainText
      wrapMode: Text.Wrap
      color: msg.ink
      font.family: Style.font.family
      font.pixelSize: Style.font.subtitle
      font.bold: true
    }
    Text {
      width: parent.width
      visible: msg.hint !== ""
      horizontalAlignment: Text.AlignHCenter
      text: msg.hint
      textFormat: Text.PlainText
      wrapMode: Text.Wrap
      color: Commons.Util.alpha(msg.ink, 0.62)
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
    }
    Rectangle {
      anchors.horizontalCenter: parent.horizontalCenter
      visible: msg.action !== ""
      width: actionText.implicitWidth + Style.space(24)
      height: Style.space(26)
      radius: Style.cornerRadius > 0 ? Style.space(4) : 0
      color: actionTap.hovered ? Style.hoverFillFor(msg.ink, Commons.Color.accent) : Commons.Util.alpha(msg.ink, 0.08)
      Text {
        id: actionText
        anchors.centerIn: parent
        text: msg.action
        color: msg.ink
        font.family: Style.font.family
        font.pixelSize: Style.font.bodySmall
      }
      HoverHandler { id: actionTap; cursorShape: Qt.PointingHandCursor }
      TapHandler { onTapped: msg.acted() }
    }
  }
}
