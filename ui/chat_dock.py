import json
import os
from html import escape

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QTextCursor, QTextDocument, QTextDocumentFragment
from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import config
from ..agent.core import Agent


class ChatInput(QPlainTextEdit):
    submitted = pyqtSignal()

    def keyPressEvent(self, event):  # noqa: N802
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if is_enter and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()  # Enter envia; Shift+Enter quebra linha
            return
        super().keyPressEvent(event)


class ChatDock(QDockWidget):
    def __init__(self, iface):
        super().__init__("QGIS Agent", iface.mainWindow())
        self.setObjectName("QgisAgentDock")

        self.agent = Agent(self)
        self.agent.text.connect(self._on_text)
        self.agent.tool_called.connect(self._on_tool)
        self.agent.tool_finished.connect(self._on_tool_done)
        self.agent.tool_output.connect(self._on_tool_output)
        self.agent.status.connect(lambda t: self.status.setText(t))
        self.agent.error.connect(lambda t: self._html(f"<p style='color:#d33'><b>⚠</b> {escape(t)}</p>"))
        self.agent.busy_changed.connect(self._on_busy)

        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(True)
        self.input = ChatInput()
        self.input.setPlaceholderText("Peça algo ao QGIS… (Enter envia, Shift+Enter quebra linha)")
        self.input.setFixedHeight(70)
        self.input.submitted.connect(self._send)

        self.status = QLabel("")
        self.btn_send = QPushButton("Enviar")
        self.btn_send.clicked.connect(self._send)
        self.btn_stop = QPushButton("Parar")
        self.btn_stop.clicked.connect(self.agent.cancel)
        self.btn_stop.setVisible(False)
        btn_new = QPushButton("Nova conversa")
        btn_new.clicked.connect(self._new_chat)
        btn_cfg = QPushButton("⚙")
        btn_cfg.setFixedWidth(34)
        btn_cfg.clicked.connect(self._configure)

        row = QHBoxLayout()
        row.addWidget(self.status, 1)
        for b in (btn_cfg, btn_new, self.btn_stop, self.btn_send):
            row.addWidget(b)
        layout = QVBoxLayout()
        layout.addWidget(self.view, 1)
        layout.addWidget(self.input)
        layout.addLayout(row)
        root = QWidget()
        root.setLayout(layout)
        self.setWidget(root)

        from ..tools import LOAD_ERRORS, registry

        if LOAD_ERRORS:
            self._html("<p style='color:#d33'>Módulos que não carregaram: " + escape(", ".join(LOAD_ERRORS))
                       + ". Veja Mensagens de Log &gt; QGIS Agent.</p>")
        self._html(f"<p style='color:gray'><i>{len(registry.all_tools())} ferramentas prontas.</i></p>")

    # ---------------- render ----------------
    def _cursor_end(self):
        cur = self.view.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        return cur

    def _html(self, html):
        self._cursor_end().insertHtml(html + "<br>")
        self.view.ensureCursorVisible()

    def _on_text(self, text):
        self._html("<b>Agente:</b>")
        doc = QTextDocument()
        doc.setMarkdown(text)
        cur = self._cursor_end()
        cur.insertFragment(QTextDocumentFragment(doc))
        cur.insertHtml("<br>")
        self.view.ensureCursorVisible()

    def _on_tool(self, name, args):
        short = args if len(args) <= 160 else args[:160] + "…"
        self._pending_tool = f"🔧 {escape(name)} <span style='color:#999'>{escape(short)}</span>"

    def _on_tool_done(self, name, ok):
        mark = "✓" if ok else "✗"
        color = "gray" if ok else "#c60"
        self._html(f"<span style='color:{color}'>{mark} {getattr(self, '_pending_tool', escape(name))}</span>")

    def _on_tool_output(self, content):
        """Mostra no chat imagens que a tool gerou (ex.: gráfico do perfil do terreno)."""
        try:
            data = json.loads(content)
        except (ValueError, TypeError):
            return
        img = data.get("imagem") if isinstance(data, dict) else None
        if img and os.path.isfile(img):
            width = max(240, self.view.viewport().width() - 30)
            url = "file:///" + img.replace("\\", "/").lstrip("/")
            self._html(f"<img src='{url}' width='{width}'>")

    def _on_busy(self, busy):
        self.btn_send.setVisible(not busy)
        self.btn_stop.setVisible(busy)
        self.input.setReadOnly(busy)
        self.status.setText("Pensando…" if busy else "")

    # ---------------- ações ----------------
    def _send(self):
        text = self.input.toPlainText().strip()
        if not text or self.agent._busy:
            return
        self.input.clear()
        self._html(f"<p><b>Você:</b><br>{escape(text).replace(chr(10), '<br>')}</p>")
        self.agent.send(text)

    def _new_chat(self):
        self.agent.reset()
        self.view.clear()

    def _configure(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("QGIS Agent — configurações")
        form = QFormLayout(dlg)
        key = QLineEdit()
        key.setEchoMode(QLineEdit.EchoMode.Password)
        key.setPlaceholderText("vazio = manter a atual (ou use a variável ANTHROPIC_API_KEY)")
        model = QLineEdit(config.model())
        folders = QLineEdit(config.get_setting("data_folders") or "")
        folders.setPlaceholderText("Pastas onde ficam voos, MDEs, shapes... separadas por ;")
        out = QLineEdit(config.get_setting("output_folder") or "")
        out.setPlaceholderText("vazio = agente_saidas/ ao lado do projeto")

        def add_folder():
            d = QFileDialog.getExistingDirectory(dlg, "Pasta de dados")
            if d:
                folders.setText(";".join([p for p in folders.text().split(";") if p.strip()] + [d]))

        btn_add = QPushButton("Adicionar pasta…")
        btn_add.clicked.connect(add_folder)
        form.addRow("API key", key)
        form.addRow("Modelo", model)
        form.addRow("Pastas de dados", folders)
        form.addRow("", btn_add)
        form.addRow("Pasta de saídas", out)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        dlg.resize(560, 0)
        if not dlg.exec():
            return
        if key.text().strip():
            config.set_setting("api_key", key.text().strip())
        if model.text().strip():
            config.set_setting("model", model.text().strip())
        config.set_setting("data_folders", folders.text().strip())
        config.set_setting("output_folder", out.text().strip())
