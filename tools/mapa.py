"""Mapa, medição e CRS (3 tools)."""
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea, QgsProject

from .base import LAYER, find_layer, vlayer
from .compat import geom_kind
from .registry import tool


def _canvas():
    from qgis.utils import iface

    if iface is None:
        raise RuntimeError("Sem interface do QGIS (rodando fora do QGIS Desktop).")
    return iface.mapCanvas()


@tool(
    "navigate_map",
    "Move o mapa. action: 'layer' (zoom na camada), 'selection' (zoom nas selecionadas), 'feature' (zoom numa feição "
    "pelo id), 'full' (tudo), 'scale' (escala 1:N), 'in'/'out' (aproximar/afastar).",
    {
        "action": {"type": "string", "enum": ["layer", "selection", "feature", "full", "scale", "in", "out"]},
        "layer": {"type": "string", "description": "Para layer/selection/feature"},
        "feature_id": {"type": "integer", "description": "Para feature"},
        "scale": {"type": "number", "description": "Para scale: denominador (1:5000 -> 5000)"},
    },
    ["action"],
)
def navigate_map(action, layer="", feature_id=None, scale=None):
    c = _canvas()
    if action == "layer":
        lyr = find_layer(layer)
        prj = QgsProject.instance()
        rect = QgsCoordinateTransform(lyr.crs(), c.mapSettings().destinationCrs(), prj).transformBoundingBox(lyr.extent())
        rect.scale(1.05)
        c.setExtent(rect)
    elif action == "selection":
        lyr = vlayer(layer)
        if not lyr.selectedFeatureCount():
            raise ValueError(f"Não há feições selecionadas em '{lyr.name()}'.")
        c.zoomToSelected(lyr)
    elif action == "feature":
        if feature_id is None:
            raise ValueError("Informe feature_id.")
        c.zoomToFeatureIds(vlayer(layer), {int(feature_id)})
    elif action == "full":
        c.zoomToFullExtent()
    elif action == "scale":
        if not scale:
            raise ValueError("Informe scale.")
        c.zoomScale(float(scale))
    elif action in ("in", "out"):
        c.zoomIn() if action == "in" else c.zoomOut()
    else:
        raise ValueError("action inválida.")
    c.refresh()
    return {"acao": action, "escala": round(c.scale())}


@tool(
    "measure_layer",
    "Área (polígonos) ou comprimento (linhas), medido no elipsoide (correto mesmo em graus). Total da camada, "
    "e com per_feature=true a medida de CADA feição (ex.: hectares de cada talhão), identificada por label_field.",
    {"layer": LAYER, "only_selected": {"type": "boolean"},
     "per_feature": {"type": "boolean", "description": "Listar a medida de cada feição"},
     "label_field": {"type": "string", "description": "Campo que identifica cada feição (ex.: nome do talhão)"}},
    ["layer"],
)
def measure_layer(layer, only_selected=False, per_feature=False, label_field=""):
    lyr = vlayer(layer)
    kind = geom_kind(lyr)
    if kind not in ("linha", "polígono"):
        raise ValueError("Só mede camadas de linhas ou polígonos.")
    prj = QgsProject.instance()
    da = QgsDistanceArea()
    da.setSourceCrs(lyr.crs(), prj.transformContext())
    ell = prj.ellipsoid()
    da.setEllipsoid(ell if ell and ell != "NONE" else "WGS84")
    if label_field and lyr.fields().indexOf(label_field) < 0:
        raise ValueError(f"Campo '{label_field}' não existe. Campos: {lyr.fields().names()}")
    total, n, items = 0.0, 0, []
    for f in (lyr.getSelectedFeatures() if only_selected else lyr.getFeatures()):
        if f.hasGeometry():
            m = da.measureArea(f.geometry()) if kind == "polígono" else da.measureLength(f.geometry())
            total += m
            n += 1
            if per_feature:
                ident = f[label_field] if label_field else f.id()
                items.append({"feicao": ident, "ha": round(m / 1e4, 2)} if kind == "polígono"
                             else {"feicao": ident, "m": round(m, 1)})
    if kind == "polígono":
        out = {"camada": lyr.name(), "feicoes": n, "area_ha": round(total / 1e4, 2), "area_m2": round(total, 1)}
    else:
        out = {"camada": lyr.name(), "feicoes": n, "comprimento_m": round(total, 1), "comprimento_km": round(total / 1e3, 3)}
    if per_feature:
        out["por_feicao"] = items
    return out


def utm_codes(lon, lat):
    """(zona, EPSG WGS84 UTM, EPSG SIRGAS 2000 UTM ou None)."""
    zone = max(1, min(60, int((lon + 180) // 6) + 1))
    south = lat < 0
    wgs = (32700 if south else 32600) + zone
    sirgas = None
    if south and 17 <= zone <= 25:
        sirgas = 31977 + (zone - 17)
    elif not south and 18 <= zone <= 22:
        sirgas = 31972 + (zone - 18)
    return zone, wgs, sirgas


@tool(
    "suggest_utm_crs",
    "Sugere o CRS em metros (UTM) certo para uma camada, pelo centro dela. No Brasil recomenda SIRGAS 2000 / UTM. "
    "Use antes de buffer/distância quando a camada estiver em graus.",
    {"layer": LAYER},
    ["layer"],
)
def suggest_utm_crs(layer):
    lyr = find_layer(layer)
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    rect = QgsCoordinateTransform(lyr.crs(), wgs84, QgsProject.instance()).transformBoundingBox(lyr.extent())
    c = rect.center()
    zone, wgs, sirgas = utm_codes(c.x(), c.y())
    out = {"camada": lyr.name(), "crs_atual": lyr.crs().authid(), "em_graus": lyr.crs().isGeographic(),
           "zona_utm": f"{zone}{'S' if c.y() < 0 else 'N'}", "wgs84_utm": f"EPSG:{wgs}"}
    if sirgas and QgsCoordinateReferenceSystem(f"EPSG:{sirgas}").isValid():
        out["recomendado"] = f"EPSG:{sirgas}"
        out["descricao"] = QgsCoordinateReferenceSystem(f"EPSG:{sirgas}").description()
    else:
        out["recomendado"] = f"EPSG:{wgs}"
    return out
