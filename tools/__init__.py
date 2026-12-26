"""Carrega os módulos de tools (o decorator @tool registra cada uma).

Cada módulo é importado isolado: se um quebrar numa versão do QGIS, os outros seguem
funcionando e o erro aparece no chat e no painel Mensagens de Log > QGIS Agent.
"""
import importlib
import traceback

from . import registry  # noqa: F401

_MODULES = [
    "consulta",          # entender dados + seleção (8)
    "camadas",           # adicionar (arquivo/mapa base), remover, propriedades, exportar (4)
    "interacao",         # clicar/desenhar no mapa, achar arquivos (2)
    "mapa",              # navegação, medição, CRS (3)
    "atributos",         # calculadora de campo (1)
    "geoproc",           # buffer, recorte, dissolver, reprojetar, extrair (5)
    "terreno",           # MDE: baixar, curvas, relevo, declividade, estatística, perfil (6)
    "hidrologia",        # escoamento, acúmulo, erosão, bacia (1)
    "terraceamento",     # locar terraços, checar chuva/rompimento/volume (2)
    "processing_tools",  # qualquer outro algoritmo (3)
    "estilo",            # simbologia, rótulos, brilho/contraste (2)
    "saida",             # salvar projeto, exportar mapa (2)
    "plugins",           # buscar e instalar plugins (1)
    "pyqgis_exec",       # último recurso (1)
]

LOAD_ERRORS = {}

for _m in _MODULES:
    try:
        importlib.import_module(f"{__name__}.{_m}")
    except Exception:
        LOAD_ERRORS[_m] = traceback.format_exc()

if LOAD_ERRORS:
    try:
        from qgis.core import QgsMessageLog

        from .compat import MSG_CRITICAL

        for _m, _tb in LOAD_ERRORS.items():
            QgsMessageLog.logMessage(f"Módulo '{_m}' falhou ao carregar:\n{_tb}", "QGIS Agent", MSG_CRITICAL)
    except Exception:
        pass
