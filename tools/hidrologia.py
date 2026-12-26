"""Hidrologia (1 tool) com GRASS r.watershed: escoamento, acúmulo, risco de erosão e bacia de um ponto."""
import math

from qgis.core import (
    QgsColorRampShader,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsSingleBandPseudoColorRenderer,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor

from . import raster as R
from .base import vlayer
from .compat import enum
from .registry import tool
from .terreno import DEM, MASK

DISCRETE = enum("Qgis.ShaderInterpolationMethod.Discrete", "QgsColorRampShader.Discrete")
OUTPUTS = ["escoamento", "acumulacao", "risco_erosao", "bacia"]


def _discrete(lyr, items):
    fcn = QgsColorRampShader()
    fcn.setColorRampType(DISCRETE)
    fcn.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor(c), lab) for v, c, lab in items])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(fcn)
    lyr.setRenderer(QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, shader))


def _style_accumulation(lyr, cell_m2):
    def cells(ha):
        return ha * 1e4 / cell_m2

    _discrete(lyr, [
        (cells(0.05), "#00000000", "< 0,05 ha"),
        (cells(0.5), "#c6dbef", "0,05–0,5 ha"),
        (cells(2), "#6baed6", "0,5–2 ha"),
        (cells(10), "#2171b5", "2–10 ha"),
        (float("inf"), "#08306b", "> 10 ha"),
    ])


def _outlet_point(outlet_x, outlet_y, outlet_crs, outlet_layer, target_crs):
    if outlet_layer:
        lyr = vlayer(outlet_layer)
        feats = list(lyr.getSelectedFeatures()) or list(lyr.getFeatures())[-1:]
        if not feats:
            raise ValueError(f"'{lyr.name()}' não tem pontos.")
        p = feats[0].geometry().centroid().asPoint()
        src_crs = lyr.crs()
    elif outlet_x is not None and outlet_y is not None:
        p = QgsPointXY(float(outlet_x), float(outlet_y))
        src_crs = QgsCoordinateReferenceSystem(outlet_crs) if outlet_crs else target_crs
    else:
        raise ValueError("Para 'bacia' informe o ponto: outlet_layer (ex.: 'Agente - pontos') ou outlet_x/outlet_y.")
    if src_crs != target_crs:
        p = QgsCoordinateTransform(src_crs, target_crs, QgsProject.instance()).transform(p)
    return p


def _snap_to_flow(acc_path, p, radius_m):
    """Move o ponto para a célula de maior acúmulo num raio (o exutório certo fica no talvegue)."""
    s = R.Sampler(acc_path)
    best, best_v = p, -1
    n = int(math.ceil(radius_m / s.px))
    c0 = int((p.x() - s.ext.xMinimum()) / s.px)
    r0 = int((s.ext.yMaximum() - p.y()) / s.py)
    for r in range(r0 - n, r0 + n + 1):
        for c in range(c0 - n, c0 + n + 1):
            if (r - r0) ** 2 + (c - c0) ** 2 > n * n:
                continue
            v = s._cell(r, c)
            if v is not None and abs(v) > best_v:
                best_v = abs(v)
                best = QgsPointXY(s.ext.xMinimum() + (c + 0.5) * s.px, s.ext.yMaximum() - (r + 0.5) * s.py)
    return best, best_v


