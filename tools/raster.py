"""Helpers de raster e terreno (sem tools aqui).

Princípios:
- Saídas de terreno vão para uma pasta PERMANENTE (ao lado do projeto, em agente_saidas/), não para a
  pasta temporária do Processing, que o QGIS apaga ao fechar.
- MDE de drone (5-10 cm) é reamostrado para 1 m antes de declividade, curvas e hidrologia:
  em 10 cm o resultado fica ruidoso e a hidrologia não roda em tempo razoável.
"""
import math
import os
import re
import tempfile
from datetime import datetime

from qgis.core import (
    QgsApplication,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsProcessingException,
    QgsProcessingFeatureSourceDefinition,
    QgsProcessingFeedback,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
)

from .base import rlayer, vlayer

AUTO_MIN_RES = 1.0  # m


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.errors = []

    def reportError(self, error, fatalError=False):  # noqa: N802
        self.errors.append(error)


def run_raw(alg_id, params):
    """processing.run sem carregar nada no projeto. Erro vira mensagem legível."""
    import processing

    fb = Feedback()
    try:
        return processing.run(alg_id, params, feedback=fb)
    except QgsProcessingException as e:
        detail = "; ".join(fb.errors[-3:])
        raise RuntimeError(f"{alg_id} falhou: {e}" + (f" | {detail}" if detail else ""))


def grass(name):
    """Id do algoritmo GRASS nesta versão ('grass:' no QGIS 3.36+, 'grass7:' antes)."""
    reg = QgsApplication.processingRegistry()
    for prefix in ("grass", "grass7"):
        if reg.algorithmById(f"{prefix}:{name}") is not None:
            return f"{prefix}:{name}"
    raise RuntimeError(
        "O GRASS não está disponível neste QGIS (necessário para hidrologia). No Windows, instale o QGIS pelo "
        "instalador oficial ou OSGeo4W (já vem com GRASS) e ative o provedor em Processamento > Opções."
    )


def out_dir():
    """Pasta permanente de saídas: <pasta do projeto>/agente_saidas, ou Documentos/QGIS Agent."""
    from .. import config

    folder = config.get_setting("output_folder") or ""
    if not folder:
        prj = QgsProject.instance().fileName()
        folder = os.path.join(os.path.dirname(prj), "agente_saidas") if prj else os.path.join(
            os.path.expanduser("~"), "Documents", "QGIS Agent")
    os.makedirs(folder, exist_ok=True)
    return folder


def new_path(stem, ext):
    safe = re.sub(r"[^\w\-]+", "_", stem, flags=re.UNICODE).strip("_")[:60] or "saida"
    return os.path.join(out_dir(), f"{safe}_{datetime.now():%Y%m%d_%H%M%S}.{ext}")


def tmp_path(ext):
    fd, path = tempfile.mkstemp(suffix=f".{ext}", prefix="qgis_agent_")
    os.close(fd)
    os.remove(path)
    return path


def dem(ref, allow_geographic=False):
    lyr = rlayer(ref)
    if lyr.crs().isGeographic() and not allow_geographic:
        raise ValueError(
            f"'{lyr.name()}' está em graus ({lyr.crs().authid()}). Reprojete para UTM antes "
            "(suggest_utm_crs + reproject_layer): declividade e distâncias precisam de metros."
        )
    return lyr


def pixel_size(lyr):
    return abs(lyr.rasterUnitsPerPixelX()), abs(lyr.rasterUnitsPerPixelY())


def add_raster(path, name):
    lyr = QgsRasterLayer(path, name)
    if not lyr.isValid():
        raise RuntimeError(f"Não consegui abrir o raster gerado: {path}")
    QgsProject.instance().addMapLayer(lyr)
    return lyr


def mask_source(mask_layer, only_selected):
    lyr = vlayer(mask_layer)
    if only_selected:
        if not lyr.selectedFeatureCount():
            raise ValueError(f"Nenhuma feição selecionada em '{lyr.name()}'. Selecione o talhão/área primeiro.")
        return QgsProcessingFeatureSourceDefinition(lyr.id(), True)
    return lyr.id()


def mask_geometry(mask_layer, only_selected, target_crs):
    lyr = vlayer(mask_layer)
    feats = lyr.getSelectedFeatures() if only_selected else lyr.getFeatures()
    geom = QgsGeometry.unaryUnion([f.geometry() for f in feats if f.hasGeometry()])
    if geom.isNull() or geom.isEmpty():
        raise ValueError(f"'{lyr.name()}' não tem geometria {'selecionada' if only_selected else ''}.")
    if lyr.crs() != target_crs:
        geom.transform(QgsCoordinateTransform(lyr.crs(), target_crs, QgsProject.instance()))
    return geom


