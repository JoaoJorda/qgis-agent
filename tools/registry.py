"""Registro das ferramentas que o agente pode chamar.

    @tool("nome", "descrição pro modelo", {"param": {...}}, ["param"], confirm=preview)
    def nome(param):
        return {...}          # dict/list/str -> vira o tool_result (compactado)

confirm:
  - None/False  -> executa direto
  - callable    -> recebe os MESMOS argumentos da tool e devolve o texto da confirmação
                   (ex.: "Vai apagar 347 feições de Lotes"), ou "" quando aquela chamada não
                   precisa confirmar. Se ele levantar erro, o erro volta para o modelo.
Regra do projeto: tool que altera ou descarta dado existente tem confirm.
"""
import inspect
import json
import traceback

from .compat import MSG_INFO

RESULT_LIMIT = 8000  # caracteres por tool_result: resultado grande polui o contexto

_TOOLS = {}


def tool(name, description, properties=None, required=None, confirm=None):
    def decorator(fn):
        _TOOLS[name] = {
            "fn": fn,
            "confirm": confirm,
            "module": fn.__module__.split(".")[-1],
            "schema": {
                "name": name,
                "description": description,
                "input_schema": {"type": "object", "properties": properties or {}, "required": required or []},
            },
        }
        return fn

    return decorator


def all_tools():
    return _TOOLS


def schemas():
    """Schemas para o modelo. cache_control na última tool: o bloco de tools vira prefixo cacheado."""
    out = [t["schema"] for t in _TOOLS.values()]
    if out:
        out[-1] = dict(out[-1], cache_control={"type": "ephemeral"})
    return out


def _log(msg, level=MSG_INFO):
    try:
        from qgis.core import QgsMessageLog

        QgsMessageLog.logMessage(msg, "QGIS Agent", level)
    except Exception:
        pass


def _shrink(obj, n):
    if isinstance(obj, list):
        extra = [f"... +{len(obj) - n} itens omitidos"] if len(obj) > n else []
        return [_shrink(x, n) for x in obj[:n]] + extra
    if isinstance(obj, dict):
        return {k: _shrink(v, n) for k, v in obj.items()}
    if isinstance(obj, str) and len(obj) > 400:
        return obj[:400] + "…"
    return obj


def compact(out, limit=RESULT_LIMIT):
    """Serializa o resultado mantendo JSON válido: encolhe listas antes de cortar texto."""
    if isinstance(out, str):
        return out if len(out) <= limit else out[:limit] + "\n…[truncado]"
    text = json.dumps(out, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return text
    for n in (50, 20, 10, 5, 2):
        text = json.dumps(_shrink(out, n), ensure_ascii=False, default=str)
        if len(text) <= limit:
            return text
    return text[:limit] + "…[truncado]"


def _bad_args(name, err):
    props = list(_TOOLS[name]["schema"]["input_schema"]["properties"])
    return {"content": f"Argumentos inválidos para {name}: {err}. Parâmetros aceitos: {props}", "is_error": True}


def execute(name, args):
    t = _TOOLS.get(name)
    if t is None:
        return {"content": f"Tool desconhecida: {name}. Use apenas as tools disponíveis.", "is_error": True}
    args = args or {}
    _log(f"{name} {json.dumps(args, ensure_ascii=False, default=str)[:500]}")

    # argumentos conferidos ANTES de rodar: um TypeError de dentro da tool é erro comum, não "argumento inválido"
    try:
        inspect.signature(t["fn"]).bind(**args)
    except TypeError as e:
        return _bad_args(name, e)

    if t["confirm"]:
        try:
            message = t["confirm"](**args) if callable(t["confirm"]) else f"O agente quer executar {name}."
        except Exception as e:
            return {"content": f"Erro: {e}", "is_error": True}
        if message and not _ask_confirmation(name, message, args):
            return {"content": "O usuário NEGOU esta ação. Não tente de novo; pergunte o que ele prefere.", "is_error": True}

    try:
        out = t["fn"](**args)
    except Exception as e:
        _log(f"ERRO em {name}: {e}\n{traceback.format_exc(limit=4)}")
        return {"content": f"Erro: {e}", "is_error": True}
    return {"content": compact(out), "is_error": False}


def _ask_confirmation(name, message, args):
    """Diálogo que mostra O IMPACTO da ação (e o código inteiro, no caso do run_pyqgis)."""
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

    try:
        from qgis.utils import iface

        parent = iface.mainWindow() if iface else None
    except Exception:
        parent = None

    dlg = QDialog(parent)
    dlg.setWindowTitle("QGIS Agent — confirmar ação")
    layout = QVBoxLayout(dlg)
    label = QLabel(message)
    label.setWordWrap(True)
    layout.addWidget(label)

    code = args.get("code") if name == "run_pyqgis" else None
    if code:
        box = QPlainTextEdit(code)
        box.setReadOnly(True)
        box.setFont(QFont("Monospace"))
        box.setMinimumSize(620, 320)
        layout.addWidget(box)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No)
    buttons.button(QDialogButtonBox.StandardButton.Yes).setText("Executar")
    buttons.button(QDialogButtonBox.StandardButton.No).setText("Cancelar")
    buttons.button(QDialogButtonBox.StandardButton.No).setDefault(True)
    approved = {"ok": False}

    def _yes():
        approved["ok"] = True
        dlg.accept()

    buttons.accepted.connect(_yes)
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)
    dlg.exec()
    return approved["ok"]
