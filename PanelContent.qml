import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Everything inside the drive card. A plain Item that only talks to `store`, so the same
// file renders in the shell and in the offscreen previews (tools/preview.sh).
Item {
  id: root

  property var store: null

  // Settings page (a gear in the header). The host owns the values and where they are saved.
  property bool settingsOpen: false
  property bool helpOpen: false              // the Help page; never open together with settings
  readonly property bool pageOpen: settingsOpen || helpOpen
  onSettingsOpenChanged: if (settingsOpen) helpOpen = false
  onHelpOpenChanged: if (helpOpen) settingsOpen = false
  property bool autoDrop: true
  property bool alwaysShow: false
  signal settingChanged(string key, bool value)
  // a file is being dragged out: the host lets go of the keyboard and the screen so the drop can
  // land on whatever is underneath, and takes them back when the gesture ends
  signal dragStarted()
  signal dragEnded()
  // any click on a tile: the host takes the keyboard if the card was passive
  signal interacted()
  // false while the card is shut; the selection does not outlive it
  property bool shown: true
  onShownChanged: if (!shown) { clearSelection(); helpOpen = false }

  // The tile the arrow keys are on; the ring only shows once a key has been used.
  property int focusIndex: -1
  property bool keyNav: false
  property int hoverIndex: -1             // tile under the mouse, for Space
  readonly property real cellTarget: Style.space(140)   // two columns at the panel's width
  readonly property int gridWidth: width - Style.space(4)
  readonly property int columns: Model.columnsFor(gridWidth, cellTarget)
  readonly property real cell: Math.floor(gridWidth / columns)
  readonly property color ink: Commons.Color.popups.text
  readonly property color dim: Commons.Util.alpha(ink, 0.75)
  readonly property string ejectState: store ? store.ejectState : ""
  // once ejected the files are gone from under us, so the card says so instead of showing them
  readonly property string screen: ejectState === "safe" ? "ejected" : (store ? store.screen : "none")
  readonly property var volume: store ? (store.volume || store.lastVolume) : null
  readonly property bool browsing: screen === "browse"
  readonly property string name: store ? store.volumeName : ""

  // Tall and narrow, hung under the bar: as high as the folder needs, and the host caps it (then
  // the grid scrolls). Status screens and a folder still being read get a fixed airy height.
  implicitWidth: Style.space(312)
  readonly property real chromeHeight: header.height + (pageOpen ? 0 : (tabRow.visible ? tabRow.height + Style.space(2) : 0) + (crumbRow.visible ? crumbRow.height + Style.space(2) : 0)
    + (banner.visible ? banner.height + Style.space(4) : 0)
    + (busyBanner.visible ? busyBanner.height + Style.space(4) : 0) + Style.space(4))
  readonly property real gridHeight: browsing && store && store.count > 0
    ? Math.ceil(store.count / columns) * grid.cellHeight + (store.truncated ? Style.space(20) : 0)
    : 0
  implicitHeight: pageOpen ? header.height + (helpOpen ? helpPage.implicitHeight : settingsPage.implicitHeight) : chromeHeight + Math.max(gridHeight, previewOpen ? Style.space(300) : Style.space(200))

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  function itemsText(n) {
    return strings.tn("items.count", n).arg(Commons.I18n.formatNumber(n))
  }

  // ---- keyboard: the host forwards keys here once the card has been clicked into
  function moveFocus(dx, dy) {
    if (!browsing || !store || store.count === 0 || pageOpen) return
    keyNav = true
    if (previewOpen) {          // in a preview, left and right step through the files
      if (dx !== 0) stepPreview(dx < 0 ? -1 : 1)
      return
    }
    focusIndex = Model.moveIndex(focusIndex, dx, dy, columns, store.count)
    grid.positionViewAtIndex(focusIndex, GridView.Contain)
  }
  function activateFocus() {
    if (bannerAction()) return
    if (!browsing || !store || pageOpen) return
    if (previewOpen) { closePreview(); return }
    var i = Model.spaceTarget(keyNav, focusIndex, hoverIndex, store.count)
    if (i < 0) return
    var row = store.model.get(i)
    if (row.dir) store.openFolder(row.q)
    else openPreview(i)
  }
  // Enter on a banner or message with a button presses that button
  function bannerAction() {
    if (!store || pageOpen || previewOpen) return false
    if (screen === "error") { store.retryMount(); return true }
    if (screen === "ejected" || ejectState === "busy" || ejectState === "failed") { store.dismissEject(); return true }
    if (store.removed) { store.dismissRemoved(); return true }
    return false
  }
  function toggleHelp() { if (!previewOpen) helpOpen = !helpOpen }
  function toggleSettings() { if (!previewOpen) settingsOpen = !settingsOpen }
  function goUp() { if (store && browsing && !pageOpen && !previewOpen) store.goUp() }
  function eject() { if (store && !pageOpen) store.startEject() }

  // ---- selection: files only, keyed by q so it survives the grid reusing its tiles
  property var selected: ({})
  property string selAnchor: ""            // where Shift+click ranges start
  readonly property int selectedCount: Model.selCount(selected)

  // the rows of the folder on screen, in order
  function rowList() {
    var out = []
    if (!store) return out
    for (var i = 0; i < store.count; i++) {
      var r = store.model.get(i)
      out.push({ q: r.q, dir: r.dir, uri: r.uri })
    }
    return out
  }
  function clearSelection() {
    if (selectedCount > 0) selected = ({})
    selAnchor = ""
  }
  function selectToggle(i) {
    interacted()
    if (i >= 0) { focusIndex = i; keyNav = false }
    if (!store || !store.canDrag) return
    var rows = rowList()
    selected = Model.toggleSel(selected, rows, i)
    if (i >= 0 && i < rows.length && !rows[i].dir) selAnchor = rows[i].q
  }
  function selectRange(i) {
    interacted()
    if (i >= 0) { focusIndex = i; keyNav = false }
    if (!store || !store.canDrag) return
    var rows = rowList()
    if (i < 0 || i >= rows.length || rows[i].dir) return
    selected = Model.rangeSel(rows, Model.indexOfQ(rows, selAnchor), i)
    if (!selAnchor) selAnchor = rows[i].q
  }
  function selectAll() {
    if (!browsing || !store || !store.canDrag || pageOpen || previewOpen) return
    selected = Model.selectAll(rowList())
  }
  // a plain click: the selection goes, and the click is where a range would start from
  function plainClick(i) {
    interacted()
    var q = i >= 0 && store && i < store.count ? store.model.get(i).q : ""
    clearSelection()
    focusIndex = i
    keyNav = false          // the clicked tile is current, the ring waits for an arrow key
    selAnchor = store && i >= 0 && i < store.count && !store.model.get(i).dir ? q : ""
  }
  // text/uri-list for a drag from row i
  function dragPayload(i) {
    return Model.uriList(Model.dragRows(rowList(), selected, i))
  }
  // Esc: true when it only cleared a selection
  function escapeSelection() {
    if (selectedCount === 0) return false
    clearSelection()
    return true
  }

  // ---- Space preview: one file large, inside the card
  property int previewIndex: -1          // row on show, -1 = closed
  property var previewInfo: null         // the helper's answer for it; null while it is read
  property int previewToken: 0
  readonly property bool previewOpen: previewIndex >= 0 && browsing && !pageOpen
  readonly property var previewRow: previewOpen && store && previewIndex < store.count ? store.model.get(previewIndex) : null
  property string previewPlace: ""       // "3 / 12", among the files of this folder

  function openPreview(i) {
    if (!store || !store.canPreview || i < 0 || i >= store.count) return
    var row = store.model.get(i)
    if (row.dir) return
    focusIndex = i
    grid.positionViewAtIndex(i, GridView.Contain)
    previewIndex = i
    previewInfo = null
    var t = ++previewToken
    var vol = store.currentId
    var asked = store.preview(vol, row.q, function(r) {
      // an answer for a file we have already left, or a drive we have left, is dropped
      if (t !== root.previewToken || root.previewIndex !== i) return
      root.previewInfo = r.ok === false ? { status: "none", reason: "unreadable" } : r
    })
    if (asked < 0) previewInfo = { status: "none", reason: "unreadable" }
    placePreview()
  }
  function closePreview() {
    previewToken++
    previewIndex = -1
    previewInfo = null
  }
  function stepPreview(dir) {
    var n = Model.nextFile(previewIndex, dir, store.count, function(i) { return store.model.get(i).dir })
    if (n >= 0) openPreview(n)
  }
  function placePreview() {
    if (!store || previewIndex < 0) { previewPlace = ""; return }
    var files = 0, at = 0
    for (var i = 0; i < store.count; i++) {
      if (store.model.get(i).dir) continue
      files++
      if (i <= previewIndex) at = files
    }
    previewPlace = at + " / " + files
  }
  Connections {
    target: root.store
    // leaving the folder or the drive, or the drive going away, ends the preview
    function onPathChanged() { root.closePreview(); root.clearSelection() }
    function onCurrentIdChanged() { root.closePreview(); root.clearSelection() }
    function onRemovedChanged() { root.clearSelection() }       // the card was pulled
    function onCanDragChanged() { if (!root.store.canDrag) root.clearSelection() }
    function onCanPreviewChanged() { if (!root.store.canPreview) root.closePreview() }
  }
  // a new folder starts at its first tile for someone using the keys, and at none for the mouse
  Connections {
    target: root.store
    function onPathChanged() { root.focusIndex = root.keyNav ? 0 : -1; root.hoverIndex = -1 }
  }

  // a tab comes back where it was left: once its folder has listed, scroll to the saved place
  property bool restoring: false
  Connections {
    target: root.store
    function onListingChanged() {
      if (root.store.listing || root.store.restoreScrollY < 0) return
      var y = root.store.restoreScrollY
      root.store.restoreScrollY = -1
      root.restoring = true
      grid.contentY = Math.max(0, Math.min(y, grid.contentHeight - grid.height))
      root.restoring = false
      root.store.scrollY = grid.contentY
    }
  }

  function scrollRows(n) {
    var max = Math.max(0, grid.contentHeight - grid.height)
    grid.contentY = Math.max(0, Math.min(max, grid.contentY + n * grid.cellHeight * 0.5))
  }

  // ---- header: which drive, whether it is read-only, how much is in this folder
  Item {
    id: header
    anchors.left: parent.left
    anchors.right: parent.right
    height: Style.space(30)
    readonly property bool showDrive: root.screen !== "none" && !root.pageOpen

    Text {
      id: driveIcon
      anchors.verticalCenter: parent.verticalCenter
      visible: header.showDrive
      text: Model.driveGlyph(root.volume ? root.volume.camera : false)
      color: Commons.Color.accent
      font.family: Style.font.family
      font.pixelSize: Style.font.iconLarge
    }
    Text {
      id: driveName
      visible: header.showDrive
      anchors.left: driveIcon.right
      anchors.leftMargin: Style.space(8)
      anchors.verticalCenter: parent.verticalCenter
      width: Math.max(Style.space(40), Math.min(implicitWidth, parent.width - driveIcon.width - badge.width - countText.width - ejectBtn.width - gear.width - helpBtn.width - Style.space(40)))
      text: root.name
      textFormat: Text.PlainText
      elide: Text.ElideRight
      color: root.ink
      font.family: Style.font.family
      font.pixelSize: Style.font.subtitle
      font.bold: true
    }
    Rectangle {
      id: badge
      visible: header.showDrive && (root.volume ? root.volume.readonly === true : false)
      anchors.left: driveName.right
      anchors.leftMargin: Style.space(6)
      anchors.verticalCenter: parent.verticalCenter
      width: visible ? badgeRow.implicitWidth + Style.space(14) : 0
      height: Style.space(20)
      radius: Style.cornerRadius > 0 ? height / 2 : 0
      color: Commons.Util.alpha(Commons.Color.warning, 0.16)
      border.width: 1
      border.color: Commons.Util.alpha(Commons.Color.warning, 0.5)
      Row {
        id: badgeRow
        anchors.centerIn: parent
        spacing: Style.space(4)
        Text {
          text: "\u{F033E}"
          color: Commons.Color.warning
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
        Text {
          text: strings.t("readonly.badge")
          color: root.ink
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }
      }
      HoverHandler { id: badgeHover }
      PanelToolTip {
        visible: badgeHover.hovered
        text: root.volume && root.volume.camera ? strings.t("readonly.tip") : strings.t("readonly.tip.other")
        width: Math.min(implicitWidth, Style.space(240))
      }
    }
    // title of the settings or help page, and the buttons that open and close them
    Text {
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      anchors.right: helpBtn.left
      visible: root.pageOpen
      text: root.helpOpen ? strings.t("help.title") : strings.t("settings.title")
      textFormat: Text.PlainText
      elide: Text.ElideRight
      color: root.ink
      font.family: Style.font.family
      font.pixelSize: Style.font.subtitle
      font.bold: true
    }
    Rectangle {
      id: helpBtn
      anchors.right: gear.left
      anchors.verticalCenter: parent.verticalCenter
      width: Style.space(26)
      height: Style.space(26)
      radius: Style.cornerRadius > 0 ? Style.space(4) : 0
      color: helpHover.hovered ? Style.hoverFillFor(root.ink, Commons.Color.accent) : "transparent"
      Text {
        anchors.centerIn: parent
        text: root.helpOpen ? "\u{F0156}" : "\u{F02D7}"
        color: root.helpOpen ? Commons.Color.accent : root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.icon
      }
      HoverHandler { id: helpHover; cursorShape: Qt.PointingHandCursor }
      TapHandler { onTapped: root.helpOpen = !root.helpOpen }
      PanelToolTip { visible: helpHover.hovered; text: strings.t("help.tip.key") }
      Accessible.role: Accessible.Button
      Accessible.name: strings.t("help.tip")
    }
    Rectangle {
      id: gear
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      width: Style.space(26)
      height: Style.space(26)
      radius: Style.cornerRadius > 0 ? Style.space(4) : 0
      color: gearHover.hovered ? Style.hoverFillFor(root.ink, Commons.Color.accent) : "transparent"
      Text {
        anchors.centerIn: parent
        text: root.settingsOpen ? "\u{F0156}" : "\u{F0493}"
        color: root.settingsOpen ? Commons.Color.accent : root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.icon
      }
      HoverHandler { id: gearHover; cursorShape: Qt.PointingHandCursor }
      TapHandler { onTapped: root.settingsOpen = !root.settingsOpen }
      PanelToolTip { visible: gearHover.hovered; text: strings.t("settings.tip") }
      Accessible.role: Accessible.Button
      Accessible.name: strings.t("settings.title")
    }
    Rectangle {
      id: ejectBtn
      anchors.right: helpBtn.left
      anchors.verticalCenter: parent.verticalCenter
      visible: header.showDrive && root.browsing && !!root.store && !root.store.removed
      width: visible ? Style.space(26) : 0
      height: Style.space(26)
      radius: Style.cornerRadius > 0 ? Style.space(4) : 0
      readonly property bool working: root.ejectState === "ejecting"
      color: ejectHover.hovered && !working ? Style.hoverFillFor(root.ink, Commons.Color.accent) : "transparent"
      Text {
        anchors.centerIn: parent
        text: ejectBtn.working ? "\u{F0772}" : "\u{F01EA}"
        color: ejectBtn.working ? Commons.Color.accent : root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.icon
      }
      HoverHandler { id: ejectHover; cursorShape: Qt.PointingHandCursor }
      TapHandler { enabled: !ejectBtn.working; onTapped: root.eject() }
      PanelToolTip { visible: ejectHover.hovered; text: strings.t("eject.button") }
      Accessible.role: Accessible.Button
      Accessible.name: strings.t("eject.button")
    }
    Text {
      id: countText
      anchors.right: ejectBtn.left
      anchors.rightMargin: Style.space(4)
      anchors.verticalCenter: parent.verticalCenter
      visible: header.showDrive && root.browsing && root.store && root.store.count > 0
      text: root.selectedCount > 0 ? strings.tn("selection.count", root.selectedCount).arg(Commons.I18n.formatNumber(root.selectedCount))
        : (root.store ? root.itemsText(root.store.count) : "")
      color: root.selectedCount > 0 ? Commons.Color.accent : root.dim
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
    }
  }

  // ---- drive tabs: only with two or more drives in. A pulled drive stays as a grey tab until closed.
  Row {
    id: tabRow
    anchors.top: header.bottom
    anchors.topMargin: Style.space(2)
    anchors.left: parent.left
    anchors.right: parent.right
    spacing: Style.space(4)
    visible: !root.pageOpen && !!root.store && root.store.showTabs && root.screen !== "ejected"
    height: visible ? Style.space(26) : 0

    Repeater {
      model: root.store ? root.store.tabs : []
      delegate: Rectangle {
        id: tab
        required property var modelData
        required property int index
        readonly property bool gone: modelData.gone
        width: (tabRow.width - tabRow.spacing * (root.store.tabs.length - 1)) / root.store.tabs.length
        height: tabRow.height
        radius: Style.cornerRadius > 0 ? Style.space(4) : 0
        opacity: gone ? 0.5 : 1
        color: modelData.current ? Commons.Util.alpha(Commons.Color.accent, 0.16)
          : (tabHover.hovered && !gone ? Style.hoverFillFor(root.ink, Commons.Color.accent) : "transparent")
        border.width: modelData.current ? 1 : 0
        border.color: Commons.Util.alpha(Commons.Color.accent, 0.5)

        Row {
          anchors.centerIn: parent
          width: Math.min(implicitWidth, parent.width - Style.space(10))
          spacing: Style.space(4)
          Text {
            id: tabIcon
            anchors.verticalCenter: parent.verticalCenter
            text: Model.driveGlyph(tab.modelData.camera)
            color: tab.modelData.current && !tab.gone ? Commons.Color.accent : root.dim
            font.family: Style.font.family
            font.pixelSize: Style.font.icon
          }
          Text {
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, tab.width - tabIcon.width - tabLock.width - Style.space(24))
            text: tab.modelData.name
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: tab.modelData.current ? root.ink : root.dim
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
            font.bold: tab.modelData.current
          }
          Text {
            id: tabLock
            anchors.verticalCenter: parent.verticalCenter
            visible: tab.modelData.readonly
            width: visible ? implicitWidth : 0
            text: "\u{F033E}"
            color: Commons.Color.warning
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
          }
        }
        HoverHandler { id: tabHover; cursorShape: tab.gone || tab.modelData.current ? Qt.ArrowCursor : Qt.PointingHandCursor }
        TapHandler { enabled: !tab.gone && !tab.modelData.current; onTapped: root.store.select(tab.modelData.id) }
        Accessible.role: Accessible.PageTab
        Accessible.name: tab.modelData.readonly ? tab.modelData.name + ", " + strings.t("readonly.badge") : tab.modelData.name
      }
    }
  }

  // ---- breadcrumb: root, then each folder; every step is a way back up
  Row {
    id: crumbRow
    anchors.top: tabRow.visible ? tabRow.bottom : header.bottom
    anchors.topMargin: Style.space(2)
    anchors.left: parent.left
    width: parent.width
    clip: true
    height: visible ? Style.space(26) : 0
    visible: !root.pageOpen && root.browsing && root.store && root.store.crumbs.length > 1
    spacing: Style.space(2)

    Repeater {
      model: root.store ? root.store.crumbs : []
      delegate: Row {
        id: crumb
        required property var modelData
        required property int index
        readonly property bool last: index === root.store.crumbs.length - 1
        // every step shares the width, so a deep path still fits the narrow card
        readonly property real cap: Math.max(Style.space(36),
          (root.width - (root.store.crumbs.length - 1) * Style.space(16)) / root.store.crumbs.length - Style.space(12))
        height: crumbRow.height
        spacing: Style.space(2)

        Text {
          visible: crumb.index > 0
          anchors.verticalCenter: parent.verticalCenter
          text: "›"
          color: root.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }
        Rectangle {
          anchors.verticalCenter: parent.verticalCenter
          width: Math.min(crumbText.implicitWidth, crumb.cap) + Style.space(12)
          height: Style.space(22)
          radius: Style.cornerRadius > 0 ? Style.space(4) : 0
          color: crumbTap.hovered && !crumb.last ? Style.hoverFillFor(root.ink, Commons.Color.accent) : "transparent"
          Text {
            id: crumbText
            anchors.centerIn: parent
            width: Math.min(implicitWidth, crumb.cap)
            text: crumb.modelData.name
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: crumb.last ? root.ink : root.dim
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
            font.bold: crumb.last
          }
          HoverHandler { id: crumbTap; cursorShape: crumb.last ? Qt.ArrowCursor : Qt.PointingHandCursor }
          TapHandler { enabled: !crumb.last; onTapped: root.store.goTo(crumb.modelData.q) }
        }
      }
    }
  }

  // ---- "<drive> was removed": what was on screen stays, the way out is one click
  Rectangle {
    id: banner
    anchors.top: crumbRow.visible ? crumbRow.bottom : (tabRow.visible ? tabRow.bottom : header.bottom)
    anchors.topMargin: Style.space(4)
    anchors.left: parent.left
    anchors.right: parent.right
    visible: !root.pageOpen && root.ejectState !== "safe" && (root.store ? root.store.removed : false)
    height: visible ? bannerRow.implicitHeight + Style.space(16) : 0
    radius: Style.cornerRadius > 0 ? Style.space(6) : 0
    readonly property bool unsafe: root.store && root.store.removedInfo ? root.store.removedInfo.unsafe === true : false
    readonly property color tone: unsafe ? Commons.Color.urgent : Commons.Color.warning
    color: Commons.Util.alpha(tone, 0.14)
    border.width: 1
    border.color: Commons.Util.alpha(tone, 0.5)

    Row {
      id: bannerRow
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.margins: Style.space(8)
      spacing: Style.space(8)
      Text {
        id: bannerIcon
        text: "\u{F0026}"
        color: banner.tone
        font.family: Style.font.family
        font.pixelSize: Style.font.icon
      }
      Text {
        width: parent.width - bannerIcon.width - dismiss.width - parent.spacing * 2
        text: (banner.unsafe ? strings.t("removed.unsafe") : strings.t("removed.banner"))
          .arg(root.store && root.store.removedInfo ? root.store.removedInfo.name : root.name)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: root.ink
        font.family: Style.font.family
        font.pixelSize: Style.font.bodySmall
      }
      Rectangle {
        id: dismiss
        width: dismissText.implicitWidth + Style.space(16)
        height: Style.space(22)
        radius: Style.cornerRadius > 0 ? Style.space(4) : 0
        color: dismissTap.hovered ? Style.hoverFillFor(root.ink, Commons.Color.accent) : Commons.Util.alpha(root.ink, 0.08)
        Text {
          id: dismissText
          anchors.centerIn: parent
          text: strings.t("removed.dismiss")
          color: root.ink
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }
        HoverHandler { id: dismissTap; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: root.store.dismissRemoved() }
      }
    }
  }

  // ---- "<drive> is still in use": the folder stays; what holds it is named, then one more try
  Rectangle {
    id: busyBanner
    anchors.top: crumbRow.visible ? crumbRow.bottom : (tabRow.visible ? tabRow.bottom : header.bottom)
    anchors.topMargin: Style.space(4)
    anchors.left: parent.left
    anchors.right: parent.right
    visible: !root.pageOpen && !banner.visible && (root.ejectState === "busy" || root.ejectState === "failed")
    height: visible ? busyColumn.implicitHeight + Style.space(16) : 0
    radius: Style.cornerRadius > 0 ? Style.space(6) : 0
    readonly property var who: root.store && root.store.ejectError
      ? Model.holderSummary(root.store.ejectError.holders, 3) : { names: [], more: 0 }
    color: Commons.Util.alpha(Commons.Color.warning, 0.14)
    border.width: 1
    border.color: Commons.Util.alpha(Commons.Color.warning, 0.5)

    Column {
      id: busyColumn
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.margins: Style.space(8)
      spacing: Style.space(6)
      Text {
        width: parent.width
        text: root.ejectState === "busy" ? strings.t("eject.busy.title").arg(root.name) : strings.t("eject.failed").arg(root.name)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: root.ink
        font.family: Style.font.family
        font.pixelSize: Style.font.bodySmall
        font.bold: true
      }
      Text {
        visible: root.ejectState === "busy"
        width: parent.width
        text: busyBanner.who.names.length === 0 ? strings.t("eject.busy.unknown")
          : busyBanner.who.more > 0
            ? strings.t("eject.busy.byMore").arg(busyBanner.who.names.join(", ")).arg(busyBanner.who.more)
            : strings.t("eject.busy.by").arg(busyBanner.who.names.join(", "))
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }
      Row {
        spacing: Style.space(6)
        Rectangle {
          width: retryText.implicitWidth + Style.space(16)
          height: Style.space(22)
          radius: Style.cornerRadius > 0 ? Style.space(4) : 0
          color: retryTap.hovered ? Style.hoverFillFor(root.ink, Commons.Color.accent) : Commons.Util.alpha(root.ink, 0.08)
          Text {
            id: retryText
            anchors.centerIn: parent
            text: strings.t("eject.busy.retry")
            color: root.ink
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
          }
          HoverHandler { id: retryTap; cursorShape: Qt.PointingHandCursor }
          TapHandler { onTapped: root.store.startEject() }
        }
        Rectangle {
          width: laterText.implicitWidth + Style.space(16)
          height: Style.space(22)
          radius: Style.cornerRadius > 0 ? Style.space(4) : 0
          color: laterTap.hovered ? Style.hoverFillFor(root.ink, Commons.Color.accent) : "transparent"
          Text {
            id: laterText
            anchors.centerIn: parent
            text: strings.t("eject.busy.dismiss")
            color: root.dim
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
          }
          HoverHandler { id: laterTap; cursorShape: Qt.PointingHandCursor }
          TapHandler { onTapped: root.store.dismissEject() }
        }
      }
    }
  }

  // ---- body
  Item {
    id: body
    anchors.top: busyBanner.visible ? busyBanner.bottom : (banner.visible ? banner.bottom : (crumbRow.visible ? crumbRow.bottom : (tabRow.visible ? tabRow.bottom : header.bottom)))
    anchors.topMargin: Style.space(4)
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.bottom: parent.bottom

    GridView {
      id: grid
      anchors.fill: parent
      visible: root.browsing
      clip: true
      cellWidth: root.cell
      cellHeight: root.cell + Style.space(22)
      // two screens of thumbnails beyond the edge stay built, so a fast scroll has pictures ready
      cacheBuffer: Math.max(0, height * 2)
      boundsBehavior: Flickable.StopAtBounds
      reuseItems: true
      model: root.store ? root.store.model : null
      onContentYChanged: if (root.store && !root.restoring) root.store.scrollY = contentY
      delegate: Tile {
        width: grid.cellWidth
        height: grid.cellHeight
        focused: root.keyNav && index === root.focusIndex
        canDrag: root.store ? root.store.canDrag : false
        selected: !!root.selected[q]
        Accessible.role: Accessible.ListItem
        Accessible.name: dir ? strings.t("tile.folder").arg(name) : (selected ? strings.t("tile.selected").arg(name) : name)
        payloadFor: function(i) { return root.dragPayload(i) }
        onActivated: function(q, dir) {
          root.plainClick(index)
          if (dir) root.store.openFolder(q)
        }
        onHoverChanged: function(over) { if (over) root.hoverIndex = index; else if (root.hoverIndex === index) root.hoverIndex = -1 }
        onToggled: function(i) { root.selectToggle(i) }
        onRanged: function(i) { root.selectRange(i) }
        onDragStarted: root.dragStarted()
        onDragEnded: root.dragEnded()
      }
    }

    // reading the folder
    Text {
      anchors.centerIn: parent
      visible: root.browsing && root.store.listing && root.store.count === 0
      text: strings.t("folder.loading")
      color: root.dim
      font.family: Style.font.family
      font.pixelSize: Style.font.body
    }

    // the folder has nothing in it
    Message {
      visible: root.browsing && root.store && !root.store.listing && root.store.count === 0
        && !root.store.listError && !root.store.removed
      glyph: "\u{F024B}"
      title: strings.t("folder.empty")
    }

    Message {
      visible: root.browsing && root.store && !!root.store.listError && !root.store.removed
      glyph: "\u{F0026}"
      tone: Commons.Color.urgent
      title: strings.t("listError.title")
      hint: strings.t("listError.hint")
      action: strings.t("error.retry")
      onActed: root.store.retry()
    }

    Rectangle {
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.bottom: parent.bottom
      visible: root.browsing && root.store.truncated
      height: truncText.implicitHeight + Style.space(8)
      color: Commons.Color.popups.background
      Text {
        id: truncText
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: Style.space(8)
        anchors.rightMargin: Style.space(8)
        anchors.verticalCenter: parent.verticalCenter
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        text: strings.t("folder.truncated")
        color: root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }
    }

    // ---- the preview: letterboxed in the card, picture upright by its EXIF orientation
    Rectangle {
      id: previewPane
      anchors.fill: parent
      visible: root.previewOpen
      color: Commons.Color.popups.background
      readonly property var info: root.previewInfo
      readonly property bool shown: !!info && (info.status === "ok" || info.status === "original")
      readonly property var turn: Model.orientation(info && info.orient ? info.orient : 1)
      readonly property bool turned: turn.rot % 180 !== 0
      MouseArea { anchors.fill: parent }   // nothing underneath reacts
      TapHandler { onTapped: root.closePreview() }

      Item {
        id: stage
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: previewCaption.top
        anchors.margins: Style.space(4)
        clip: true

        Image {
          id: pic
          visible: previewPane.shown && status === Image.Ready
          anchors.centerIn: parent
          // a quarter turn swaps the box the picture is fitted to
          width: previewPane.turned ? stage.height : stage.width
          height: previewPane.turned ? stage.width : stage.height
          rotation: previewPane.turn.rot
          transform: Scale { origin.x: pic.width / 2; origin.y: pic.height / 2; xScale: previewPane.turn.flip ? -1 : 1 }
          source: previewPane.shown && root.previewOpen ? Model.fileUrl(previewPane.info.path) : ""
          fillMode: Image.PreserveAspectFit
          asynchronous: true
          cache: false
          autoTransform: false
          sourceSize: Qt.size(Math.ceil(Math.max(stage.width, stage.height) * 2), Math.ceil(Math.max(stage.width, stage.height) * 2))
        }

        Text {
          anchors.centerIn: parent
          visible: root.previewOpen && (!previewPane.info || (previewPane.shown && pic.status === Image.Loading))
          text: strings.t("preview.loading")
          color: root.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        // nothing to show for this one: its glyph and name, plain
        Message {
          visible: root.previewOpen && !!previewPane.info
            && (!previewPane.shown || pic.status === Image.Error)
          glyph: root.previewRow ? Model.glyph(root.previewRow.kind, false) : ""
          title: root.previewRow ? root.previewRow.name : ""
          hint: !previewPane.info ? "" : (previewPane.info.reason === "no-decoder" ? strings.t("preview.noDecoder")
            : (previewPane.info.reason === "unreadable" ? strings.t("preview.unreadable") : strings.t("preview.none")))
        }
      }

      Item {
        id: previewCaption
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Style.space(26)
        Text {
          anchors.left: parent.left
          anchors.leftMargin: Style.space(8)
          anchors.right: placeText.left
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          text: root.previewRow ? root.previewRow.name : ""
          textFormat: Text.PlainText
          elide: Text.ElideMiddle
          color: root.ink
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
        Text {
          id: placeText
          anchors.right: parent.right
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          text: root.previewPlace
          color: root.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }
      }
    }

    // the drive is being let go: the files stay put underneath until it says it is done
    Rectangle {
      anchors.fill: parent
      visible: root.ejectState === "ejecting"
      color: Commons.Util.alpha(Commons.Color.popups.background, 0.86)
      MouseArea { anchors.fill: parent }
      Message {
        glyph: "\u{F01EA}"
        tone: Commons.Color.accent
        title: strings.t("eject.working").arg(root.name)
        hint: strings.t("eject.working.hint")
      }
    }

    Message {
      visible: root.screen === "ejected"
      glyph: "\u{F05E0}"
      tone: Commons.Color.accent
      title: strings.t("eject.safe.title")
      hint: strings.t("eject.safe.hint").arg(root.name)
      action: strings.t("eject.safe.done")
      onActed: root.store.dismissEject()
    }

    Message {
      visible: root.screen === "helper"
      glyph: "\u{F0026}"
      tone: Commons.Color.urgent
      title: strings.t("helper.title")
      hint: strings.t("helper.hint")
    }

    Message {
      visible: root.screen === "none"
      glyph: "\u{F0553}"
      title: strings.t("none.title")
      hint: strings.t("none.hint")
    }

    Message {
      visible: root.screen === "mounting"
      glyph: Model.driveGlyph(root.volume ? root.volume.camera : false)
      title: strings.t("mounting.title").arg(root.name)
      hint: strings.t("mounting.hint")
    }

    Message {
      visible: root.screen === "unsupported"
      glyph: "\u{F0026}"
      tone: Commons.Color.warning
      title: strings.t("unsupported.title")
      hint: (root.volume && root.volume.fstype ? strings.t("unsupported.format").arg(root.volume.fstype) : strings.t("unsupported.generic"))
        + " " + strings.t("unsupported.hint")
    }

    Message {
      visible: root.screen === "locked"
      glyph: "\u{F033E}"
      tone: Commons.Color.warning
      title: strings.t("locked.title").arg(root.name)
      hint: strings.t("locked.hint")
    }

    Message {
      visible: root.screen === "error"
      glyph: "\u{F0026}"
      tone: Commons.Color.urgent
      title: strings.t("error.title").arg(root.name)
      hint: strings.t("error.hint")
      action: strings.t("error.retry")
      onActed: root.store.retryMount()
    }
  }

  // ---- help page: what the mouse and keyboard do, and what the card does. Opened by the "?".
  Item {
    id: helpPage
    anchors.top: header.bottom
    anchors.topMargin: Style.space(4)
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.bottom: parent.bottom
    visible: root.helpOpen
    implicitHeight: helpColumn.implicitHeight + Style.space(8)

    Rectangle { anchors.fill: parent; color: Commons.Color.popups.background }
    MouseArea { anchors.fill: parent }

    readonly property var mouseRows: [["help.click", "help.click.d"], ["help.ctrlClick", "help.ctrlClick.d"],
      ["help.shiftClick", "help.shiftClick.d"], ["help.drag", "help.drag.d"]]
    readonly property var keyRows: [["help.arrows", "help.arrows.d"], ["help.enter", "help.enter.d"],
      ["help.backspace", "help.backspace.d"], ["help.ctrlA", "help.ctrlA.d"], ["help.ctrlTab", "help.ctrlTab.d"],
      ["help.ctrlE", "help.ctrlE.d"], ["help.helpKey", "help.helpKey.d"],
      ["help.settingsKey", "help.settingsKey.d"], ["help.esc", "help.esc.d"]]
    readonly property var aboutLines: ["help.about.order", "help.about.camera", "help.about.drag", "help.about.eject"]

    Column {
      id: helpColumn
      width: parent.width
      spacing: Style.space(4)

      Text {
        text: strings.t("help.mouse")
        color: Commons.Color.accent
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: true
      }
      Repeater {
        model: helpPage.mouseRows
        delegate: Row {
          required property var modelData
          width: helpColumn.width
          spacing: Style.space(8)
          Text { width: Style.space(96); text: strings.t(modelData[0]); wrapMode: Text.Wrap; color: root.ink; font.family: Style.font.family; font.pixelSize: Style.font.bodySmall; font.bold: true }
          Text { width: parent.width - Style.space(104); text: strings.t(modelData[1]); wrapMode: Text.Wrap; color: root.dim; font.family: Style.font.family; font.pixelSize: Style.font.bodySmall }
        }
      }
      Item { width: 1; height: Style.space(6) }
      Text {
        text: strings.t("help.keys")
        color: Commons.Color.accent
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: true
      }
      Repeater {
        model: helpPage.keyRows
        delegate: Row {
          required property var modelData
          width: helpColumn.width
          spacing: Style.space(8)
          Text { width: Style.space(96); text: strings.t(modelData[0]); wrapMode: Text.Wrap; color: root.ink; font.family: Style.font.family; font.pixelSize: Style.font.bodySmall; font.bold: true }
          Text { width: parent.width - Style.space(104); text: strings.t(modelData[1]); wrapMode: Text.Wrap; color: root.dim; font.family: Style.font.family; font.pixelSize: Style.font.bodySmall }
        }
      }
      Item { width: 1; height: Style.space(6) }
      Repeater {
        model: helpPage.aboutLines
        delegate: Text {
          required property string modelData
          width: helpColumn.width
          text: strings.t(modelData)
          wrapMode: Text.Wrap
          color: root.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }
      }
    }
  }

  // ---- settings page: covers the body, changes apply as they are clicked
  Item {
    id: settingsPage
    anchors.top: header.bottom
    anchors.topMargin: Style.space(4)
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.bottom: parent.bottom
    visible: root.settingsOpen
    implicitHeight: settingsColumn.implicitHeight + Style.space(8)

    Rectangle { anchors.fill: parent; color: Commons.Color.popups.background }   // hides the folder underneath
    MouseArea { anchors.fill: parent }   // and nothing underneath reacts

    Column {
      id: settingsColumn
      width: parent.width
      spacing: Style.space(8)

      Toggle {
        width: parent.width
        foreground: root.ink
        label: strings.t("settings.autoDrop")
        description: strings.t("settings.autoDrop.hint")
        checked: root.autoDrop
        onClicked: root.settingChanged("autoDrop", !root.autoDrop)
      }
      Toggle {
        width: parent.width
        foreground: root.ink
        label: strings.t("settings.alwaysShow")
        description: strings.t("settings.alwaysShow.hint")
        checked: root.alwaysShow
        onClicked: root.settingChanged("alwaysShow", !root.alwaysShow)
      }
    }
  }
}
