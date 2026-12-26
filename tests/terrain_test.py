"""Teste das tools de terreno, hidrologia e terraceamento num MDE SINTÉTICO de resposta conhecida.

O terreno: encosta de 8% subindo para o norte, com uma grota no meio (x = 300 m). 0,5 m de pixel
(como drone), em SIRGAS 2000 / UTM 21S, perto de Cuiabá. Assim dá para conferir os números:
declividade ~8%, gradiente dos terraços em desnível, espaçamento, bacia na grota etc.

    QT_QPA_PLATFORM=offscreen python3 qgis_agent/tests/terrain_test.py
Dentro do QGIS (projeto NOVO e vazio): exec(open('.../tests/terrain_test.py').read())
"""
import math
import os
import struct
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from qgis.core import QgsApplication  # noqa: E402

_app = None
if QgsApplication.instance() is None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QgsApplication.setPrefixPath("/usr", True)
    _app = QgsApplication([], False)
    _app.initQgis()
    sys.path.append("/usr/share/qgis/python/plugins")
    from processing.core.Processing import Processing

    Processing.initialize()

from osgeo import gdal, ogr, osr  # noqa: E402
from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer  # noqa: E402

from qgis_agent import config  # noqa: E402
from qgis_agent.tools import LOAD_ERRORS, registry  # noqa: E402

registry._ask_confirmation = lambda name, msg, args: True
TMP = tempfile.mkdtemp(prefix="qgis_agent_terreno_")
config.set_setting("output_folder", os.path.join(TMP, "saidas"))
config.set_setting("data_folders", os.path.join(TMP, "dados"))
X0, Y0, SIZE, PX = 600000.0, 8270000.0, 600, 0.5
RESULTS = []


def z_at(xr, yr):
    return 900 + 0.08 * yr - 4 * math.exp(-((xr - 300) ** 2) / (2 * 60 ** 2))


def write_tif(path, w, h, gt, epsg, bands_fn, nbands=1, dtype=gdal.GDT_Float32):
    ds = gdal.GetDriverByName("GTiff").Create(path, w, h, nbands, dtype)
    ds.SetGeoTransform(gt)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    for b in range(1, nbands + 1):
        vals = bands_fn(b)
        fmt = "f" if dtype == gdal.GDT_Float32 else "B"
        ds.GetRasterBand(b).WriteRaster(0, 0, w, h, struct.pack(f"{len(vals)}{fmt}", *vals))
    ds = None


def make_data():
    os.makedirs(os.path.join(TMP, "dados", "Fazenda Santa Rita", "voo_2026_09"), exist_ok=True)
    n = int(SIZE / PX)
    mde = os.path.join(TMP, "dados", "Fazenda Santa Rita", "voo_2026_09", "santa_rita_MDE.tif")
    write_tif(mde, n, n, (X0, PX, 0, Y0 + SIZE, 0, -PX), 31981,
              lambda b: [z_at((c + 0.5) * PX, SIZE - (r + 0.5) * PX) for r in range(n) for c in range(n)])
    orto = os.path.join(TMP, "dados", "Fazenda Santa Rita", "voo_2026_09", "santa_rita_ortomosaico.tif")
    write_tif(orto, 120, 120, (X0, 5, 0, Y0 + SIZE, 0, -5), 31981,
              lambda b: [40 + (b * 13 + r + c) % 30 for r in range(120) for c in range(120)], 3, gdal.GDT_Byte)
    # tile "Copernicus" falso em graus (para testar download_dem sem internet)
    tiles = os.path.join(TMP, "tiles")
    os.makedirs(tiles)
    name = "Copernicus_DSM_COG_10_S16_00_W057_00_DEM"
    write_tif(os.path.join(tiles, name + ".tif"), 100, 100, (-57, 0.01, 0, -15, 0, -0.01), 4326,
              lambda b: [500 + r for r in range(100) for c in range(100)])
    config.set_setting("dem_url_template", os.path.join(tiles, "{name}.tif"))
    return mde, orto


def layer(name, wkt_list, gtype, fields="field=nome:string"):
    lyr = QgsVectorLayer(f"{gtype}?crs=EPSG:31981&{fields}", name, "memory")
    feats = []
    for i, wkt in enumerate(wkt_list):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes([f"T{i + 1}"])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(lyr)
    return lyr


