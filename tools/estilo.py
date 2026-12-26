"""Simbologia e rótulos (2 tools)."""
from qgis import core as qc
from qgis.core import (
    NULL,
    QgsCategorizedSymbolRenderer,
    QgsColorRampShader,
    QgsGraduatedSymbolRenderer,
    QgsPalLayerSettings,
    QgsRasterShader,
    QgsRendererCategory,
    QgsSingleBandPseudoColorRenderer,
    QgsSingleSymbolRenderer,
    QgsStyle,
    QgsSymbol,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayerSimpleLabeling,
)

from .base import LAYER, color, field_index, rlayer, vlayer
from .compat import BAND_STATS_ALL, RAMP_LINEAR, geom_kind
from .registry import tool

_METHODS = {"quantile": "QgsClassificationQuantile", "equal_interval": "QgsClassificationEqualInterval",
            "jenks": "QgsClassificationJenks", "pretty": "QgsClassificationPrettyBreaks"}


def _refresh(lyr):
    lyr.triggerRepaint()
    try:
        from qgis.utils import iface

        iface.layerTreeView().refreshLayerSymbology(lyr.id())
    except Exception:
        pass


def _ramp(name, default):
    style = QgsStyle.defaultStyle()
    ramp = style.colorRamp(name or default)
    if ramp is None:
        raise ValueError(f"Rampa '{name}' não existe. Algumas: {style.colorRampNames()[:30]}")
    return ramp


def _single(lyr, fill="", stroke="", stroke_width=None, size=None, opacity=None):
    sym = QgsSymbol.defaultSymbol(lyr.geometryType())
    sl = sym.symbolLayer(0)
    kind = geom_kind(lyr)
    if kind == "linha":
        if fill or stroke:
            sym.setColor(color(stroke or fill))
        if stroke_width is not None:
            sym.setWidth(float(stroke_width))
    else:
        if fill:
            sym.setColor(color(fill))
        if stroke and hasattr(sl, "setStrokeColor"):
            sl.setStrokeColor(color(stroke))
        if stroke_width is not None and hasattr(sl, "setStrokeWidth"):
            sl.setStrokeWidth(float(stroke_width))
        if size is not None and kind == "ponto":
            sym.setSize(float(size))
    if opacity is not None:
        sym.setOpacity(float(opacity))
    lyr.setRenderer(QgsSingleSymbolRenderer(sym))
    return {"modo": "single"}


def _categorized(lyr, field, ramp_name):
    idx = field_index(lyr, field)
    values = sorted(lyr.uniqueValues(idx), key=lambda v: str(v))
    if len(values) > 60:
        raise ValueError(f"{len(values)} categorias é demais para um mapa legível (máx. 60). Use mode=graduated ou filtre.")
    ramp = _ramp(ramp_name, "Spectral")
    n = len(values)
    cats = []
    for i, v in enumerate(values):
        sym = QgsSymbol.defaultSymbol(lyr.geometryType())
        sym.setColor(ramp.color(i / (n - 1) if n > 1 else 0.0))
        cats.append(QgsRendererCategory(v, sym, "(vazio)" if v is None or v == NULL else str(v)))
    lyr.setRenderer(QgsCategorizedSymbolRenderer(field, cats))
    return {"modo": "categorized", "categorias": n}


def _graduated(lyr, field, classes, method, ramp_name):
    field_index(lyr, field)
    cls = getattr(qc, _METHODS.get(method, ""), None)
    if cls is None:
        raise ValueError(f"method inválido. Use: {list(_METHODS)}")
    ramp = _ramp(ramp_name, "Reds")
    renderer = QgsGraduatedSymbolRenderer(field, [])
    renderer.setSourceSymbol(QgsSymbol.defaultSymbol(lyr.geometryType()))
    renderer.setSourceColorRamp(ramp.clone())
    renderer.setClassificationMethod(cls())
    renderer.updateClasses(lyr, int(classes))
    renderer.updateColorRamp(ramp.clone())
    lyr.setRenderer(renderer)
    return {"modo": "graduated", "classes": [r.label() for r in renderer.ranges()]}


def _raster_ramp(lyr, ramp_name, band=1, steps=7, invert=False):
    prov = lyr.dataProvider()
    stats = prov.bandStatistics(int(band), BAND_STATS_ALL, lyr.extent(), 0)
    mn, mx = stats.minimumValue, stats.maximumValue
    ramp = _ramp(ramp_name, "Viridis")
    if invert:
        ramp.invert()
    items = []
    for i in range(steps):
        t = i / (steps - 1)
        v = mn + (mx - mn) * t
        items.append(QgsColorRampShader.ColorRampItem(v, ramp.color(t), f"{v:.2f}"))
    fcn = QgsColorRampShader()
    fcn.setColorRampType(RAMP_LINEAR)
    fcn.setColorRampItemList(items)
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(fcn)
    renderer = QgsSingleBandPseudoColorRenderer(prov, int(band), shader)
    renderer.setClassificationMin(mn)
    renderer.setClassificationMax(mx)
    lyr.setRenderer(renderer)
    return {"modo": "raster_ramp", "min": mn, "max": mx}


