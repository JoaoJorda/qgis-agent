"""Gerenciar camadas (4 tools)."""
import csv
import os
from pathlib import Path

from qgis.core import (
    QgsCoordinateTransform,
    QgsFeatureRequest,
    QgsProject,
    QgsProviderRegistry,
    QgsProviderSublayerDetails,
    QgsRasterLayer,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from .base import LAYER, find_layer, free_path, get_crs, layer_ref, vlayer
from qgis.PyQt.QtCore import QUrl, QUrlQuery

from .compat import NO_GEOMETRY, WRITER_OK
from .registry import tool

_ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/{s}/MapServer/tile/%7Bz%7D/%7By%7D/%7Bx%7D"
BASEMAPS = {
    "osm": [("OpenStreetMap", "https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png", 19)],
    "satelite": [("Satélite (Esri)", _ESRI.format(s="World_Imagery"), 19)],
    "hibrido": [("Satélite (Esri)", _ESRI.format(s="World_Imagery"), 19),
                ("Estradas (Esri)", _ESRI.format(s="Reference/World_Transportation"), 19),
                ("Nomes e limites (Esri)", _ESRI.format(s="Reference/World_Boundaries_and_Places"), 19)],
    "topografico": [("OpenTopoMap", "https://tile.opentopomap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png", 17)],
}
_X_NAMES = ("longitude", "lon", "long", "lng", "x", "coord_x", "utm_e", "este", "easting")
_Y_NAMES = ("latitude", "lat", "y", "coord_y", "utm_n", "norte", "northing")


def _add_basemap(kind):
    prj = QgsProject.instance()
    root = prj.layerTreeRoot()
    added = []
    group = root.insertGroup(len(root.children()), "Mapa base híbrido") if kind == "hibrido" else None
    for title, url, zmax in BASEMAPS[kind]:
        lyr = QgsRasterLayer(f"type=xyz&url={url}&zmax={zmax}&zmin=0", title, "wms")
        if not lyr.isValid():
            raise RuntimeError(f"Não consegui criar o mapa base {title}.")
        prj.addMapLayer(lyr, False)
        if group is not None:
            group.insertLayer(0, lyr)  # rótulos por cima da imagem
        else:
            root.insertLayer(len(root.children()), lyr)  # embaixo de tudo
        added.append(layer_ref(lyr))
    return {"adicionadas": added, "fonte": "Esri/OSM: uso conforme os termos de cada serviço"}


def _add_csv(path, name, x_field, y_field, crs):
    with open(path, encoding="utf-8-sig", errors="ignore") as fh:
        head = fh.readline()
    delimiter = max((";", ",", "\t", "|"), key=head.count)
    cols = [c.strip().strip('"') for c in next(csv.reader([head], delimiter=delimiter))]
    low = {c.lower(): c for c in cols}
    x_field = x_field or next((low[n] for n in _X_NAMES if n in low), "")
    y_field = y_field or next((low[n] for n in _Y_NAMES if n in low), "")
    q = {"type": "csv", "delimiter": "\\t" if delimiter == "\t" else delimiter, "detectTypes": "yes"}
    if delimiter == ";":
        q["decimalPoint"] = ","  # CSV de Excel brasileiro
    if x_field and y_field:
        q.update({"xField": x_field, "yField": y_field, "crs": crs or "EPSG:4326"})
    else:
        q["geomType"] = "none"
    url, query = QUrl.fromLocalFile(str(Path(path).absolute())), QUrlQuery()
    for k, v in q.items():
        query.addQueryItem(k, v)
    url.setQuery(query)
    lyr = QgsVectorLayer(url.toString(), name, "delimitedtext")
    if not lyr.isValid():
        raise ValueError(f"Não consegui abrir o CSV {path}. Colunas: {cols}")
    QgsProject.instance().addMapLayer(lyr)
    out = {"adicionadas": [layer_ref(lyr)], "colunas": cols}
    out["geometria"] = f"pontos por {x_field}/{y_field} ({q['crs']})" if "xField" in q else "tabela sem geometria"
    return out


@tool(
    "add_layer",
    "Adiciona camada(s) ao projeto: arquivo (shp, gpkg, geojson, kml, dxf, tif, csv...) ou mapa base "
    "(path='osm', 'satelite', 'hibrido' = satélite + estradas + nomes, 'topografico'). GeoPackage/KML com várias "
    "camadas: adiciona todas. CSV: detecta separador e colunas de coordenadas.",
    {
        "path": {"type": "string", "description": "Caminho do arquivo, ou osm/satelite/hibrido/topografico"},
        "name": {"type": "string", "description": "Nome da camada (opcional)"},
        "x_field": {"type": "string", "description": "CSV: coluna X/longitude (opcional, detecta sozinho)"},
        "y_field": {"type": "string", "description": "CSV: coluna Y/latitude (opcional)"},
        "crs": {"type": "string", "description": "CSV: CRS das coordenadas (padrão EPSG:4326)"},
    },
    ["path"],
)
def add_layer(path, name="", x_field="", y_field="", crs=""):
    key = path.strip().lower().replace("é", "e").replace("í", "i")
    key = {"openstreetmap": "osm", "satellite": "satelite", "hybrid": "hibrido", "topo": "topografico"}.get(key, key)
    if key in BASEMAPS:
        return _add_basemap(key)
    path = os.path.expanduser(path.strip())
    if not os.path.exists(path):
        raise FileNotFoundError(f"Arquivo não encontrado: {path}")
    name = name or Path(path).stem
    if path.lower().endswith((".csv", ".txt")):
        return _add_csv(path, name, x_field, y_field, crs)

    details = QgsProviderRegistry.instance().querySublayers(path)
    if not details:
        raise ValueError(f"Nenhuma camada encontrada em {path}")
    opts = QgsProviderSublayerDetails.LayerOptions(QgsProject.instance().transformContext())
    added = []
    for d in details:
        lyr = d.toLayer(opts)
        if lyr is None or not lyr.isValid():
            continue
        if len(details) == 1:
            lyr.setName(name)
        QgsProject.instance().addMapLayer(lyr)
        added.append(layer_ref(lyr))
    if not added:
        raise ValueError(f"Não consegui abrir: {path}")
    return {"adicionadas": added}


def _remove_preview(layer):
    lyr = find_layer(layer)
    msg = f"Remover a camada <b>{lyr.name()}</b> do projeto?<br>O arquivo no disco NÃO é apagado."
    if isinstance(lyr, QgsVectorLayer) and lyr.isEditable() and lyr.isModified():
        msg += "<br><br><b>Atenção:</b> a camada tem edições NÃO SALVAS, que serão perdidas."
    return msg


@tool("remove_layer", "Remove uma camada do projeto (não apaga o arquivo).", {"layer": LAYER}, ["layer"],
      confirm=_remove_preview)
def remove_layer(layer):
    lyr = find_layer(layer)
    name = lyr.name()
    if isinstance(lyr, QgsVectorLayer) and lyr.isEditable():
        lyr.rollBack()
    QgsProject.instance().removeMapLayer(lyr.id())
    return {"removida": name}


@tool(
    "set_layer_property",
    "Altera propriedades de exibição de uma camada (uma ou várias de uma vez): visibilidade, opacidade, nome, "
    "filtro (só mostra as feições que passam). Não altera os dados.",
    {
        "layer": LAYER,
        "visible": {"type": "boolean"},
        "opacity": {"type": "number", "description": "0 (transparente) a 1 (opaca)"},
        "name": {"type": "string", "description": "Novo nome"},
        "filter": {"type": "string", "description": "Filtro na sintaxe SQL da fonte, ex.: \"uf\" = 'MG'. String vazia remove o filtro"},
    },
    ["layer"],
)
def set_layer_property(layer, visible=None, opacity=None, name=None, filter=None):
    lyr = find_layer(layer)
    done = {}
    if visible is not None:
        node = QgsProject.instance().layerTreeRoot().findLayer(lyr.id())
        if node is None:
            raise ValueError("A camada não está no painel de camadas.")
        node.setItemVisibilityChecked(bool(visible))
        done["visivel"] = bool(visible)
    if opacity is not None:
        lyr.setOpacity(max(0.0, min(1.0, float(opacity))))
        done["opacidade"] = lyr.opacity()
    if filter is not None:
        if not isinstance(lyr, QgsVectorLayer):
            raise ValueError("Filtro só funciona em camada vetorial.")
        if lyr.isEditable():
            raise ValueError("Saia do modo de edição antes de aplicar filtro.")
        if not lyr.setSubsetString(filter):
            raise ValueError(f"Filtro recusado pela fonte de dados: {filter}")
        done["filtro"] = filter or "(removido)"
        n = lyr.featureCount()
        if n < 0:  # alguns provedores (gpkg) só sabem contando
            n = sum(1 for _ in lyr.getFeatures(QgsFeatureRequest().setFlags(NO_GEOMETRY).setNoAttributes()))
        done["feicoes_visiveis"] = n
    if name:
        lyr.setName(name)
        done["nome"] = name
    if not done:
        raise ValueError("Nada para alterar: passe visible, opacity, name ou filter.")
    lyr.triggerRepaint()
    return {"camada": lyr.name(), **done}


@tool(
    "save_layer_as",
    "Exporta uma camada vetorial para arquivo (formato pela extensão: .gpkg .shp .geojson .csv .kml .xlsx). "
    "Pode exportar só a seleção e reprojetar. Use também para salvar em disco uma camada temporária. Não sobrescreve.",
    {
        "layer": LAYER,
        "output_path": {"type": "string"},
        "only_selected": {"type": "boolean"},
        "target_crs": {"type": "string", "description": "Reprojetar na exportação (opcional), ex.: EPSG:4326"},
        "add_to_project": {"type": "boolean", "description": "Carregar o arquivo gerado no projeto (padrão false)"},
        "overwrite": {"type": "boolean", "description": "Só com autorização explícita do usuário"},
    },
    ["layer", "output_path"],
)
def save_layer_as(layer, output_path, only_selected=False, target_crs="", add_to_project=False, overwrite=False):
    lyr = vlayer(layer)
    path = free_path(output_path, overwrite)
    ext = os.path.splitext(path)[1].lstrip(".")
    driver = QgsVectorFileWriter.driverForExtension(ext)
    if not driver:
        raise ValueError(f"Extensão não suportada: .{ext}")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = driver
    opts.fileEncoding = "UTF-8"
    opts.onlySelectedFeatures = bool(only_selected)
    if driver == "DXF":
        opts.skipAttributeCreation = True  # DXF não aceita campos; a cota vai no Z da geometria (curvas 3D)
    prj = QgsProject.instance()
    if target_crs:
        opts.ct = QgsCoordinateTransform(lyr.crs(), get_crs(target_crs), prj)
    res = QgsVectorFileWriter.writeAsVectorFormatV3(lyr, path, prj.transformContext(), opts)
    if res[0] != WRITER_OK:
        raise RuntimeError(f"Falha ao exportar: {res[1]}")
    out = {"salvo_em": path, "formato": driver}
    if add_to_project:
        out.update(add_layer(path))
    return out
