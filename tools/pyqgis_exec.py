"""Escape hatch (1 tool): PyQGIS arbitrário. Sempre pede aprovação mostrando o código inteiro."""
import contextlib
import io
import os
import shutil
from datetime import datetime

from qgis.core import QgsProject

from .registry import tool


def _backup_project():
    f = QgsProject.instance().fileName()
    if not f or not os.path.isfile(f):
        return None
    folder = os.path.join(os.path.dirname(f), "_agent_backups")
    os.makedirs(folder, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(f))
    dst = os.path.join(folder, f"{stem}_{datetime.now():%Y%m%d_%H%M%S}{ext}")
    shutil.copy2(f, dst)
    return dst


def _preview(code):
    if not code.strip():
        raise ValueError("Código vazio.")
    return ("O agente quer rodar este código Python no seu QGIS. <b>Leia antes de aprovar.</b><br>"
            "Antes de rodar, o arquivo do projeto é copiado para _agent_backups/ "
            "(o backup NÃO cobre os dados das camadas).")


@tool(
    "run_pyqgis",
    "ÚLTIMO RECURSO: executa código PyQGIS quando nenhuma outra tool nem run_algorithm resolvem. Já disponíveis: "
    "qgis.core.*, iface, processing, os. Devolva saída com print() ou na variável `result`. O usuário vê o código e aprova.",
    {"code": {"type": "string", "description": "Código Python/PyQGIS"}},
    ["code"],
    confirm=_preview,
)
def run_pyqgis(code):
    backup = _backup_project()
    env = {}
    exec("import os\nfrom qgis.core import *\nfrom qgis.utils import iface\nimport processing", env)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(code, env)
    return {"stdout": buf.getvalue()[-4000:], "result": repr(env.get("result"))[:2000], "backup_projeto": backup}
