"""Interação (2 tools): pedir ao usuário que clique/desenhe no mapa, e achar arquivos de dados.

"esse ponto aqui", "essa linha", "essa área": o agente usa a feição SELECIONADA ou pede para o usuário
desenhar com capture_on_map. O desenho fica nas camadas 'Agente - pontos/linhas/áreas' e fica selecionado.
"""
import os
import time
import unicodedata

from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer

from .base import qtype
from .compat import enum
from .registry import tool

_LAYERS = {"point": ("Point", "Agente - pontos"), "line": ("LineString", "Agente - linhas"),
           "polygon": ("Polygon", "Agente - áreas")}
GEO_EXT = {".tif", ".tiff", ".gpkg", ".shp", ".kml", ".kmz", ".geojson", ".json", ".dxf", ".csv", ".las", ".laz",
           ".ecw", ".jp2", ".vrt", ".img", ".asc", ".qgz", ".qgs", ".gdb", ".xlsx"}


def store_geometry(kind, geom, crs, label=""):
    """Grava a geometria na camada de rascunho do agente e deixa só ela selecionada."""
    gtype, lname = _LAYERS[kind]
    prj = QgsProject.instance()
    found = prj.mapLayersByName(lname)
    lyr = found[0] if found else None
    if lyr is None:
        lyr = QgsVectorLayer(f"{gtype}?crs={crs.authid()}", lname, "memory")
        lyr.dataProvider().addAttributes([QgsField("rotulo", qtype("string")), QgsField("hora", qtype("string"))])
        lyr.updateFields()
        prj.addMapLayer(lyr)
    f = QgsFeature(lyr.fields())
    f.setGeometry(geom)
    f.setAttributes([label, time.strftime("%H:%M:%S")])
    lyr.dataProvider().addFeatures([f])
    lyr.updateExtents()
    last = max(lyr.allFeatureIds())
    lyr.selectByIds([last])
    lyr.triggerRepaint()
    return lyr, last


def _make_capture_tool(canvas, kind):
    from qgis.gui import QgsMapTool, QgsRubberBand
    from qgis.PyQt.QtCore import Qt, pyqtSignal
    from qgis.PyQt.QtGui import QColor

    geom_type = {"point": enum("Qgis.GeometryType.Point", "QgsWkbTypes.PointGeometry"),
                 "line": enum("Qgis.GeometryType.Line", "QgsWkbTypes.LineGeometry"),
                 "polygon": enum("Qgis.GeometryType.Polygon", "QgsWkbTypes.PolygonGeometry")}[kind]

    class CaptureTool(QgsMapTool):
        finished = pyqtSignal(object)  # lista de QgsPointXY, ou None se cancelado

        def __init__(self):
            super().__init__(canvas)
            self.points = []
            self.band = QgsRubberBand(canvas, geom_type)
            self.band.setColor(QColor(255, 0, 140, 160))
            self.band.setWidth(2)

        def canvasMoveEvent(self, e):  # noqa: N802
            if self.points and kind != "point":
                self.band.movePoint(e.mapPoint())

        def canvasReleaseEvent(self, e):  # noqa: N802
            if e.button() == Qt.MouseButton.RightButton:
                need = 2 if kind == "line" else 3
                self._finish(self.points if len(self.points) >= need else None)
                return
            p = QgsPointXY(e.mapPoint())
            self.points.append(p)
            if kind == "point":
                self._finish(self.points)
                return
            if len(self.points) == 1:
                self.band.addPoint(p)
            self.band.addPoint(p)

        def keyPressEvent(self, e):  # noqa: N802
            if e.key() == Qt.Key.Key_Escape:
                self._finish(None)

        def _finish(self, pts):
            self.band.reset(geom_type)
            canvas.scene().removeItem(self.band)
            self.finished.emit(pts)

    return CaptureTool()


