"""Helpers compartilhados pelas tools + snapshot do projeto que vai para o modelo."""
import os

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsExpression,
    QgsProject,
    QgsRasterLayer,
    QgsUnitTypes,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor

from .compat import geom_kind

LAYER = {"type": "string", "description": "Nome ou id da camada"}
FIELD_TYPES = ["string", "integer", "double", "date", "datetime", "boolean"]
_REMOTE = {"postgres", "wfs", "oapif", "arcgisfeatureserver", "mssql", "oracle", "hana"}
_PT_COLORS = {
    "vermelho": "red", "azul": "blue", "verde": "green", "amarelo": "yellow", "preto": "black",
    "branco": "white", "cinza": "gray", "laranja": "orange", "roxo": "purple", "rosa": "pink",
    "marrom": "brown", "azul claro": "lightblue", "verde claro": "lightgreen", "verde escuro": "darkgreen",
}


def _iface():
    try:
        from qgis.utils import iface

        return iface
    except Exception:
        return None


def find_layer(ref):
    """Acha a camada por id, nome exato ou nome sem diferenciar maiúsculas."""
    prj = QgsProject.instance()
    ref = (ref or "").strip()
    lyr = prj.mapLayer(ref)
    if lyr is not None:
        return lyr
    matches = prj.mapLayersByName(ref)
    if not matches:
        low = ref.lower()
        matches = [l for l in prj.mapLayers().values() if l.name().lower() == low]
    if not matches:
        names = [l.name() for l in prj.mapLayers().values()][:30]
        raise ValueError(f"Camada não encontrada: '{ref}'. Camadas no projeto: {names}")
    if len(matches) > 1:
        ids = [l.id() for l in matches]
        raise ValueError(f"Há {len(matches)} camadas chamadas '{ref}'. Use o id: {ids}")
    return matches[0]


def vlayer(ref):
    lyr = find_layer(ref)
    if not isinstance(lyr, QgsVectorLayer):
        raise ValueError(f"'{lyr.name()}' não é uma camada vetorial.")
    return lyr


def rlayer(ref):
    lyr = find_layer(ref)
    if not isinstance(lyr, QgsRasterLayer):
        raise ValueError(f"'{lyr.name()}' não é uma camada raster.")
    return lyr


def field_index(lyr, field):
    idx = lyr.fields().indexOf(field)
    if idx < 0:
        raise ValueError(f"Campo '{field}' não existe em '{lyr.name()}'. Campos: {lyr.fields().names()}")
    return idx


def check_expr(expression):
    exp = QgsExpression(expression)
    if exp.hasParserError():
        raise ValueError(f"Expressão inválida: {exp.parserErrorString()}")
    return exp


def get_crs(authid):
    crs = QgsCoordinateReferenceSystem(authid)
    if not crs.isValid():
        raise ValueError(f"CRS inválido: {authid} (use algo como EPSG:31983)")
    return crs


def color(value):
    value = (value or "").strip()
    c = QColor(_PT_COLORS.get(value.lower(), value))
    if not c.isValid():
        raise ValueError(f"Cor inválida: {value} (use #RRGGBB ou um nome como vermelho, blue, darkgreen)")
    return c


def qtype(kind):
    """Tipo de campo amigável -> QVariant (Qt5) ou QMetaType (Qt6)."""
    names = {"string": ("String", "QString"), "integer": ("Int", "Int"), "double": ("Double", "Double"),
             "date": ("Date", "QDate"), "datetime": ("DateTime", "QDateTime"), "boolean": ("Bool", "Bool")}
    kind = (kind or "").lower()
    if kind not in names:
        raise ValueError(f"Tipo de campo inválido: {kind}. Use: {FIELD_TYPES}")
    qt5, qt6 = names[kind]
    try:
        from qgis.PyQt.QtCore import QVariant

        return getattr(QVariant, qt5)
    except (ImportError, AttributeError):
        from qgis.PyQt.QtCore import QMetaType

        return getattr(QMetaType.Type, qt6)


def free_path(path, overwrite=False):
    """Expande ~, cria a pasta e recusa sobrescrever arquivo existente."""
    path = os.path.expanduser((path or "").strip())
    if not path:
        raise ValueError("Informe um caminho de arquivo.")
    if os.path.isfile(path) and not overwrite:
        raise FileExistsError(f"Já existe um arquivo em {path}. Escolha outro nome (overwrite=true só se o usuário autorizar).")
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    return path


def layer_ref(lyr):
    return {"id": lyr.id(), "name": lyr.name()}


def _units(crs):
    if not crs.isValid():
        return "CRS indefinido"
    if crs.isGeographic():
        return "graus"
    try:
        return QgsUnitTypes.toString(crs.mapUnits())
    except Exception:
        return "projetado"


def project_snapshot(max_layers=50, max_detailed=15, max_fields=25):
    """Retrato do projeto enviado ao modelo a cada passo (evita chamadas de get_layer_info)."""
    prj = QgsProject.instance()
    root = prj.layerTreeRoot()
    iface = _iface()
    snap = {
        "projeto": os.path.basename(prj.fileName()) or "(não salvo)",
        "alteracoes_nao_salvas": prj.isDirty(),
        "crs_projeto": prj.crs().authid(),
    }
    if iface is not None:
        try:
            snap["escala_mapa"] = round(iface.mapCanvas().scale())
            active = iface.activeLayer()
            snap["camada_ativa"] = active.name() if active else None
        except Exception:
            pass

    layers, detailed = [], 0
    for lyr in list(prj.mapLayers().values())[:max_layers]:
        node = root.findLayer(lyr.id())
        item = {
            "id": lyr.id(),
            "nome": lyr.name(),
            "crs": lyr.crs().authid(),
            "unidade": _units(lyr.crs()),
            "visivel": bool(node.isVisible()) if node else False,
        }
        if isinstance(lyr, QgsVectorLayer):
            item["tipo"] = "vetor"
            item["geometria"] = geom_kind(lyr)
            if lyr.providerType().lower() not in _REMOTE:
                item["feicoes"] = lyr.featureCount()
            if lyr.selectedFeatureCount():
                item["selecionadas"] = lyr.selectedFeatureCount()
            if lyr.isEditable():
                item["em_edicao"] = True
                item["edicoes_pendentes"] = lyr.isModified()
            if lyr.subsetString():
                item["filtro"] = lyr.subsetString()
            if detailed < max_detailed:
                names = lyr.fields().names()
                item["campos"] = names[:max_fields] + ([f"... +{len(names) - max_fields}"] if len(names) > max_fields else [])
                detailed += 1
        elif isinstance(lyr, QgsRasterLayer):
            item["tipo"] = "raster"
            item["bandas"] = lyr.bandCount()
        else:
            item["tipo"] = "outro"
        layers.append(item)

    snap["camadas"] = layers
    total = len(prj.mapLayers())
    if total > max_layers:
        snap["camadas_omitidas"] = total - max_layers
    return snap
