import QtQuick
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The drive card, hung under the bar icon. BarWidget.qml owns the bar button and the Store and
// hands them in; PanelContent.qml draws everything.
//
// When a drive arrives the card can drop open without taking the keyboard (passive), so typing
// in another window is never interrupted. Any click on the card, or opening it by hand,
// gives it the keyboard like every other panel.
Panel {
  id: root
  moduleName: "mbito.drivedrop"
  ipcTarget: "mbito.drivedrop"
  manageIpc: false

  property var anchorItem: null
  property var store: null
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root

  property bool passive: false
  onOpenedChanged: if (!opened) passive = false

  function openPassively() {
    if (opened) return
    passive = true
    open()
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    centerOnBar: false
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(520) + Style.space(4))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    // Same as KeyboardPanel's own rule, except a passive card asks for no keyboard at all.
    WlrLayershell.keyboardFocus: !panel.open || panel.yielding || root.passive
      ? WlrKeyboardFocus.None
      : (panel.focusPrimed ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.Exclusive)

    content: PanelKeyCatcher {
      id: keys
      implicitHeight: view.implicitHeight
      anchors.fill: parent

      // Left and Backspace go up a folder; Up and Down scroll. Selection arrives in M3.
      onMoveRequested: function(dx, dy) {
        if (dx < 0) root.store.goUp()
        if (dy !== 0) view.scrollRows(dy * 2)
      }
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onTextKey: function(t) { if (t === "\b") root.store.goUp() }

      PanelContent {
        id: view
        anchors.fill: parent
        store: root.store
      }

      // A click on the card is the way to ask for the keyboard.
      TapHandler {
        acceptedButtons: Qt.AllButtons
        onPressedChanged: if (pressed && root.passive) {
          root.passive = false
          keys.forceActiveFocus()
        }
      }
    }
  }
}
