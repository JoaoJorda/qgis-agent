"""Saída: salvar projeto e exportar mapa (2 tools)."""
import os

from qgis.core import (
    QgsCoordinateTransform,
    QgsLayoutExporter,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemPicture,
    QgsLayoutItemScaleBar,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsPrintLayout,
    QgsProject,
    QgsRectangle,
)

from .base import find_layer, free_path
from .compat import EXPORT_OK, LANDSCAPE, LAYOUT_MM, PORTRAIT
from .registry import tool

_NORTH = ":/images/north_arrows/layout_default_north_arrow.svg"


def _mm(x, y):
    return QgsLayoutPoint(x, y, LAYOUT_MM)


def _size(w, h):
    return QgsLayoutSize(w, h, LAYOUT_MM)


@tool(
    "save_project",
    "Salva o projeto (.qgz). Sem path, salva no arquivo atual; com path, salva como novo arquivo.",
    {"path": {"type": "string", "description": "Novo caminho .qgz (opcional)"},
     "overwrite": {"type": "boolean", "description": "Só com autorização explícita do usuário"}},
)
def save_project(path="", overwrite=False):
    prj = QgsProject.instance()
    if path:
        if not path.lower().endswith((".qgz", ".qgs")):
            path += ".qgz"
        path = os.path.expanduser(path)
        if os.path.abspath(path) != os.path.abspath(prj.fileName() or "-"):
            path = free_path(path, overwrite)
        ok = prj.write(path)
    else:
        if not prj.fileName():
            raise ValueError("O projeto ainda não tem arquivo. Pergunte ao usuário onde salvar (path).")
        ok = prj.write()
    if not ok:
        raise RuntimeError(f"Falha ao salvar o projeto: {prj.error()}")
    return {"salvo_em": prj.fileName()}


def _map_extent(prj, extent_layer):
    if extent_layer:
        lyr = find_layer(extent_layer)
        return QgsCoordinateTransform(lyr.crs(), prj.crs(), prj).transformBoundingBox(lyr.extent())
    try:
        from qgis.utils import iface

        if iface is not None:
            return iface.mapCanvas().extent()
    except Exception:
        pass
    rect = QgsRectangle()
    (rect.setNull if hasattr(rect, "setNull") else rect.setMinimal)()
    for lyr in prj.mapLayers().values():
        rect.combineExtentWith(QgsCoordinateTransform(lyr.crs(), prj.crs(), prj).transformBoundingBox(lyr.extent()))
    return rect


@tool(
    "export_map",
    "Exporta o mapa como PDF ou imagem (PNG/JPG) com título, legenda, barra de escala e norte. Enquadra a vista atual "
    "ou a extensão de 'extent_layer'. O layout fica salvo no projeto para ajustes manuais.",
    {
        "output_path": {"type": "string", "description": "Arquivo .pdf, .png ou .jpg"},
        "title": {"type": "string"},
        "extent_layer": {"type": "string", "description": "Camada que enquadra o mapa (opcional; padrão = vista atual)"},
        "paper": {"type": "string", "description": "A4 (padrão), A3, A2, A1, A0"},
        "orientation": {"type": "string", "enum": ["landscape", "portrait"]},
        "legend": {"type": "boolean", "description": "Padrão true"},
        "overwrite": {"type": "boolean", "description": "Só com autorização explícita do usuário"},
    },
    ["output_path"],
)
def export_map(output_path, title="", extent_layer="", paper="A4", orientation="landscape", legend=True, overwrite=False):
    path = free_path(output_path, overwrite)
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".pdf", ".png", ".jpg", ".jpeg"):
        raise ValueError("Use .pdf, .png ou .jpg")

    prj = QgsProject.instance()
    mgr = prj.layoutManager()
    name = f"QGIS Agent - {title or 'mapa'}"
    old = mgr.layoutByName(name)
    if old is not None:
        mgr.removeLayout(old)  # layout gerado pelo agente: pode substituir

    layout = QgsPrintLayout(prj)
    layout.initializeDefaults()
    layout.setName(name)
    page = layout.pageCollection().page(0)
    page.setPageSize(paper.upper(), LANDSCAPE if orientation == "landscape" else PORTRAIT)
    w, h = page.pageSize().width(), page.pageSize().height()

    top = 10.0
    if title:
        lbl = QgsLayoutItemLabel(layout)
        lbl.setText(title)
        fmt = lbl.textFormat()
        fmt.setSize(20)
        lbl.setTextFormat(fmt)
        layout.addLayoutItem(lbl)
        lbl.attemptMove(_mm(10, 7))
        lbl.attemptResize(_size(w - 20, 12))
        top = 22.0

    rect = _map_extent(prj, extent_layer)
    if rect.isEmpty():
        raise ValueError("Não há nada para enquadrar no mapa.")
    rect.scale(1.05)
    m = QgsLayoutItemMap(layout)
    m.setFrameEnabled(True)
    layout.addLayoutItem(m)
    m.attemptMove(_mm(10, top))
    m.attemptResize(_size(w - 20, h - top - 10))
    m.zoomToExtent(rect)

    if legend:
        leg = QgsLayoutItemLegend(layout)
        leg.setLinkedMap(m)
        layout.addLayoutItem(leg)
        leg.attemptMove(_mm(14, top + 4))
    sb = QgsLayoutItemScaleBar(layout)
    sb.setStyle("Single Box")
    sb.setLinkedMap(m)
    sb.applyDefaultSize()
    layout.addLayoutItem(sb)
    sb.attemptMove(_mm(14, h - 24))
    try:
        pic = QgsLayoutItemPicture(layout)
        pic.setPicturePath(_NORTH)
        layout.addLayoutItem(pic)
        pic.attemptMove(_mm(w - 30, top + 4))
        pic.attemptResize(_size(14, 14))
    except Exception:
        pass
    mgr.addLayout(layout)

    exporter = QgsLayoutExporter(layout)
    if ext == ".pdf":
        res = exporter.exportToPdf(path, QgsLayoutExporter.PdfExportSettings())
    else:
        settings = QgsLayoutExporter.ImageExportSettings()
        settings.dpi = 200
        res = exporter.exportToImage(path, settings)
    if res != EXPORT_OK:
        raise RuntimeError(f"Falha ao exportar (código {res}). Confira se a pasta tem permissão de escrita.")
    return {"arquivo": path, "layout": name, "dica": "Para ajustar à mão: Projeto > Layouts > " + name}
