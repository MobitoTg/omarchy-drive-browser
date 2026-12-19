import QtQuick
import qs.Commons
import qs.Ui
import "Model.js" as Model

// The bar icon, the helper and the drive card. The icon only shows while a drive is in.
//
// Settings (inline in shell.json):
//   autoDrop    true   open the card, without taking the keyboard, when a drive is inserted
//   alwaysShow  false  keep the icon on the bar even with no drive
BarWidget {
  id: root
  moduleName: "mbito.drive-browser"

  readonly property bool hasDrive: store.volumes.length > 0
  readonly property bool shown: hasDrive || opened || store.removed || setting("alwaysShow", false) === true
  visible: shown
  implicitWidth: shown ? button.implicitWidth : 0
  implicitHeight: button.implicitHeight

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }
  Store { id: store }

  // ---- panel contract (shell.summon/hide/toggle routing needs open/close/opened here)
  readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false
  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false

  function open() {
    if (!panelLoader.item) return
    panelLoader.item.passive = false
    panelLoader.item.open()
  }
  function close() { if (panelLoader.item) panelLoader.item.close() }
  function togglePanel() { if (opened) close(); else open() }
  function closeForPopoutSwitch() { if (panelLoader.item) panelLoader.item.closeForPopoutSwitch() }

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = button
    if ("hostWidget" in target) target.hostWidget = root
    if ("store" in target) target.store = store
  }
  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: { root.injectPanel(); Qt.callLater(root.injectPanel) }
  }

  // A drive that appears while the shell runs drops the card open; a rescan never does.
  Connections {
    target: store
    function onDriveArrived() {
      if (root.setting("autoDrop", true) === true && panelLoader.item) panelLoader.item.openPassively()
    }
  }

  ShellIpc {
    target: "mbito.drive-browser"

    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.togglePanel() }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    visible: root.shown
    text: Model.driveGlyph(store.volume ? store.volume.camera : false)
    active: root.opened
    tooltipText: store.removed ? strings.t("tooltip.removed") : (root.hasDrive ? strings.t("tooltip.present") : strings.t("tooltip.none"))
    onPressed: function(b) { root.togglePanel() }
  }
}