def run(name, args, expect_error=False, check=None, label=None):
    out = registry.execute(name, args)
    ok = out["is_error"] == expect_error
    note = out["content"][:220].replace("\n", " ")
    data = None
    if not out["is_error"]:
        try:
            import json

            data = json.loads(out["content"])
        except ValueError:
            data = out["content"]
    if ok and check:
        try:
            ok = bool(check(data))
            note = "check falhou: " + note if not ok else note
        except Exception as e:
            ok, note = False, f"check: {e} | {note}"
    RESULTS.append((label or name, ok, note))
    return data


def r(x, y):
    return X0 + x, Y0 + y


def main():
    QgsProject.instance().clear()
    mde, orto = make_data()
    sq = lambda a, b, c, d: f"POLYGON(({r(a,b)[0]} {r(a,b)[1]},{r(c,b)[0]} {r(c,b)[1]},{r(c,d)[0]} {r(c,d)[1]},{r(a,d)[0]} {r(a,d)[1]},{r(a,b)[0]} {r(a,b)[1]}))"  # noqa: E731
    talhoes = layer("Talhões", [sq(50, 50, 550, 550), sq(560, 50, 590, 590)], "Polygon")
    talhoes.selectByIds([1])
    layer("Córrego", [f"LINESTRING({r(300, 0)[0]} {r(300, 0)[1]},{r(300, 600)[0]} {r(300, 600)[1]})"], "LineString")
    layer("Perfil", [f"LINESTRING({r(100, 100)[0]} {r(100, 100)[1]},{r(100, 500)[0]} {r(100, 500)[1]})"], "LineString")
    layer("Exutório", [f"POINT({r(305, 70)[0]} {r(305, 70)[1]})"], "Point")

    print(f"{len(registry.all_tools())} tools | erros de carga: {list(LOAD_ERRORS) or 'nenhum'} | {TMP}", flush=True)

    # 3. achar e carregar os arquivos do voo
    run("find_files", {"query": "santa rita mde"}, check=lambda d: d["encontrados"][0]["arquivo"].endswith("MDE.tif"),
        label="find_files (santa rita mde)")
    run("add_layer", {"path": mde, "name": "MDE Santa Rita"})
    run("add_layer", {"path": orto, "name": "Ortomosaico Santa Rita"})
    # 1. mapa base híbrido
    run("add_layer", {"path": "hibrido"}, check=lambda d: len(d["adicionadas"]) == 3, label="add_layer (híbrido)")
    # 2. MDE regional
    run("download_dem", {"area_layer": "Talhões"}, check=lambda d: d["crs"] == "EPSG:31981", label="download_dem (tile local)")
    # 4/5. recortar e reprojetar raster
    run("clip_layer", {"layer": "MDE Santa Rita", "clip_layer": "Talhões", "only_selected": True,
                       "output_name": "MDE talhão"}, label="clip_layer (raster pelo talhão selecionado)")
    run("reproject_layer", {"layer": "Ortomosaico Santa Rita", "target_crs": "EPSG:31982", "set_project_crs": True},
        check=lambda d: d["crs_projeto"] == "EPSG:31982", label="reproject_layer (raster + CRS do projeto)")
    QgsProject.instance().setCrs(QgsProject.instance().mapLayersByName("MDE Santa Rita")[0].crs())
    # 6. brilho/contraste
    run("set_style", {"layer": "Ortomosaico Santa Rita", "mode": "raster_adjust", "stretch": True, "brightness": 40,
                      "contrast": 15}, check=lambda d: d["brilho"] == 40, label="set_style (raster_adjust)")
    # 7. curvas 1 m no talhão
    c = run("contours", {"dem": "MDE Santa Rita", "interval": 1, "mask_layer": "Talhões", "only_selected": True},
            check=lambda d: 35 <= d["curvas"] <= 60, label="contours (1 m no talhão)")
    # 25/26. DXF 3D e KML
    if c:
        dxf = os.path.join(TMP, "curvas.dxf")
        run("save_layer_as", {"layer": c["camada"], "output_path": dxf}, label="save_layer_as (.dxf)")
        ds = ogr.Open(dxf)
        feat = ds.GetLayer(0).GetNextFeature() if ds else None
        g = feat.GetGeometryRef() if feat else None
        RESULTS.append(("DXF sai com Z (cota) para o Civil 3D", g is not None and g.GetZ(0) > 800,
                        f"feições={ds.GetLayer(0).GetFeatureCount() if ds else 0}"))
        kml = os.path.join(TMP, "curvas.kml")
        run("save_layer_as", {"layer": c["camada"], "output_path": kml}, label="save_layer_as (.kml)")
        k = ogr.Open(kml)
        kf = k.GetLayer(0).GetNextFeature() if k else None
        x = kf.GetGeometryRef().GetX(0) if kf else 0
        RESULTS.append(("KML sai em graus (Google Earth)", -58 < x < -55, f"x={x}"))
    # 8. exagerar relevo
    run("hillshade", {"dem": "MDE Santa Rita", "z_factor": 4})
    # 9/20/23. declividade
    s = run("slope_analysis", {"dem": "MDE Santa Rita", "mask_layer": "Talhões", "only_selected": True, "threshold_pct": 8},
            check=lambda d: 7 < d["declividade_media_pct"] < 11 and abs(sum(k["pct"] for k in d["classes"]) - 100) < 1,
            label="slope_analysis (média ~8%, classes somam 100%)")
    if s:
        RESULTS.append(("slope_analysis: área acima de 8% calculada", s["acima_do_limite"]["ha"] > 0, str(s["acima_do_limite"])))
        RESULTS.append(("slope_analysis: área total ~25 ha", 24 < s["area_total_ha"] < 26, str(s["area_total_ha"])))
    # 21. cotas
    run("raster_statistics", {"layer": "MDE Santa Rita", "mask_layer": "Talhões", "only_selected": True},
        check=lambda d: 897 < d["min"] < 905 and 940 < d["max"] < 946, label="raster_statistics (cota mín/máx)")
    # 13. perfil
    run("terrain_profile", {"dem": "MDE Santa Rita", "line_layer": "Perfil"},
        check=lambda d: abs(d["declividade_media_pct"] - 8) < 0.5 and os.path.isfile(d["csv"]) and d["imagem"],
        label="terrain_profile (8% + CSV + gráfico)")
    # 10/11/12. hidrologia
    h = run("hydrology", {"dem": "MDE Santa Rita", "outputs": ["escoamento", "acumulacao", "risco_erosao", "bacia"],
                          "outlet_layer": "Exutório", "resolution_m": 2},
            check=lambda d: d["bacia"]["area_ha"] > 1 and d["linhas_escoamento_km"] > 0.2,
            label="hydrology (escoamento + acúmulo + erosão + bacia)")
    if h:
        risk = QgsProject.instance().mapLayersByName("Risco de erosão (relativo, fator LS)")
        RESULTS.append(("risco de erosão: raster válido e % calculado", bool(risk) and risk[0].isValid()
                        and h["risco_erosao"]["pct_alto_ou_muito_alto"] > 0, str(h.get("risco_erosao"))[:150]))
        RESULTS.append(("bacia: ponto encaixado na grota", abs(h["bacia"]["exutorio"][0] - (X0 + 300)) < 10,
                        str(h["bacia"])))
    # 14. terraços em nível 30 m
    t = run("terrace_lines", {"dem": "MDE Santa Rita", "area_layer": "Talhões", "only_selected": True, "mode": "nivel",
                              "spacing_m": 30}, label="terrace_lines (nível, EH 30 m)",
            check=lambda d: 14 <= d["terracos"] <= 20)
    if t:
        RESULTS.append(("terraços: espaçamento real ~30 m", 24 < t["espacamento_horizontal_real_m"]["medio"] < 36,
                        str(t["espacamento_horizontal_real_m"])))
    # 15. desnível 0,5% para a direita
    d = run("terrace_lines", {"dem": "MDE Santa Rita", "area_layer": "Talhões", "only_selected": True,
                              "mode": "desnivel", "vertical_m": 2.4, "gradient_pct": 0.5, "outlet_side": "direita"},
            label="terrace_lines (desnível 0,5%)", check=lambda d: 0.35 < d["gradiente_real_pct"] < 0.65)
    if d:
        lyr = QgsProject.instance().mapLayersByName(d["camada"])[0]
        f = next(lyr.getFeatures())
        pts = f.geometry().asPolyline()
        # encosta sobe para o norte: olhando morro abaixo (sul), a direita é o OESTE (x menor)
        RESULTS.append(("desnível: água sai pela direita (oeste)", pts[-1].x() < pts[0].x(), f"{pts[0].x():.0f}->{pts[-1].x():.0f}"))
    # 16/17/18. hidráulica
    if t:
        tl = QgsProject.instance().mapLayersByName(t["camada"])[0]
        tl.selectByIds([sorted(tl.allFeatureIds())[3]])
        rep = run("terrace_report", {"terraces_layer": t["camada"], "rain_mm": 80, "cn": 78, "channel_area_m2": 0.8},
                  check=lambda x: x["resumo"]["terra_movimentada_m3"] > 0 and x["rompimento"]["cascata"],
                  label="terrace_report (80 mm, CN 78)")
        if rep:
            q = rep["escoamento_mm"]
            RESULTS.append(("SCS-CN: P=80, CN=78 -> Q≈31,4 mm", 30.5 < q < 32.5, f"Q={q}"))
        run("terrace_report", {"terraces_layer": t["camada"], "rain_mm": 80, "cn": 78}, expect_error=True,
            label="terrace_report sem seção do canal -> pede o dado")
    # 19. área por talhão
    run("measure_layer", {"layer": "Talhões", "per_feature": True, "label_field": "nome"},
        check=lambda d: abs(d["por_feicao"][0]["ha"] - 25) < 0.1, label="measure_layer (ha por talhão)")
    # 22. buffer do córrego
    run("buffer_layer", {"layer": "Córrego", "distance": 30, "output_name": "APP 30 m"})
    # 24. layout A3
    run("export_map", {"output_path": os.path.join(TMP, "mapa_A3.pdf"), "title": "Fazenda Santa Rita", "paper": "A3",
                       "extent_layer": "Talhões"}, check=lambda d: os.path.getsize(d["arquivo"]) > 1000)
    # 27. ferramenta de contorno
    run("search_algorithms", {"query": "ferramenta de contorno"}, check=lambda d: "contour" in d[0]["id"],
        label="search_algorithms ('contorno' -> contour)")

    # desenho no mapa (simula cliques numa tela de mapa sem interface)
    try:
        from qgis.gui import QgsMapCanvas, QgsMapMouseEvent
        from qgis.PyQt.QtCore import QEvent, QPointF, Qt
        from qgis.PyQt.QtGui import QMouseEvent

        from qgis_agent.tools.interacao import _make_capture_tool, store_geometry

        canvas = QgsMapCanvas()
        canvas.resize(400, 400)
        canvas.setDestinationCrs(QgsProject.instance().crs())
        canvas.setExtent(QgsProject.instance().mapLayersByName("MDE Santa Rita")[0].extent())
        tool = _make_capture_tool(canvas, "line")
        got = {}
        tool.finished.connect(lambda pts: got.update(pts=pts))

        def click(x, y, button):
            ev = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(x, y), button, button, Qt.KeyboardModifier.NoModifier)
            tool.canvasReleaseEvent(QgsMapMouseEvent(canvas, ev))

        click(50, 50, Qt.MouseButton.LeftButton)
        click(300, 300, Qt.MouseButton.LeftButton)
        click(300, 300, Qt.MouseButton.RightButton)
        ok = got.get("pts") and len(got["pts"]) == 2
        RESULTS.append(("capture_on_map: desenhar linha (2 cliques + direito)", bool(ok), ""))
        if ok:
            from qgis.core import QgsGeometry as G

            lyr, fid = store_geometry("line", G.fromPolylineXY(got["pts"]), canvas.mapSettings().destinationCrs())
            RESULTS.append(("desenho guardado e selecionado", lyr.selectedFeatureIds() == [fid], lyr.name()))
            run("terrain_profile", {"dem": "MDE Santa Rita", "line_layer": "Agente - linhas"},
                check=lambda d: d["comprimento_m"] > 50, label="perfil na linha desenhada")
    except Exception as e:
        RESULTS.append(("capture_on_map (simulação)", False, str(e)))

    fails = [x for x in RESULTS if not x[1]]
    print()
    for label, ok, note in RESULTS:
        print(f"{'OK   ' if ok else 'FALHA'} {label}" + ("" if ok else f"  -> {note}"))
    print(f"\n{len(RESULTS) - len(fails)}/{len(RESULTS)} verificações OK")
    return len(fails)


try:
    failures = main()
except Exception:
    traceback.print_exc()
    failures = 1
for k in ("output_folder", "data_folders", "dem_url_template"):
    config.set_setting(k, "")
if _app is not None:
    QgsProject.instance().clear()
    sys.exit(1 if failures else 0)