def prepare_dem(dem_ref, mask_layer="", only_selected=False, resolution_m=None):
    """Recorta pela máscara e reamostra. Retorna (caminho, resolução usada, avisos)."""
    lyr = dem(dem_ref)
    px = max(pixel_size(lyr))
    notes = []
    target = resolution_m if resolution_m else (AUTO_MIN_RES if px < AUTO_MIN_RES else None)
    path = lyr.source()
    if mask_layer:
        out = tmp_path("tif")
        params = {"INPUT": path, "MASK": mask_source(mask_layer, only_selected), "CROP_TO_CUTLINE": True,
                  "KEEP_RESOLUTION": target is None, "NODATA": -9999, "DATA_TYPE": 6, "OUTPUT": out}
        if target:
            params.update({"SET_RESOLUTION": True, "X_RESOLUTION": target, "Y_RESOLUTION": target})
        run_raw("gdal:cliprasterbymasklayer", params)
        path = out
    elif target:
        out = tmp_path("tif")
        run_raw("gdal:warpreproject", {"INPUT": path, "TARGET_RESOLUTION": target, "RESAMPLING": 1,
                                       "NODATA": -9999, "DATA_TYPE": 6, "OUTPUT": out})
        path = out
    used = target or px
    if target and target > px:
        notes.append(f"MDE de {px:.2f} m processado em {target:g} m (menos ruído e mais rápido).")
    return path, used, notes


def read_array(path):
    """Lê a banda 1 como lista/array de floats válidos (ignora nodata). Usa numpy se houver."""
    lyr = QgsRasterLayer(path, "tmp")
    prov = lyr.dataProvider()
    block = prov.block(1, lyr.extent(), lyr.width(), lyr.height())
    nodata = prov.sourceNoDataValue(1) if prov.sourceHasNoDataValue(1) else None
    raw = bytes(block.data())
    typecode = {6: "f", 7: "d"}.get(int(getattr(block.dataType(), "value", block.dataType())))
    try:
        import numpy as np

        if typecode is None:
            vals = np.array([block.value(r, c) for r in range(block.height()) for c in range(block.width())], dtype=float)
        else:
            vals = np.frombuffer(raw, dtype="float32" if typecode == "f" else "float64").astype(float)
        mask = np.isfinite(vals)
        if nodata is not None:
            mask &= vals != nodata
        return vals[mask]
    except ImportError:
        from array import array

        arr = array(typecode or "f")
        arr.frombytes(raw)
        return [v for v in arr if math.isfinite(v) and (nodata is None or v != nodata)]


def percentile(sorted_vals, p):
    if len(sorted_vals) == 0:
        return float("nan")
    k = (len(sorted_vals) - 1) * p / 100
    f, c = math.floor(k), math.ceil(k)
    return float(sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f))


class Sampler:
    """Amostra o MDE com interpolação bilinear (lê o raster inteiro uma vez)."""

    def __init__(self, path):
        lyr = QgsRasterLayer(path, "s")
        self.ext = lyr.extent()
        self.w, self.h = lyr.width(), lyr.height()
        self.px = self.ext.width() / self.w
        self.py = self.ext.height() / self.h
        prov = lyr.dataProvider()
        self.block = prov.block(1, self.ext, self.w, self.h)
        self.nodata = prov.sourceNoDataValue(1) if prov.sourceHasNoDataValue(1) else None
        self.crs = lyr.crs()

    def _cell(self, r, c):
        if r < 0 or c < 0 or r >= self.h or c >= self.w:
            return None
        v = self.block.value(r, c)
        if v is None or (self.nodata is not None and v == self.nodata) or not math.isfinite(v):
            return None
        return v

    def z(self, x, y):
        fc = (x - self.ext.xMinimum()) / self.px - 0.5
        fr = (self.ext.yMaximum() - y) / self.py - 0.5
        c0, r0 = math.floor(fc), math.floor(fr)
        dc, dr = fc - c0, fr - r0
        vals = [self._cell(r0, c0), self._cell(r0, c0 + 1), self._cell(r0 + 1, c0), self._cell(r0 + 1, c0 + 1)]
        if any(v is None for v in vals):
            return self._cell(round(fr), round(fc))
        top = vals[0] * (1 - dc) + vals[1] * dc
        bot = vals[2] * (1 - dc) + vals[3] * dc
        return top * (1 - dr) + bot * dr

    def gradient(self, x, y, step=None):
        """Vetor (dz/dx, dz/dy). Aponta morro ACIMA."""
        s = step or 2 * max(self.px, self.py)
        zx1, zx0 = self.z(x + s, y), self.z(x - s, y)
        zy1, zy0 = self.z(x, y + s), self.z(x, y - s)
        if None in (zx1, zx0, zy1, zy0):
            return None
        return (zx1 - zx0) / (2 * s), (zy1 - zy0) / (2 * s)


def extent_in(lyr_or_rect, crs_from, crs_to):
    rect = lyr_or_rect if isinstance(lyr_or_rect, QgsRectangle) else lyr_or_rect.extent()
    return QgsCoordinateTransform(crs_from, crs_to, QgsProject.instance()).transformBoundingBox(rect)


def to_point(x, y):
    return QgsPointXY(float(x), float(y))


def raster_calc(path, expression, out=None):
    """Calculadora raster do QGIS (não depende de numpy/gdal_calc). Use {A} para a banda 1 do raster.
    Ex.: raster_calc(declividade, "({A} > 12) * 1")."""
    lyr = QgsRasterLayer(path, "A")
    if not lyr.isValid():
        raise RuntimeError(f"Raster inválido: {path}")
    out = out or tmp_path("tif")
    run_raw("native:rastercalc", {"LAYERS": [lyr], "EXPRESSION": expression.format(A='"A@1"'),
                                  "EXTENT": lyr.extent(), "CELL_SIZE": abs(lyr.rasterUnitsPerPixelX()),
                                  "CRS": lyr.crs(), "OUTPUT": out})
    return out
