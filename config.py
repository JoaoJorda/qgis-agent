"""Configurações (QgsSettings ou variável de ambiente)."""
import os

from qgis.core import QgsSettings

_NS = "qgis_agent/"

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 8192        # 4096 cortava run_pyqgis com código longo no meio
MAX_STEPS = 20           # chamadas ao modelo por pedido
MAX_SAME_FAILURE = 2     # mesma tool + mesmos argumentos falhando N vezes -> o agente para e pergunta
RETRIES = 3              # novas tentativas em erro temporário da API (429/5xx/529)
# Outras configurações (⚙): data_folders (pastas separadas por ;), output_folder, dem_url_template


def get_setting(key, default=""):
    return QgsSettings().value(_NS + key, default)


def set_setting(key, value):
    QgsSettings().setValue(_NS + key, value)


def api_key():
    return os.environ.get("ANTHROPIC_API_KEY") or get_setting("api_key")


def model():
    return get_setting("model", DEFAULT_MODEL) or DEFAULT_MODEL