@tool(
    "hydrology",
    "Hidrologia do terreno (GRASS): 'escoamento' = linhas por onde a água corre; 'acumulacao' = onde a água se "
    "concentra (área que drena para cada ponto); 'risco_erosao' = risco RELATIVO pelo fator topográfico LS "
    "(rampa × declividade); 'bacia' = área que contribui água para um ponto (exutório).",
    {"dem": DEM, **MASK,
     "outputs": {"type": "array", "items": {"type": "string", "enum": OUTPUTS}, "description": "Padrão ['escoamento','acumulacao']"},
     "outlet_layer": {"type": "string", "description": "bacia: camada com o ponto (selecionado ou o último), ex.: 'Agente - pontos'"},
     "outlet_x": {"type": "number"}, "outlet_y": {"type": "number"},
     "outlet_crs": {"type": "string", "description": "CRS de outlet_x/y (padrão = CRS do MDE)"},
     "snap_m": {"type": "number", "description": "bacia: raio para encaixar o ponto no talvegue (padrão 20 m)"},
     "stream_area_ha": {"type": "number", "description": "escoamento: área mínima drenada para virar linha (padrão 0,5 ha)"}},
    ["dem"],
)
def hydrology(dem, mask_layer="", only_selected=False, resolution_m=None, outputs=None, outlet_layer="", outlet_x=None,
              outlet_y=None, outlet_crs="", snap_m=20, stream_area_ha=0.5):
    outputs = outputs or ["escoamento", "acumulacao"]
    bad = [o for o in outputs if o not in OUTPUTS]
    if bad:
        raise ValueError(f"outputs inválidos: {bad}. Use {OUTPUTS}")
    src = R.dem(dem)
    path, res, notes = R.prepare_dem(dem, mask_layer, only_selected, resolution_m)
    cell_m2 = res * res
    thr = max(10, int(float(stream_area_ha) * 1e4 / cell_m2))
    acc, drain = R.new_path("acumulacao", "tif"), R.tmp_path("tif")
    params = {"elevation": path, "threshold": thr, "-a": True, "accumulation": acc, "drainage": drain,
              "GRASS_REGION_CELLSIZE_PARAMETER": res}
    ls = None
    if "risco_erosao" in outputs:
        ls = R.tmp_path("tif")
        params["length_slope"] = ls
    R.run_raw(R.grass("r.watershed"), params)
    out = {"resolucao_m": res, "avisos": notes, "camadas": []}
    prj = QgsProject.instance()

    if "acumulacao" in outputs:
        lyr = QgsRasterLayer(acc, "Acúmulo de água (área drenada)")
        _style_accumulation(lyr, cell_m2)
        prj.addMapLayer(lyr)
        out["camadas"].append(lyr.name())

    if "escoamento" in outputs:
        vpath = R.new_path("linhas_escoamento", "gpkg")
        R.run_raw(R.grass("r.stream.extract"), {"elevation": path, "accumulation": acc, "threshold": thr,
                                                 "stream_vector": vpath, "GRASS_OUTPUT_TYPE_PARAMETER": 2,
                                                 "GRASS_REGION_CELLSIZE_PARAMETER": res})
        v = QgsVectorLayer(vpath, f"Linhas de escoamento (> {stream_area_ha:g} ha)", "ogr")
        from .estilo import _single

        _single(v, stroke="#1f78b4", stroke_width=0.5)
        prj.addMapLayer(v)
        out["camadas"].append(v.name())
        out["linhas_escoamento_km"] = round(sum(f.geometry().length() for f in v.getFeatures()) / 1000, 2)

    if ls:
        vals = sorted(R.read_array(ls))
        p50, p80, p95 = (R.percentile(vals, p) for p in (50, 80, 95))
        cls = R.raster_calc(ls, f"1*({{A}}<={p50}) + 2*(({{A}}>{p50})*({{A}}<={p80})) + "
                                f"3*(({{A}}>{p80})*({{A}}<={p95})) + 4*({{A}}>{p95})", R.new_path("risco_erosao_ls", "tif"))
        lyr = QgsRasterLayer(cls, "Risco de erosão (relativo, fator LS)")
        if not lyr.isValid():
            raise RuntimeError("Falha ao gerar o raster de risco de erosão.")
        _discrete(lyr, [(1, "#1a9641", "Baixo"), (2, "#ffffbf", "Moderado"), (3, "#fdae61", "Alto"),
                        (4, "#d7191c", "Muito alto")])
        prj.addMapLayer(lyr)
        out["camadas"].append(lyr.name())
        n = len(vals)
        out["risco_erosao"] = {
            "metodo": "Fator LS da USLE (comprimento de rampa × declividade), classes por percentil da área: "
                      "é risco RELATIVO dentro da área. Não considera solo, chuva, cobertura nem práticas.",
            "ha_alto_ou_muito_alto": round(sum(1 for v in vals if v > p80) * cell_m2 / 1e4, 2),
            "pct_alto_ou_muito_alto": round(100 * sum(1 for v in vals if v > p80) / n, 1) if n else 0,
        }

    if "bacia" in outputs:
        p0 = _outlet_point(outlet_x, outlet_y, outlet_crs, outlet_layer, src.crs())
        p, acc_cells = _snap_to_flow(acc, p0, float(snap_m))
        basin = R.tmp_path("tif")
        R.run_raw(R.grass("r.water.outlet"), {"input": drain, "coordinates": f"{p.x()},{p.y()} [{src.crs().authid()}]",
                                               "output": basin, "GRASS_REGION_CELLSIZE_PARAMETER": res})
        poly = R.new_path("bacia_contribuicao", "gpkg")
        R.run_raw("gdal:polygonize", {"INPUT": basin, "BAND": 1, "FIELD": "DN", "EIGHT_CONNECTEDNESS": True,
                                      "OUTPUT": poly})
        v = QgsVectorLayer(poly, "Bacia de contribuição", "ogr")
        from .estilo import _single

        _single(v, fill="#6baed6", stroke="#08306b", stroke_width=0.6, opacity=0.35)
        prj.addMapLayer(v)
        area = sum(f.geometry().area() for f in v.getFeatures())
        moved = math.hypot(p.x() - p0.x(), p.y() - p0.y())
        out["camadas"].append(v.name())
        out["bacia"] = {"area_ha": round(area / 1e4, 2), "exutorio": [round(p.x(), 1), round(p.y(), 1)],
                        "ponto_movido_m": round(moved, 1),
                        "observacao": "Ponto encaixado na célula de maior acúmulo dentro do raio." if moved > 0.5 else ""}
    return out
