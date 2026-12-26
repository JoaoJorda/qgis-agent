"""Terreno (6 tools): baixar MDE, curvas de nível, relevo sombreado, declividade, estatísticas, perfil."""
import csv
import math
import os

from qgis.core import (
    QgsColorRampShader,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsLineSymbol,
    QgsPalLayerSettings,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsRuleBasedRenderer,
    QgsSingleBandPseudoColorRenderer,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtGui import QColor, QPainter

from . import raster as R
from .base import LAYER, find_layer, rlayer, vlayer
from .compat import enum
from .registry import tool

DEM = {"type": "string", "description": "Camada raster do MDE (modelo de elevação)"}
MASK = {
    "mask_layer": {"type": "string", "description": "Polígono que limita a análise (talhão, propriedade). Opcional"},
    "only_selected": {"type": "boolean", "description": "Usar só as feições selecionadas da máscara (ex.: o talhão selecionado)"},
    "resolution_m": {"type": "number", "description": "Resolução de processamento em m (padrão: 1 m se o MDE for mais fino)"},
}
EMBRAPA = [(0, 3, "Plano", "#1a9641"), (3, 8, "Suave ondulado", "#a6d96a"), (8, 20, "Ondulado", "#ffffbf"),
           (20, 45, "Forte ondulado", "#fdae61"), (45, 75, "Montanhoso", "#d7191c"), (75, 1e9, "Escarpado", "#7b0000")]
DISCRETE = enum("Qgis.ShaderInterpolationMethod.Discrete", "QgsColorRampShader.Discrete")
MULTIPLY = getattr(getattr(QPainter, "CompositionMode", QPainter), "CompositionMode_Multiply", None) \
    or QPainter.CompositionMode_Multiply
COP_URL = "https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif"


# ------------------------------------------------------------------ baixar MDE
def _tile_name(lat, lon):
    ns = f"{'N' if lat >= 0 else 'S'}{abs(lat):02d}"
    ew = f"{'E' if lon >= 0 else 'W'}{abs(lon):03d}"
    return f"Copernicus_DSM_COG_10_{ns}_00_{ew}_00_DEM"


@tool(
    "download_dem",
    "Baixa o MDE gratuito Copernicus GLO-30 (30 m, cobre o Brasil todo) para a área de uma camada ou da vista atual, "
    "já recortado e em UTM SIRGAS 2000. Bom para escala de fazenda/região; para projeto de terraço prefira MDE de drone.",
    {"area_layer": {"type": "string", "description": "Camada que define a área (opcional; padrão = vista do mapa)"},
     "margin_m": {"type": "number", "description": "Margem em volta da área (padrão 300 m)"},
     "name": {"type": "string"}},
)
def download_dem(area_layer="", margin_m=300, name=""):
    from osgeo import gdal

    from .. import config
    from .mapa import utm_codes

    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    if area_layer:
        src = find_layer(area_layer)
        rect = R.extent_in(src, src.crs(), wgs)
    else:
        from qgis.utils import iface

        if iface is None:
            raise ValueError("Informe area_layer.")
        canvas = iface.mapCanvas()
        rect = R.extent_in(canvas.extent(), canvas.mapSettings().destinationCrs(), wgs)
    pad = float(margin_m) / 111000
    rect.grow(pad)
    if rect.width() * rect.height() > 4:
        raise ValueError("Área grande demais (> ~4 graus²). Diminua a área ou dê zoom.")

    template = config.get_setting("dem_url_template") or COP_URL
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    tiles, missing = [], []
    for lat in range(math.floor(rect.yMinimum()), math.floor(rect.yMaximum()) + 1):
        for lon in range(math.floor(rect.xMinimum()), math.floor(rect.xMaximum()) + 1):
            tname = _tile_name(lat, lon)
            url = template.format(name=tname)
            path = url if os.path.exists(url) else "/vsicurl/" + url
            (tiles if gdal.Open(path) is not None else missing).append(path if gdal.Open(path) else tname)
    if not tiles:
        raise RuntimeError(f"Nenhum tile encontrado ({missing}). Sem internet, ou área sobre o mar.")

    c = rect.center()
    zone, wgs_utm, sirgas = utm_codes(c.x(), c.y())
    target = f"EPSG:{sirgas or wgs_utm}"
    vrt = R.tmp_path("vrt")
    gdal.BuildVRT(vrt, tiles)
    out = R.new_path(name or "mde_copernicus", "tif")
    ds = gdal.Warp(out, vrt, dstSRS=target, outputBounds=(rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()),
                   outputBoundsSRS="EPSG:4326", xRes=30, yRes=30, resampleAlg="bilinear",
                   creationOptions=["COMPRESS=DEFLATE", "TILED=YES"])
    if ds is None:
        raise RuntimeError("Falha ao recortar/reprojetar o MDE.")
    ds = None
    lyr = R.add_raster(out, name or "MDE Copernicus 30 m")
    return {"camada": lyr.name(), "arquivo": out, "crs": target, "resolucao_m": 30, "tiles": len(tiles),
            "observacao": "Copernicus é modelo de SUPERFÍCIE (inclui mata e construções). Bom para visão geral; "
                          "não substitui levantamento de campo/drone para projeto."}


# ------------------------------------------------------------------ curvas de nível
def _contour_style(lyr, interval):
    root = QgsRuleBasedRenderer.Rule(None)
    master = QgsLineSymbol.createSimple({"color": "#6b3d1f", "width": "0.45"})
    normal = QgsLineSymbol.createSimple({"color": "#a0704a", "width": "0.18"})
    expr = f'round("ELEV" / {interval}) % 5 = 0'
    root.appendChild(QgsRuleBasedRenderer.Rule(master, 0, 0, expr, "Mestra (a cada 5)"))
    root.appendChild(QgsRuleBasedRenderer.Rule(normal, 0, 0, f"NOT ({expr})", f"Intermediária ({interval:g} m)"))
    lyr.setRenderer(QgsRuleBasedRenderer(root))
    pal = QgsPalLayerSettings()
    pal.fieldName = f'CASE WHEN {expr} THEN format_number("ELEV", 1) END'
    pal.isExpression = True
    pal.placement = enum("Qgis.LabelPlacement.Line", "QgsPalLayerSettings.Line")
    fmt = QgsTextFormat()
    fmt.setSize(7)
    fmt.setColor(QColor("#6b3d1f"))
    pal.setFormat(fmt)
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
    lyr.setLabelsEnabled(True)


@tool(
    "contours",
    "Gera curvas de nível do MDE com o intervalo pedido (ex.: 1 m), opcionalmente só dentro de um talhão. "
    "As curvas saem em 3D (Z = cota) e com campo ELEV: prontas para DXF/Civil 3D. Mestras a cada 5 curvas.",
    {"dem": DEM, "interval": {"type": "number", "description": "Equidistância em metros"}, **MASK,
     "smooth": {"type": "boolean", "description": "Suavizar as linhas (padrão true)"},
     "name": {"type": "string"}},
    ["dem", "interval"],
)
def contours(dem, interval, mask_layer="", only_selected=False, resolution_m=None, smooth=True, name=""):
    interval = float(interval)
    if interval <= 0:
        raise ValueError("interval precisa ser > 0.")
    src = rlayer(dem)
    path, res, notes = R.prepare_dem(dem, mask_layer, only_selected, resolution_m)
    raw = R.tmp_path("gpkg")
    R.run_raw("gdal:contour", {"INPUT": path, "BAND": 1, "INTERVAL": interval, "FIELD_NAME": "ELEV",
                               "CREATE_3D": True, "IGNORE_NODATA": False, "OUTPUT": raw})
    final = R.new_path(name or f"curvas_{interval:g}m", "gpkg")
    if smooth:
        R.run_raw("native:smoothgeometry", {"INPUT": raw, "ITERATIONS": 2, "OFFSET": 0.25, "MAX_ANGLE": 180,
                                            "OUTPUT": final})
    else:
        final = raw
    lyr = QgsVectorLayer(final, name or f"Curvas de nível {interval:g} m", "ogr")
    _contour_style(lyr, interval)
    QgsProject.instance().addMapLayer(lyr)
    elevs = [f["ELEV"] for f in lyr.getFeatures()]
    return {"camada": lyr.name(), "arquivo": final, "curvas": len(elevs),
            "cota_min": min(elevs) if elevs else None, "cota_max": max(elevs) if elevs else None,
            "crs": src.crs().authid(), "avisos": notes}


# ------------------------------------------------------------------ relevo sombreado
@tool(
    "hillshade",
    "Relevo sombreado para ENXERGAR o terreno (baixadas, grotas, divisores). z_factor exagera o relevo "
    "(3 a 5 em área plana). Fica por cima do MDE colorido, em modo multiplicar.",
    {"dem": DEM, "z_factor": {"type": "number", "description": "Exagero vertical (padrão 3)"},
     "multidirectional": {"type": "boolean", "description": "Iluminação de várias direções (padrão true)"}},
    ["dem"],
)
def hillshade(dem, z_factor=3, multidirectional=True):
    src = R.dem(dem)
    out = R.new_path(f"relevo_{src.name()}", "tif")
    R.run_raw("gdal:hillshade", {"INPUT": src.source(), "BAND": 1, "Z_FACTOR": float(z_factor), "AZIMUTH": 315,
                                 "ALTITUDE": 45, "MULTIDIRECTIONAL": bool(multidirectional), "COMPUTE_EDGES": True,
                                 "OUTPUT": out})
    lyr = QgsRasterLayer(out, f"Relevo sombreado (z×{z_factor:g})")
    lyr.setOpacity(0.55)
    lyr.setBlendMode(MULTIPLY)
    QgsProject.instance().addMapLayer(lyr)
    from .estilo import _raster_ramp

    _raster_ramp(src, "RdYlGn", invert=True)  # MDE colorido: baixadas verdes, topos vermelhos
    src.triggerRepaint()
    return {"camada": lyr.name(), "arquivo": out, "mde_colorido": src.name(),
            "dica": "Baixadas aparecem verdes; com o sombreado, grotas e linhas d'água ficam visíveis."}


# ------------------------------------------------------------------ declividade
def _style_slope(lyr, classes):
    items = [QgsColorRampShader.ColorRampItem(hi if hi < 1e8 else float("inf"), QColor(col), f"{lab} ({lo:g}–{hi:g}%)"
                                              if hi < 1e8 else f"{lab} (> {lo:g}%)") for lo, hi, lab, col in classes]
    fcn = QgsColorRampShader()
    fcn.setColorRampType(DISCRETE)
    fcn.setColorRampItemList(items)
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(fcn)
    lyr.setRenderer(QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, shader))


