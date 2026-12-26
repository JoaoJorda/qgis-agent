from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QAction


class QgisAgentPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.dock = None
        self.action = None

    def initGui(self):
        from .ui.chat_dock import ChatDock

        self.dock = ChatDock(self.iface)
        self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)

        self.action = QAction("QGIS Agent", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setChecked(True)
        self.action.triggered.connect(self.dock.setVisible)
        self.dock.visibilityChanged.connect(self.action.setChecked)

        self.iface.addPluginToMenu("&QGIS Agent", self.action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        if self.dock:
            self.dock.agent.cancel()  # interrompe chamada em andamento antes de fechar
        if self.action:
            self.iface.removePluginMenu("&QGIS Agent", self.action)
            self.iface.removeToolBarIcon(self.action)
        if self.dock:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
        self.dock = None
        self.action = None
