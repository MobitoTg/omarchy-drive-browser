import QtQuick
import qs.Commons
import qs.Ui

// M1 stub: shows that a drive is present. The thumbnail panel arrives in M2.
BarWidget {
  id: root
  moduleName: "mbito.drivedrop"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }
  Store { id: store }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    visible: store.volumes.length > 0
    text: "\u{F02DD}"
    active: false
    tooltipText: store.volumes.length > 0 ? strings.t("tooltip.present") : strings.t("tooltip.none")
  }
}