def _areas_by_class(values, classes, cell_m2):
    total = len(values) * cell_m2
    out = []
    for lo, hi, lab, _ in classes:
        try:
            n = int(((values >= lo) & (values < hi)).sum())
        except TypeError:
            n = sum(1 for v in values if lo <= v < hi)
        out.append({"classe": lab, "faixa": f"{lo:g}–{hi:g}%" if hi < 1e8 else f"> {lo:g}%",
                    "ha": round(n * cell_m2 / 1e4, 2), "pct": round(100 * n * cell_m2 / total, 1) if total else 0})
    return out, total


@tool(
    "slope_analysis",
    "Declividade em %, pintada por classe (padrão EMBRAPA: plano, suave ondulado, ondulado, forte ondulado, montanhoso, "
    "escarpado) com a área em ha de cada classe. Com threshold_pct (ex.: 12) também calcula quantos ha passam do limite "
    "e cria polígonos dessas áreas.",
    {"dem": DEM, **MASK,
     "threshold_pct": {"type": "number", "description": "Limite de declividade em % para destacar (opcional)"},
     "class_breaks": {"type": "array", "items": {"type": "number"},
                      "description": "Limites próprios em %, ex.: [3, 8, 12, 20] (opcional; padrão EMBRAPA)"},
     "name": {"type": "string"}},
    ["dem"],
)
def slope_analysis(dem, mask_layer="", only_selected=False, resolution_m=None, threshold_pct=None, class_breaks=None,
                   name=""):
    src = rlayer(dem)
    path, res, notes = R.prepare_dem(dem, mask_layer, only_selected, resolution_m)
    out = R.new_path(name or f"declividade_{src.name()}", "tif")
    R.run_raw("gdal:slope", {"INPUT": path, "BAND": 1, "AS_PERCENT": True, "SCALE": 1, "COMPUTE_EDGES": True,
                             "OUTPUT": out})
    classes = EMBRAPA
    if class_breaks:
        b = sorted(float(x) for x in class_breaks)
        edges = [0] + b + [1e9]
        ramp = ["#1a9641", "#a6d96a", "#ffffbf", "#fdae61", "#d7191c", "#7b0000", "#3d0000"]
        classes = [(edges[i], edges[i + 1], f"Classe {i + 1}", ramp[min(i, len(ramp) - 1)]) for i in range(len(edges) - 1)]
    lyr = QgsRasterLayer(out, name or "Declividade (%)")
    _style_slope(lyr, classes)
    QgsProject.instance().addMapLayer(lyr)

    vals = R.read_array(out)
    cell = abs(lyr.rasterUnitsPerPixelX() * lyr.rasterUnitsPerPixelY())
    table, total = _areas_by_class(vals, classes, cell)
    result = {"camada": lyr.name(), "arquivo": out, "area_total_ha": round(total / 1e4, 2), "classes": table,
              "declividade_media_pct": round(float(sum(vals) / len(vals)), 1) if len(vals) else None, "avisos": notes}

    if threshold_pct is not None:
        thr = float(threshold_pct)
        try:
            above = int((vals > thr).sum())
        except TypeError:
            above = sum(1 for v in vals if v > thr)
        result["acima_do_limite"] = {"limite_pct": thr, "ha": round(above * cell / 1e4, 2),
                                     "pct_da_area": round(100 * above * cell / total, 1) if total else 0}
        mask_r = R.raster_calc(out, f"({{A}} > {thr}) * 1")
        poly = R.tmp_path("gpkg")
        R.run_raw("gdal:polygonize", {"INPUT": mask_r, "BAND": 1, "FIELD": "DN", "EIGHT_CONNECTEDNESS": True,
                                      "OUTPUT": poly})
        vpath = R.new_path(f"declividade_acima_{thr:g}", "gpkg")
        R.run_raw("native:extractbyexpression", {"INPUT": poly, "EXPRESSION": f'"DN" = 1 AND $area >= {max(25, 4 * cell)}',
                                                  "OUTPUT": vpath})
        v = QgsVectorLayer(vpath, f"Declividade > {thr:g}%", "ogr")
        from .estilo import _single

        _single(v, fill="#d7191c", stroke="#7b0000", stroke_width=0.2, opacity=0.45)
        QgsProject.instance().addMapLayer(v)
        result["acima_do_limite"]["camada_poligonos"] = v.name()
    return result


