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
  property bool settingsOpen: false   // mirrors the page shown inside the card
  onOpenedChanged: if (!opened) { passive = false; settingsOpen = false }

  // The two settings, read from this entry in shell.json. A change is applied here first so the
  // card and the bar icon follow the click, then written back through the shell like every
  // other plugin does; never by editing the file.
  function persistSettings(values) {
    var entry = { id: root.moduleName }
    for (var k in root.settings) if (k !== "id") entry[k] = root.settings[k]
    for (var key in values) entry[key] = values[key]
    root.settings = entry
    if (root.hostWidget && "settings" in root.hostWidget) root.hostWidget.settings = entry
    if (root.bar && root.bar.shell && typeof root.bar.shell.updateEntryInline === "function")
      root.bar.shell.updateEntryInline(root.moduleName, entry)
  }

  function openPassively() {
    if (opened) return
    passive = true
    open()
  }

  // 0 = shut, 1 = fully dropped. The card's visible height follows it, so it slides down out of
  // the bar and back in, clipped, rather than fading in as a floating card.
  property real reveal: root.opened ? 1 : 0
  Behavior on reveal {
    NumberAnimation {
      duration: Style.duration(root.opened ? 200 : 120)
      easing.type: Easing.Bezier
      easing.bezierCurve: Style.easeOut
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    centerOnBar: false
    gap: 0                       // top edge flush with the bar, directly under the icon
    margin: Style.gapsOut        // keeps the card off the screen edge when it is clamped
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(340))
    // as tall as the folder needs, up to three quarters of the screen, then the grid scrolls
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight, panel.screenH * 0.75)
    drawnHeight: contentHeight * root.reveal

    // Same as KeyboardPanel's own rule, except a passive card asks for no keyboard at all.
    WlrLayershell.keyboardFocus: !panel.open || panel.yielding || root.passive
      ? WlrKeyboardFocus.None
      : (panel.focusPrimed ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.Exclusive)

    content: PanelKeyCatcher {
      id: keys
      implicitHeight: view.implicitHeight
      anchors.fill: parent

      // Arrows move the ring over the tiles, Enter opens a folder, Backspace goes up, Ctrl+E ejects.
      // None of this arrives until the card has been clicked into: a passive card has no keyboard.
      onMoveRequested: function(dx, dy) { view.moveFocus(dx, dy) }
      onActivateRequested: view.activateFocus()
      onCloseRequested: if (view.previewOpen) view.closePreview(); else if (root.settingsOpen) root.settingsOpen = false; else if (!view.escapeSelection()) root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onTextKey: function(t, modifiers) {
        if (t === "\b") view.goUp()
        else if ((modifiers & Qt.ControlModifier) && (t === "e" || t === "\u0005")) view.eject()
        else if ((modifiers & Qt.ControlModifier) && (t === "a" || t === "\u0001")) view.selectAll()
      }

      PanelContent {
        id: view
        anchors.fill: parent
        store: root.store
        shown: root.opened
        // a click on a tile gives the card the keyboard, so Space works right after it
        onInteracted: if (root.passive) { root.passive = false; keys.forceActiveFocus() }
        // Dragging a file out: let go of the keyboard and shrink the window to the card so the
        // drop can land on whatever is underneath. The gesture's result code is not trusted on
        // Wayland, so however it ends the card stays, the keyboard comes back (yielding off
        // re-primes it) and another file can be dragged. Only Esc, the bar icon, or a click
        // outside the card closes it.
        onDragStarted: panel.yielding = true
        onDragEnded: panel.yielding = false
        onSettingsOpenChanged: root.settingsOpen = settingsOpen
        autoDrop: root.setting("autoDrop", true) !== false
        alwaysShow: root.setting("alwaysShow", false) === true
        onSettingChanged: function(key, value) {
          var v = {}
          v[key] = value
          root.persistSettings(v)
        }
      }

      // Drive tabs: Ctrl+Tab / Ctrl+Shift+Tab cycle, Alt+1..9 jump. Shortcuts, because the key
      // catcher sends every Tab to the panel switcher. Only live with two drives and the keyboard.
      readonly property bool tabKeys: root.opened && !root.passive && !!root.store && root.store.showTabs && !view.settingsOpen
      Shortcut { sequence: "Ctrl+Tab"; enabled: keys.tabKeys; onActivated: root.store.selectOffset(1) }
      Shortcut { sequence: "Ctrl+Shift+Tab"; enabled: keys.tabKeys; onActivated: root.store.selectOffset(-1) }
      Shortcut { sequence: "Ctrl+Backtab"; enabled: keys.tabKeys; onActivated: root.store.selectOffset(-1) }
      Repeater {
        model: 9
        delegate: Shortcut {
          required property int index
          sequence: "Alt+" + (index + 1)
          enabled: keys.tabKeys
          onActivated: root.store.selectIndex(index + 1)
        }
      }

      // two-way: the gear sets it inside the card, Esc and closing set it here
      Binding { target: view; property: "settingsOpen"; value: root.settingsOpen }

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