@tool(
    "capture_on_map",
    "Pede para o usuário CLICAR um ponto ou DESENHAR uma linha/área no mapa e espera. Use quando ele disser "
    "'aqui', 'esse ponto', 'essa linha' e não houver feição selecionada. O desenho vai para a camada "
    "'Agente - pontos/linhas/áreas' (fica selecionado) para usar nas outras tools.",
    {"kind": {"type": "string", "enum": ["point", "line", "polygon"]},
     "message": {"type": "string", "description": "Instrução curta para o usuário, ex.: 'Clique no ponto da saída d'água'"},
     "label": {"type": "string", "description": "Rótulo para guardar junto (opcional)"}},
    ["kind"],
)
def capture_on_map(kind, message="", label=""):
    from qgis.PyQt.QtCore import QEventLoop
    from qgis.utils import iface

    if iface is None:
        raise RuntimeError("Sem interface do QGIS (rodando fora do QGIS Desktop).")
    canvas = iface.mapCanvas()
    hint = {"point": "Clique no mapa.", "line": "Clique os vértices; botão DIREITO termina.",
            "polygon": "Clique os vértices; botão DIREITO fecha a área."}[kind]
    iface.messageBar().pushInfo("QGIS Agent", f"{message or ''} {hint} (Esc cancela)".strip())
    previous = canvas.mapTool()
    tool_ = _make_capture_tool(canvas, kind)
    result = {}
    loop = QEventLoop()

    def done(pts):
        result["pts"] = pts
        loop.quit()

    tool_.finished.connect(done)
    canvas.setMapTool(tool_)
    canvas.setFocus()
    loop.exec()
    canvas.setMapTool(previous) if previous else canvas.unsetMapTool(tool_)
    iface.messageBar().clearWidgets()
    pts = result.get("pts")
    if not pts:
        return {"cancelado": True, "observacao": "O usuário cancelou. Pergunte como prefere seguir."}
    if kind == "point":
        geom = QgsGeometry.fromPointXY(pts[0])
    elif kind == "line":
        geom = QgsGeometry.fromPolylineXY(pts)
    else:
        geom = QgsGeometry.fromPolygonXY([pts + [pts[0]]])
    crs = canvas.mapSettings().destinationCrs()
    lyr, fid = store_geometry(kind, geom, crs, label)
    out = {"camada": lyr.name(), "feature_id": fid, "crs": crs.authid()}
    if kind == "point":
        out.update({"x": round(pts[0].x(), 3), "y": round(pts[0].y(), 3)})
    elif kind == "line":
        out["comprimento_m"] = round(geom.length(), 1) if not crs.isGeographic() else None
    else:
        out["area_ha"] = round(geom.area() / 1e4, 3) if not crs.isGeographic() else None
    return out


def _norm(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


@tool(
    "find_files",
    "Procura arquivos de dados (tif, gpkg, shp, kml, dxf, csv, laz...) nas pastas de dados configuradas (⚙) e na "
    "pasta do projeto, por palavras do nome ou do caminho. Ex.: 'santa rita orto', 'santa rita mde'.",
    {"query": {"type": "string"},
     "folder": {"type": "string", "description": "Pasta específica (opcional)"},
     "limit": {"type": "integer", "description": "Padrão 15"}},
    ["query"],
)
def find_files(query, folder="", limit=15):
    from .. import config

    roots = [folder] if folder else [p for p in (config.get_setting("data_folders") or "").split(";") if p.strip()]
    prj = QgsProject.instance().fileName()
    if prj and not folder:
        roots.append(os.path.dirname(prj))
    roots = [os.path.expanduser(r.strip()) for r in roots if r and os.path.isdir(os.path.expanduser(r.strip()))]
    if not roots:
        raise ValueError("Nenhuma pasta de dados configurada. Peça ao usuário para cadastrar em ⚙ > Pastas de dados, "
                         "ou informe 'folder'.")
    words = [w for w in _norm(query).replace("_", " ").replace("-", " ").split() if len(w) > 1]
    hits, scanned, t0 = [], 0, time.time()
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith((".", "_agent_backups"))]
            if dirpath.lower().endswith(".gdb"):
                filenames = [""]
            for fn in filenames:
                scanned += 1
                full = os.path.join(dirpath, fn) if fn else dirpath
                ext = os.path.splitext(full)[1].lower()
                if ext not in GEO_EXT:
                    continue
                hay = _norm(full).replace("_", " ").replace("-", " ")
                score = sum(1 for w in words if w in hay)
                if score:
                    st = os.stat(full)
                    hits.append((-score, -st.st_mtime, full, st.st_size))
            if scanned > 60000 or time.time() - t0 > 8:
                break
    hits.sort()
    return {"pastas": roots, "encontrados": [
        {"arquivo": h[2], "tamanho_mb": round(h[3] / 1e6, 1),
         "modificado": time.strftime("%d/%m/%Y", time.localtime(-h[1]))} for h in hits[: int(limit)]],
        "observacao": "Varredura interrompida (pasta muito grande)." if scanned > 60000 else ""}