# ------------------------------------------------------------------ estatísticas
@tool(
    "raster_statistics",
    "Estatísticas de um raster (cota mínima, máxima, média, amplitude), opcionalmente dentro de um polígono/talhão.",
    {"layer": LAYER, "mask_layer": MASK["mask_layer"], "only_selected": MASK["only_selected"]},
    ["layer"],
)
def raster_statistics(layer, mask_layer="", only_selected=False):
    lyr = rlayer(layer)
    path = lyr.source()
    if mask_layer:
        path = R.tmp_path("tif")
        R.run_raw("gdal:cliprasterbymasklayer", {"INPUT": lyr.source(), "MASK": R.mask_source(mask_layer, only_selected),
                                                 "CROP_TO_CUTLINE": True, "KEEP_RESOLUTION": True, "NODATA": -9999,
                                                 "DATA_TYPE": 6, "OUTPUT": path})
    s = R.run_raw("native:rasterlayerstatistics", {"INPUT": path, "BAND": 1})
    return {"camada": lyr.name(), "min": round(s["MIN"], 2), "max": round(s["MAX"], 2), "media": round(s["MEAN"], 2),
            "amplitude": round(s["MAX"] - s["MIN"], 2), "desvio_padrao": round(s["STD_DEV"], 2)}


# ------------------------------------------------------------------ perfil
def pick_line(line_layer, feature_id=None):
    lyr = vlayer(line_layer)
    if feature_id is not None:
        f = lyr.getFeature(int(feature_id))
    elif lyr.selectedFeatureCount():
        f = next(lyr.getSelectedFeatures())
    else:
        feats = list(lyr.getFeatures())
        if not feats:
            raise ValueError(f"'{lyr.name()}' está vazia.")
        f = feats[-1]  # a última desenhada
    if not f.isValid() or not f.hasGeometry():
        raise ValueError("Feição inválida ou sem geometria.")
    return lyr, f