def _raster_adjust(lyr, brightness=None, contrast=None, gamma=None, saturation=None, stretch=False):
    from .compat import enum

    done = {}
    if stretch:
        alg = enum("QgsContrastEnhancement.ContrastEnhancementAlgorithm.StretchToMinimumMaximum",
                   "QgsContrastEnhancement.StretchToMinimumMaximum")
        cut = enum("Qgis.RasterRangeLimit.CumulativeCut", "QgsRasterMinMaxOrigin.CumulativeCut")
        lyr.setContrastEnhancement(alg, cut)
        done["realce"] = "esticado 2–98% (corte cumulativo)"
    bf = lyr.brightnessFilter()
    if brightness is not None:
        bf.setBrightness(int(max(-255, min(255, brightness))))
        done["brilho"] = bf.brightness()
    if contrast is not None:
        bf.setContrast(int(max(-100, min(100, contrast))))
        done["contraste"] = bf.contrast()
    if gamma is not None and hasattr(bf, "setGamma"):
        bf.setGamma(float(max(0.1, min(10, gamma))))
        done["gamma"] = bf.gamma()
    if saturation is not None:
        lyr.hueSaturationFilter().setSaturation(int(max(-100, min(100, saturation))))
        done["saturacao"] = int(saturation)
    if not done:
        raise ValueError("raster_adjust: passe brightness, contrast, gamma, saturation ou stretch=true.")
    return {"modo": "raster_adjust", **done}


@tool(
    "set_style",
    "Define a simbologia de uma camada. mode: 'single' (uma cor só), 'categorized' (uma cor por valor de um campo de "
    "texto/código), 'graduated' (classes por campo numérico, mapa coroplético), 'raster_ramp' (rampa de cor em raster/MDE). "
    "Cores: #RRGGBB ou nome (vermelho, blue...). Rampas: Spectral, Reds, Blues, Greens, Viridis, RdYlGn, YlOrRd...",
    {
        "layer": LAYER,
        "mode": {"type": "string", "enum": ["single", "categorized", "graduated", "raster_ramp", "raster_adjust"]},
        "field": {"type": "string", "description": "categorized/graduated: campo usado"},
        "fill_color": {"type": "string", "description": "single: cor de preenchimento (ou da linha)"},
        "stroke_color": {"type": "string", "description": "single: cor do contorno"},
        "stroke_width": {"type": "number", "description": "single: espessura do contorno/linha em mm"},
        "size": {"type": "number", "description": "single: tamanho do ponto em mm"},
        "opacity": {"type": "number", "description": "single: 0 a 1"},
        "classes": {"type": "integer", "description": "graduated: nº de classes (padrão 5)"},
        "method": {"type": "string", "enum": list(_METHODS), "description": "graduated: padrão quantile"},
        "color_ramp": {"type": "string", "description": "categorized/graduated/raster_ramp"},
        "brightness": {"type": "number", "description": "raster_adjust: -255 a 255 (imagem escura: +30 a +60)"},
        "contrast": {"type": "number", "description": "raster_adjust: -100 a 100"},
        "gamma": {"type": "number", "description": "raster_adjust: 0.1 a 10 (>1 clareia sombras)"},
        "saturation": {"type": "number", "description": "raster_adjust: -100 a 100"},
        "stretch": {"type": "boolean", "description": "raster_adjust: realce automático 2–98%"},
    },
    ["layer", "mode"],
)
def set_style(layer, mode, field="", fill_color="", stroke_color="", stroke_width=None, size=None, opacity=None,
              classes=5, method="quantile", color_ramp="", brightness=None, contrast=None, gamma=None,
              saturation=None, stretch=False):
    if mode in ("raster_ramp", "raster_adjust"):
        lyr = rlayer(layer)
        out = (_raster_ramp(lyr, color_ramp) if mode == "raster_ramp"
               else _raster_adjust(lyr, brightness, contrast, gamma, saturation, stretch))
    else:
        lyr = vlayer(layer)
        if mode == "single":
            out = _single(lyr, fill_color, stroke_color, stroke_width, size, opacity)
        elif mode in ("categorized", "graduated"):
            if not field:
                raise ValueError(f"mode={mode} precisa de 'field'.")
            out = (_categorized(lyr, field, color_ramp) if mode == "categorized"
                   else _graduated(lyr, field, classes, method, color_ramp))
        else:
            raise ValueError("mode inválido. Use single, categorized, graduated ou raster_ramp.")
    _refresh(lyr)
    return {"camada": lyr.name(), **out}


@tool(
    "set_label",
    "Liga rótulos numa camada a partir de um campo ou expressão. field vazio DESLIGA os rótulos.",
    {
        "layer": LAYER,
        "field": {"type": "string", "description": "Campo, ou expressão se is_expression=true. Vazio desliga"},
        "is_expression": {"type": "boolean", "description": "Ex.: \"nome\" || ' - ' || \"area\""},
        "size": {"type": "number", "description": "Tamanho em pontos (padrão 10)"},
        "text_color": {"type": "string", "description": "Padrão preto"},
        "halo": {"type": "boolean", "description": "Contorno branco no texto para legibilidade (padrão true)"},
    },
    ["layer"],
)
def set_label(layer, field="", is_expression=False, size=10, text_color="black", halo=True):
    lyr = vlayer(layer)
    if not field:
        lyr.setLabelsEnabled(False)
        lyr.triggerRepaint()
        return {"camada": lyr.name(), "rotulos": False}
    if not is_expression:
        field_index(lyr, field)
    settings = QgsPalLayerSettings()
    settings.fieldName = field
    settings.isExpression = bool(is_expression)
    fmt = QgsTextFormat()
    fmt.setSize(float(size))
    fmt.setColor(color(text_color))
    buf = QgsTextBufferSettings()
    buf.setEnabled(bool(halo))
    buf.setSize(1.0)
    buf.setColor(color("white"))
    fmt.setBuffer(buf)
    settings.setFormat(fmt)
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    lyr.setLabelsEnabled(True)
    lyr.triggerRepaint()
    return {"camada": lyr.name(), "rotulos": field}
