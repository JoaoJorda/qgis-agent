"""Smoke test: roda TODAS as tools contra dados de exemplo e mostra OK/FALHA.

Dentro do QGIS (Console Python):
    exec(open('/caminho/qgis_agent/tests/smoke_test.py').read())
Fora do QGIS (headless, Linux):
    QT_QPA_PLATFORM=offscreen python3 qgis_agent/tests/smoke_test.py

Dentro do QGIS, abra um projeto NOVO e vazio antes (o teste recusa rodar com camadas abertas).
Os dados de teste ficam numa pasta temporária: nada dos seus arquivos é tocado.
Confirmações são aprovadas automaticamente (o texto de cada uma é impresso).
"""
import os
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from qgis.core import QgsApplication  # noqa: E402

_app = None
if QgsApplication.instance() is None:  # headless
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QgsApplication.setPrefixPath("/usr", True)
    _app = QgsApplication([], False)
    _app.initQgis()
    sys.path.append("/usr/share/qgis/python/plugins")
    from processing.core.Processing import Processing

    Processing.initialize()

from qgis.core import (  # noqa: E402
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from qgis_agent.tools import LOAD_ERRORS, registry  # noqa: E402
from qgis_agent.tools.base import qtype  # noqa: E402

CONFIRMS = []
registry._ask_confirmation = lambda name, msg, args: CONFIRMS.append((name, msg)) or True

TMP = tempfile.mkdtemp(prefix="qgis_agent_smoke_")
RESULTS = []


def run(name, args, expect_error=False, check=None, label=None):
    out = registry.execute(name, args)
    ok = out["is_error"] == expect_error
    note = out["content"][:160].replace("\n", " ")
    if ok and check:
        try:
            ok = bool(check(out["content"]))
            if not ok:
                note = "check falhou: " + note
        except Exception as e:
            ok, note = False, f"check: {e}"
    RESULTS.append((label or name, ok, note))
    return out


# ------------------------------ dados de exemplo ------------------------------
def make_data():
    utm = QgsCoordinateReferenceSystem("EPSG:31983")
    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    tr = QgsCoordinateTransform(utm, wgs, QgsProject.instance())

    bairros = QgsVectorLayer("Polygon?crs=EPSG:31983", "bairros", "memory")
    pr = bairros.dataProvider()
    pr.addAttributes([QgsField("nome", qtype("string")), QgsField("populacao", qtype("integer")),
                      QgsField("regiao", qtype("string"))])
    bairros.updateFields()
    x0, y0, s = 609000, 7795000, 1000
    feats, centers = [], []
    for i in range(3):
        for j in range(3):
            x, y = x0 + i * s, y0 + j * s
            f = QgsFeature(bairros.fields())
            f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} {y},{x+s} {y},{x+s} {y+s},{x} {y+s},{x} {y}))"))
            n = i * 3 + j + 1
            f.setAttributes([f"B{n}", 1000 * n, ["Norte", "Centro", "Sul"][j]])
            feats.append(f)
            centers.append((x + s / 2, y + s / 2))
    pr.addFeatures(feats)

    escolas = QgsVectorLayer("Point?crs=EPSG:4326", "escolas", "memory")
    pe = escolas.dataProvider()
    pe.addAttributes([QgsField("nome", qtype("string")), QgsField("tipo", qtype("string"))])
    escolas.updateFields()
    pts = []
    for k, (cx, cy) in enumerate(centers[:6]):
        p = tr.transform(QgsPointXY(cx + 100, cy - 100))
        f = QgsFeature(escolas.fields())
        f.setGeometry(QgsGeometry.fromPointXY(p))
        f.setAttributes([f"Escola {k+1}", "municipal" if k % 2 else "estadual"])
        pts.append(f)
    pe.addFeatures(pts)

    gpkg = os.path.join(TMP, "base.gpkg")
    for i, lyr in enumerate((bairros, escolas)):
        o = QgsVectorFileWriter.SaveVectorOptions()
        o.driverName, o.layerName = "GPKG", lyr.name()
        if i:
            o.actionOnExistingFile = QgsVectorFileWriter.CreateOrOverwriteLayer
        QgsVectorFileWriter.writeAsVectorFormatV3(lyr, gpkg, QgsProject.instance().transformContext(), o)

    csv_path = os.path.join(TMP, "dados_bairros.csv")
    with open(csv_path, "w", encoding="utf-8") as fh:
        fh.write("nome;renda_media\n" + "".join(f"B{n};{1500 + n * 250},50\n" for n in range(1, 10)))
    pts_csv = os.path.join(TMP, "pontos.csv")
    with open(pts_csv, "w", encoding="utf-8") as fh:
        fh.write("id,latitude,longitude\n1,-19.92,-43.94\n2,-19.93,-43.95\n")

    dem = None
    try:
        import math
        import struct

        from osgeo import gdal, osr

        dem = os.path.join(TMP, "mde.tif")
        ds = gdal.GetDriverByName("GTiff").Create(dem, 60, 60, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((x0, 50, 0, y0 + 3000, 0, -50))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(31983)
        ds.SetProjection(srs.ExportToWkt())
        vals = [800 + 3 * x + 2 * y + 20 * math.sin(x / 6) for y in range(60) for x in range(60)]
        ds.GetRasterBand(1).WriteRaster(0, 0, 60, 60, struct.pack(f"{len(vals)}f", *vals))
        ds = None
    except Exception:
        dem = None
    return gpkg, csv_path, pts_csv, dem


def main():
    if _app is None and QgsProject.instance().mapLayers():
        print("Abra um projeto NOVO e vazio antes de rodar o teste (ele cria e remove camadas).")
        return 1
    QgsProject.instance().clear()
    gpkg, csv_path, pts_csv, dem = make_data()
    print(f"QGIS {__import__('qgis.core', fromlist=['Qgis']).Qgis.version()} | {len(registry.all_tools())} tools | "
          f"erros de carga: {list(LOAD_ERRORS) or 'nenhum'} | pasta: {TMP}")

    # camadas
    run("add_layer", {"path": gpkg}, check=lambda c: c.count('"id"') == 2, label="add_layer (gpkg com 2 camadas)")
    run("add_layer", {"path": csv_path, "name": "dados"}, check=lambda c: "sem geometria" in c, label="add_layer (csv tabela ;)")
    run("add_layer", {"path": pts_csv, "name": "pontos_csv"}, check=lambda c: "longitude/latitude" in c, label="add_layer (csv lat/lon)")
    run("add_layer", {"path": "osm"}, label="add_layer (OSM)")
    if dem:
        run("add_layer", {"path": dem, "name": "mde"}, label="add_layer (raster)")
    run("add_layer", {"path": "/nao/existe.shp"}, expect_error=True, label="add_layer (arquivo inexistente -> erro)")

    # consulta
    run("list_layers", {}, check=lambda c: "bairros" in c and "campos" in c)
    run("get_layer_info", {"layer": "BAIRROS"}, check=lambda c: "populacao" in c, label="get_layer_info (nome sem caixa)")
    run("query_features", {"layer": "bairros", "expression": '"populacao" > 5000'}, check=lambda c: '"total": 4' in c)
    run("query_features", {"layer": "bairros", "count_only": True}, check=lambda c: '"total": 9' in c, label="query_features (count_only)")
    run("query_features", {"layer": "bairros", "expression": '"populacao" >>> 1'}, expect_error=True, label="query_features (expressão inválida -> erro)")
    run("get_field_statistics", {"layer": "bairros", "field": "populacao"}, check=lambda c: '"soma": 45000' in c)
    run("get_unique_values", {"layer": "bairros", "field": "regiao"}, check=lambda c: '"distintos": 3' in c)
    run("select_by_expression", {"layer": "bairros", "expression": "\"regiao\" = 'Sul'"}, check=lambda c: '"selecionadas": 3' in c)
    run("select_by_location", {"layer": "bairros", "reference_layer": "escolas"}, check=lambda c: '"selecionadas": 6' in c)
    run("query_features", {"layer": "bairros", "only_selected": True, "count_only": True}, check=lambda c: '"total": 6' in c, label="query_features (only_selected)")
    run("clear_selection", {})

    # camadas: propriedades / exportar / remover
    run("set_layer_property", {"layer": "bairros", "opacity": 0.6, "filter": "\"populacao\" >= 2000"},
        check=lambda c: '"feicoes_visiveis": 8' in c)
    run("set_layer_property", {"layer": "bairros", "filter": ""}, check=lambda c: "removido" in c, label="set_layer_property (remove filtro)")
    run("save_layer_as", {"layer": "escolas", "output_path": os.path.join(TMP, "saida", "escolas.geojson")})
    run("save_layer_as", {"layer": "escolas", "output_path": os.path.join(TMP, "saida", "escolas.geojson")},
        expect_error=True, label="save_layer_as (não sobrescreve -> erro)")

    # mapa / medição
    run("measure_layer", {"layer": "bairros"}, check=lambda c: '"area_ha": 900' in c or '"area_ha": 899' in c)
    run("suggest_utm_crs", {"layer": "escolas"}, check=lambda c: "EPSG:31983" in c)

    # geoprocessamento
    run("buffer_layer", {"layer": "escolas", "distance": 200}, expect_error=True, label="buffer_layer (camada em graus -> erro guiado)")
    run("reproject_layer", {"layer": "escolas", "target_crs": "EPSG:31983", "output_name": "escolas_utm"})
    run("buffer_layer", {"layer": "escolas_utm", "distance": 300, "output_name": "raio_300m"}, check=lambda c: "raio_300m" in c)
    run("clip_layer", {"layer": "escolas_utm", "clip_layer": "bairros"})
    QgsProject.instance().addMapLayer(QgsVectorLayer("Point?crs=EPSG:31983", "regiao", "memory"))  # armadilha do _resolve
    run("dissolve_layer", {"layer": "bairros", "fields": ["regiao"], "output_name": "regioes"},
        check=lambda c: '"feicoes": 3' in c, label="dissolve_layer (campo com nome igual a camada)")
    run("extract_by_expression", {"layer": "bairros", "expression": "\"regiao\" = 'Norte'"}, check=lambda c: '"feicoes": 3' in c)
    run("search_algorithms", {"query": "declividade"}, check=lambda c: "slope" in c.lower(), label="search_algorithms (pt: declividade)")
    run("search_algorithms", {"query": "mapa de calor"}, check=lambda c: "heatmap" in c.lower() or "kernel" in c.lower(), label="search_algorithms (pt: mapa de calor)")
    run("describe_algorithm", {"algorithm_id": "native:centroids"}, check=lambda c: "INPUT" in c)
    run("run_algorithm", {"algorithm_id": "native:centroids", "parameters": {"INPUT": "bairros"}, "output_name": "centroides"},
        check=lambda c: "centroides" in c)
    run("run_algorithm", {"algorithm_id": "native:centroids", "parameters": {"ENTRADA": "bairros"}},
        expect_error=True, label="run_algorithm (parâmetro inventado -> erro)")
    if dem:
        run("run_algorithm", {"algorithm_id": "native:slope", "parameters": {"INPUT": "mde"}, "output_name": "declividade"},
            label="run_algorithm (raster: declividade)")

    # atributos (edição pendente + desfazer)
    run("calculate_field", {"layer": "bairros", "field": "dens", "expression": '"populacao" / ($area / 1000000)',
                            "create_type": "double"}, check=lambda c: "PENDENTE" in c)
    b = QgsProject.instance().mapLayersByName("bairros")[0]
    RESULTS.append(("calculate_field fica pendente (não grava)", b.isEditable() and b.isModified(), ""))
    b.undoStack().undo()
    RESULTS.append(("calculate_field desfaz em 1 Ctrl+Z", b.fields().indexOf("dens") < 0, ""))
    b.rollBack()
    run("calculate_field", {"layer": "bairros", "field": "x", "expression": "1"}, expect_error=True,
        label="calculate_field (campo inexistente sem create_type -> erro)")

    # estilo
    run("set_style", {"layer": "escolas", "mode": "single", "fill_color": "vermelho", "size": 3})
    run("set_style", {"layer": "bairros", "mode": "categorized", "field": "regiao"}, check=lambda c: '"categorias": 3' in c)
    run("set_style", {"layer": "bairros", "mode": "graduated", "field": "populacao", "classes": 4, "color_ramp": "Blues"})
    if dem:
        run("set_style", {"layer": "mde", "mode": "raster_ramp", "color_ramp": "Viridis"})
    run("set_label", {"layer": "bairros", "field": "nome"})
    run("set_label", {"layer": "bairros"}, check=lambda c: '"rotulos": false' in c, label="set_label (desligar)")

    # saída
    run("export_map", {"output_path": os.path.join(TMP, "mapa.pdf"), "title": "Bairros", "extent_layer": "bairros"},
        check=lambda c: os.path.getsize(os.path.join(TMP, "mapa.pdf")) > 1000)
    run("export_map", {"output_path": os.path.join(TMP, "mapa.png"), "title": "Bairros PNG"},
        check=lambda c: os.path.getsize(os.path.join(TMP, "mapa.png")) > 1000, label="export_map (png)")
    run("save_project", {}, expect_error=True, label="save_project (sem arquivo -> pede caminho)")
    run("save_project", {"path": os.path.join(TMP, "projeto")}, check=lambda c: "projeto.qgz" in c)
    run("run_pyqgis", {"code": "result = len(QgsProject.instance().mapLayers())"})
    run("remove_layer", {"layer": "regiao"})

    # robustez do registro
    run("get_layer_info", {"camada": "bairros"}, expect_error=True, label="argumento com nome errado -> erro claro")
    run("tool_que_nao_existe", {}, expect_error=True, label="tool inexistente -> erro")
    RESULTS.append(("resultado grande é compactado (JSON válido)", len(registry.compact(list(range(50000)))) <= 8000, ""))

    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        run("navigate_map", {"action": "full"}, expect_error=True, label="navigate_map (sem interface -> erro esperado)")

    tested = {r[0].split(" ")[0] for r in RESULTS}
    untested = sorted(set(registry.all_tools()) - tested)
    fails = [r for r in RESULTS if not r[1]]
    print()
    for label, ok, note in RESULTS:
        print(f"{'OK   ' if ok else 'FALHA'} {label}" + ("" if ok else f"  -> {note}"))
    print(f"\n{len(RESULTS) - len(fails)}/{len(RESULTS)} verificações OK | confirmações pedidas: {[c[0] for c in CONFIRMS]}")
    if untested:
        print("Tools testadas em terrain_test.py:", untested)
    return len(fails)


try:
    failures = main()
except Exception:
    traceback.print_exc()
    failures = 1
if _app is not None:
    QgsProject.instance().clear()
    sys.exit(1 if failures else 0)