@tool(
    "terrain_profile",
    "Perfil do terreno ao longo de uma linha (a selecionada, a indicada por feature_id ou a última desenhada). "
    "Mostra o gráfico no chat e devolve cota mín/máx, desnível e declividade média/máxima. Salva CSV e PNG.",
    {"dem": DEM, "line_layer": {"type": "string", "description": "Camada de linhas (ex.: 'Agente - linhas')"},
     "feature_id": {"type": "integer", "description": "Opcional"},
     "step_m": {"type": "number", "description": "Distância entre amostras (padrão = pixel do MDE, mín. 1 m)"}},
    ["dem", "line_layer"],
)
def terrain_profile(dem, line_layer, feature_id=None, step_m=None):
    src = R.dem(dem)
    lyr, feat = pick_line(line_layer, feature_id)
    geom = QgsGeometry(feat.geometry())
    if lyr.crs() != src.crs():
        geom.transform(QgsCoordinateTransform(lyr.crs(), src.crs(), QgsProject.instance()))
    sampler = R.Sampler(src.source())
    step = float(step_m or max(1.0, max(R.pixel_size(src))))
    length = geom.length()
    if length <= 0:
        raise ValueError("Linha sem comprimento.")
    rows, d = [], 0.0
    while d <= length + 1e-9:
        p = geom.interpolate(d).asPoint()
        z = sampler.z(p.x(), p.y())
        if z is not None:
            rows.append((round(d, 2), round(z, 3), p.x(), p.y()))
        d += step
    if len(rows) < 2:
        raise ValueError("A linha está fora do MDE.")
    zs = [r[1] for r in rows]
    win = max(1, int(round(10 / step)))  # declividade em janelas de ~10 m (menos ruído)
    slopes = [abs(rows[i + win][1] - rows[i][1]) / (rows[i + win][0] - rows[i][0]) * 100
              for i in range(0, len(rows) - win) if rows[i + win][0] > rows[i][0]]
    csv_path = R.new_path("perfil", "csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["distancia_m", "cota_m", "x", "y"])
        w.writerows(rows)
    png = None
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        fig = Figure(figsize=(7, 2.6), dpi=110)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        ax.fill_between([r[0] for r in rows], zs, min(zs) - 0.5, color="#c8a882", alpha=0.6)
        ax.plot([r[0] for r in rows], zs, color="#6b3d1f", lw=1.3)
        ax.set_xlabel("Distância (m)")
        ax.set_ylabel("Cota (m)")
        ax.grid(alpha=0.3)
        fig.tight_layout()
        png = csv_path[:-4] + ".png"
        fig.savefig(png)
    except Exception:
        png = None
    return {"comprimento_m": round(length, 1), "cota_inicio": zs[0], "cota_fim": zs[-1], "cota_min": min(zs),
            "cota_max": max(zs), "desnivel_m": round(max(zs) - min(zs), 2),
            "declividade_media_pct": round(abs(zs[-1] - zs[0]) / length * 100, 2),
            "declividade_max_pct_10m": round(max(slopes), 1) if slopes else None,
            "csv": csv_path, "imagem": png}
