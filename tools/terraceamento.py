"""Terraceamento (2 tools): locar terraços e checar a hidráulica.

Métodos (todos declarados no resultado, para o técnico conferir):
- Espaçamento: EV = EH × D, com D = declividade média da área (ou EV informado direto).
- Desnível: cada linha parte da curva de nível e desce `gradiente_pct` por metro de comprimento,
  na direção da saída d'água escolhida (direita/esquerda de quem olha morro abaixo).
- Escoamento: método SCS Curve Number. Q = (P - 0,2S)² / (P + 0,8S), S = 25400/CN - 254 (mm).
- Área de contribuição de cada terraço = comprimento × espaçamento médio até o terraço de cima.
- Capacidade (nível) = seção útil do canal × comprimento. Desnível: vazão de pico (método racional,
  C = Q/P do evento) contra a capacidade de Manning do canal triangular.
É estimativa para apoio à decisão: o projeto precisa de responsável técnico.
"""
import math

from qgis.core import (
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from . import raster as R
from .base import qtype, vlayer
from .registry import tool
from .terreno import DEM

TR55 = "Referência TR-55 (lavoura em contorno com terraço, condição boa): solo A 62, B 71, C 78, D 81."


# ------------------------------------------------------------------ geometria
def _densify(geom, step):
    if geom.isMultipart():
        geom = QgsGeometry.fromPolylineXY(max(geom.asMultiPolyline(), key=len))
    length = geom.length()
    n = max(2, int(length / step) + 1)
    pts = []
    for i in range(n):
        p = geom.interpolate(min(length * i / (n - 1), length * (1 - 1e-9)))
        if not p.isNull():
            pts.append(p.asPoint())
    return pts


def _mean_distance(geom_a, geom_b, step=5.0):
    pts = _densify(geom_a, step)
    d = [geom_b.distance(QgsGeometry.fromPointXY(p)) for p in pts]
    return sum(d) / len(d), min(d), max(d)


def _downhill(sampler, x, y):
    g = sampler.gradient(x, y)
    if g is None:
        return None
    n = math.hypot(*g)
    return None if n < 1e-9 else (-g[0] / n, -g[1] / n)


def _orient(points, sampler, side):
    """Ordena os pontos para a linha TERMINAR na saída d'água (lado de quem olha morro abaixo)."""
    mid = points[len(points) // 2]
    d = _downhill(sampler, mid.x(), mid.y()) or (0.0, -1.0)
    right = (d[1], -d[0])
    end = points[-1]
    dot = (end.x() - mid.x()) * right[0] + (end.y() - mid.y()) * right[1]
    want_right = side == "direita"
    if (dot > 0) != want_right:
        points = list(reversed(points))
    return points


def _grade_line(points, sampler, z0, gradient, step):
    """Desloca cada ponto morro abaixo até a cota z0 - gradiente × distância percorrida."""
    out, s, prev = [], 0.0, None
    for p in points:
        if prev is not None:
            s += math.hypot(p.x() - prev.x(), p.y() - prev.y())
        prev = p
        target = z0 - gradient * s
        u = _downhill(sampler, p.x(), p.y())
        z = sampler.z(p.x(), p.y())
        if u is None or z is None:
            continue
        if z <= target:
            out.append(p)
            continue
        lo, hi, t = 0.0, None, 0.0
        while t < 300:
            t += step
            zt = sampler.z(p.x() + u[0] * t, p.y() + u[1] * t)
            if zt is None:
                break
            if zt <= target:
                hi = t
                break
            lo = t
        if hi is None:
            continue
        for _ in range(25):  # bisseção
            m = (lo + hi) / 2
            zm = sampler.z(p.x() + u[0] * m, p.y() + u[1] * m)
            if zm is None:
                break
            if zm > target:
                lo = m
            else:
                hi = m
        t = (lo + hi) / 2
        out.append(QgsPointXY(p.x() + u[0] * t, p.y() + u[1] * t))
    return out


def _real_gradient(geom, sampler, step):
    pts = _densify(geom, step)
    zs = [sampler.z(p.x(), p.y()) for p in pts]
    zs = [z for z in zs if z is not None]
    return (zs[0] - zs[-1]) / geom.length() * 100 if len(zs) > 1 and geom.length() else None


# ------------------------------------------------------------------ locação
@tool(
    "terrace_lines",
    "Loca terraços dentro de uma área/talhão. mode 'nivel' = curvas em nível (retenção); 'desnivel' = linhas com "
    "gradiente (ex.: 0,5%) que levam a água para a saída escolhida. Espaçamento por spacing_m (horizontal, EH; o EV "
    "sai da declividade média) ou vertical_m (EV). Com through_x/through_y gera UMA linha passando pelo ponto.",
    {"dem": DEM,
     "area_layer": {"type": "string", "description": "Polígono do talhão/área"},
     "only_selected": {"type": "boolean", "description": "Só o talhão selecionado"},
     "mode": {"type": "string", "enum": ["nivel", "desnivel"]},
     "spacing_m": {"type": "number", "description": "Espaçamento horizontal entre terraços (EH), em m"},
     "vertical_m": {"type": "number", "description": "Espaçamento vertical (EV), em m (alternativa a spacing_m)"},
     "gradient_pct": {"type": "number", "description": "desnivel: gradiente em % (padrão 0,5)"},
     "outlet_side": {"type": "string", "enum": ["direita", "esquerda"],
                     "description": "desnivel: lado da saída d'água, para quem olha morro ABAIXO"},
     "through_x": {"type": "number"}, "through_y": {"type": "number"},
     "through_crs": {"type": "string", "description": "CRS do ponto (padrão = CRS do MDE)"},
     "min_length_m": {"type": "number", "description": "Descarta trechos menores (padrão 40 m)"},
     "resolution_m": {"type": "number", "description": "Resolução de processamento (padrão 1 m)"},
     "name": {"type": "string"}},
    ["dem", "area_layer", "mode"],
)
def terrace_lines(dem, area_layer, mode, only_selected=False, spacing_m=None, vertical_m=None, gradient_pct=0.5,
                  outlet_side="direita", through_x=None, through_y=None, through_crs="", min_length_m=40,
                  resolution_m=None, name=""):
    if mode not in ("nivel", "desnivel"):
        raise ValueError("mode: 'nivel' ou 'desnivel'.")
    src = R.dem(dem)
    path, res, notes = R.prepare_dem(dem, area_layer, only_selected, resolution_m)
    sampler = R.Sampler(path)
    area_geom = R.mask_geometry(area_layer, only_selected, src.crs())
    single = through_x is not None and through_y is not None
    method = {}

    if single:
        p = QgsPointXY(float(through_x), float(through_y))
        if through_crs and through_crs != src.crs().authid():
            from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform

            p = QgsCoordinateTransform(QgsCoordinateReferenceSystem(through_crs), src.crs(),
                                       QgsProject.instance()).transform(p)
        z = sampler.z(p.x(), p.y())
        if z is None:
            raise ValueError("O ponto está fora do MDE/área.")
        extra, interval = f"-fl {z:.3f}", 1000.0
        method["linha_unica_pela_cota"] = round(z, 2)
    else:
        if not vertical_m and not spacing_m:
            raise ValueError("Informe spacing_m (EH, horizontal) ou vertical_m (EV).")
        if vertical_m:
            ev = float(vertical_m)
            method["EV_m"] = ev
        else:
            slope = R.tmp_path("tif")
            R.run_raw("gdal:slope", {"INPUT": path, "BAND": 1, "AS_PERCENT": True, "SCALE": 1, "OUTPUT": slope})
            vals = R.read_array(slope)
            d = float(sum(vals) / len(vals))
            ev = round(float(spacing_m) * d / 100, 2)
            method.update({"declividade_media_pct": round(d, 2), "EH_m": float(spacing_m),
                           "EV_m": ev, "formula": "EV = EH × D"})
            if ev < 0.1:
                raise ValueError(f"EV calculado = {ev} m (área quase plana, D={d:.1f}%). Informe vertical_m.")
        extra, interval = "", ev

    raw = R.tmp_path("gpkg")
    R.run_raw("gdal:contour", {"INPUT": path, "BAND": 1, "INTERVAL": interval, "FIELD_NAME": "ELEV",
                               "EXTRA": extra, "OUTPUT": raw})
    smooth = R.tmp_path("gpkg")
    R.run_raw("native:smoothgeometry", {"INPUT": raw, "ITERATIONS": 3, "OFFSET": 0.25, "MAX_ANGLE": 180,
                                        "OUTPUT": smooth})
    contours = QgsVectorLayer(smooth, "c", "ogr")

    lines = []
    for f in contours.getFeatures():
        z0 = float(f["ELEV"])
        for part in f.geometry().asGeometryCollection() if f.geometry().isMultipart() else [f.geometry()]:
            g = part.intersection(area_geom.buffer(-res, 4))
            for piece in (g.asGeometryCollection() if g.isMultipart() else [g]):
                if piece.isEmpty() or piece.length() < float(min_length_m):
                    continue
                pts = _orient(piece.asPolyline(), sampler, outlet_side)
                if mode == "desnivel":
                    graded = _grade_line(_densify(QgsGeometry.fromPolylineXY(pts), max(2.0, 2 * res)), sampler,
                                         z0, float(gradient_pct) / 100, max(0.5, res / 2))
                    geom = QgsGeometry.fromPolylineXY(graded) if len(graded) >= 2 else None
                    if geom is None or geom.isEmpty() or geom.length() < float(min_length_m):
                        continue
                    smoothed = geom.smooth(2, 0.25)
                    piece = smoothed if not smoothed.isEmpty() else geom
                else:
                    piece = QgsGeometry.fromPolylineXY(pts)
                lines.append((z0, piece))
    if not lines:
        raise ValueError("Nenhuma linha gerada: área pequena, plana demais ou espaçamento maior que o desnível da área.")
    lines.sort(key=lambda t: -t[0])
    levels = sorted({round(z, 3) for z, _ in lines}, reverse=True)
    level_of = {z: i + 1 for i, z in enumerate(levels)}
    union_of = {lv: QgsGeometry.unaryUnion([g for z, g in lines if round(z, 3) == lv]) for lv in levels}

    fields_def = [("ordem", "integer"), ("trecho", "integer"), ("tipo", "string"), ("cota_inicio", "double"),
                  ("comprimento_m", "double"), ("gradiente_pct", "double"), ("espac_medio_m", "double"),
                  ("espac_min_m", "double"), ("espac_max_m", "double")]
    mem = QgsVectorLayer(f"LineString?crs={src.crs().authid()}", "t", "memory")
    mem.dataProvider().addAttributes([QgsField(n, qtype(t)) for n, t in fields_def])
    mem.updateFields()
    feats, spacings, piece_count = [], [], {}
    for z0, g in lines:
        lv = level_of[round(z0, 3)]
        piece_count[lv] = piece_count.get(lv, 0) + 1
        upper = union_of[levels[lv - 2]] if lv > 1 else None
        sp = _mean_distance(g, upper) if upper is not None else (None, None, None)
        if sp[0] is not None:
            spacings.append(sp[0])
        grad = _real_gradient(g, sampler, max(2.0, res)) if mode == "desnivel" else 0.0
        f = QgsFeature(mem.fields())
        f.setGeometry(g)
        f.setAttributes([lv, piece_count[lv], mode, round(z0, 2), round(g.length(), 1),
                         round(grad, 2) if grad is not None else None,
                         *(round(v, 1) if v is not None else None for v in sp)])
        feats.append(f)
    mem.dataProvider().addFeatures(feats)

    out_path = R.new_path(name or f"terracos_{mode}", "gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, out_path, QgsProject.instance().transformContext(), opts)
    title = name or (f"Terraços em nível (EH {spacing_m:g} m)" if spacing_m and mode == "nivel" else
                     f"Terraços em desnível {gradient_pct:g}%" if mode == "desnivel" else "Terraços em nível")
    lyr = QgsVectorLayer(out_path, title, "ogr")
    from .estilo import _single, set_label

    _single(lyr, stroke="#33a02c" if mode == "nivel" else "#1f78b4", stroke_width=0.7)
    QgsProject.instance().addMapLayer(lyr)
    set_label(lyr.id(), "ordem", size=8)
    if len(lines) > len(levels):
        notes.append("Algumas linhas foram divididas em trechos (grota/divisor no meio): mesmo 'ordem', 'trecho' diferente.")
    total = sum(g.length() for _, g in lines)
    result = {"camada": lyr.name(), "arquivo": out_path, "terracos": len(levels), "trechos": len(lines),
              "comprimento_total_m": round(total, 1),
              "metodo": method, "avisos": notes}
    if spacings:
        result["espacamento_horizontal_real_m"] = {"medio": round(sum(spacings) / len(spacings), 1),
                                                   "min": round(min(spacings), 1), "max": round(max(spacings), 1)}
    if mode == "desnivel":
        grads = [f["gradiente_pct"] for f in lyr.getFeatures() if f["gradiente_pct"] is not None]
        result["gradiente_real_pct"] = round(sum(grads) / len(grads), 2) if grads else None
        result["saida_agua"] = f"lado {outlet_side} (olhando morro abaixo); a linha termina na saída"
    return result


# ------------------------------------------------------------------ hidráulica
def scs_runoff_mm(p_mm, cn):
    s = 25400.0 / cn - 254.0
    ia = 0.2 * s
    return 0.0 if p_mm <= ia else (p_mm - ia) ** 2 / (p_mm - ia + s)


def _manning_triangular(width, depth, slope, n):
    area = width * depth / 2
    perim = 2 * math.hypot(width / 2, depth)
    rh = area / perim
    return area * rh ** (2 / 3) * math.sqrt(slope) / n


@tool(
    "terrace_report",
    "Checa os terraços contra uma chuva: escoamento (SCS-CN) da faixa de cada terraço × capacidade do canal; "
    "simula o ROMPIMENTO de um terraço (o selecionado) e a cascata para os de baixo; calcula comprimento total e "
    "volume de terra movimentada. Se não souber CN ou a seção do canal, PERGUNTE ao usuário. " + TR55,
    {"terraces_layer": {"type": "string", "description": "Camada dos terraços (ex.: gerada por terrace_lines)"},
     "rain_mm": {"type": "number", "description": "Chuva de projeto (mm)"},
     "cn": {"type": "number", "description": "Curve Number (solo + uso)"},
     "channel_area_m2": {"type": "number", "description": "Seção útil do canal (m²) para armazenar água"},
     "channel_width_m": {"type": "number", "description": "Alternativa: largura do canal (m), seção triangular"},
     "channel_depth_m": {"type": "number", "description": "Alternativa: profundidade útil do canal (m)"},
     "cut_section_m2": {"type": "number", "description": "Seção de corte para volume de terra (padrão = seção do canal)"},
     "first_spacing_m": {"type": "number", "description": "Largura de contribuição do 1º terraço (padrão = espaçamento médio)"},
     "intensity_mmh": {"type": "number", "description": "desnível: intensidade de pico (mm/h) para checar vazão"},
     "manning_n": {"type": "number", "description": "Rugosidade do canal (padrão 0,035, canal com vegetação rala)"}},
    ["terraces_layer", "rain_mm", "cn"],
)
def terrace_report(terraces_layer, rain_mm, cn, channel_area_m2=None, channel_width_m=None, channel_depth_m=None,
                   cut_section_m2=None, first_spacing_m=None, intensity_mmh=None, manning_n=0.035):
    lyr = vlayer(terraces_layer)
    if not 30 <= float(cn) <= 100:
        raise ValueError("CN deve estar entre 30 e 100.")
    if channel_area_m2 is None:
        if channel_width_m and channel_depth_m:
            channel_area_m2 = float(channel_width_m) * float(channel_depth_m) / 2
        else:
            raise ValueError("Informe channel_area_m2 ou channel_width_m + channel_depth_m (pergunte ao usuário).")
    a_canal = float(channel_area_m2)
    cut = float(cut_section_m2 or a_canal)
    names = lyr.fields().names()

    def elev(f):
        for k in ("cota_inicio", "ELEV", "cota"):
            if k in names and f[k] is not None:
                return float(f[k])
        return 0.0

    feats = list(lyr.getFeatures())
    if not feats:
        raise ValueError("Camada sem terraços.")
    if "ordem" in names and all(f["ordem"] for f in feats):
        level = {f.id(): int(f["ordem"]) for f in feats}
    else:  # camada desenhada à mão: nível pela cota média
        zs = sorted({round(elev(f), 2) for f in feats}, reverse=True)
        level = {f.id(): zs.index(round(elev(f), 2)) + 1 for f in feats}
    feats.sort(key=lambda f: (level[f.id()], f.id()))
    levels = sorted(set(level.values()))
    union_of = {lv: QgsGeometry.unaryUnion([f.geometry() for f in feats if level[f.id()] == lv]) for lv in levels}
    geoms = [f.geometry() for f in feats]
    spacings = []
    for f in feats:
        i = levels.index(level[f.id()])
        spacings.append(_mean_distance(f.geometry(), union_of[levels[i - 1]])[0] if i > 0 else None)
    known = [x for x in spacings if x]
    default_first = float(first_spacing_m) if first_spacing_m else (sum(known) / len(known) if known else None)
    if default_first is None:
        raise ValueError("Com um terraço só, informe first_spacing_m (largura da faixa que drena para ele).")
    spacings = [x if x is not None else default_first for x in spacings]

    q_mm = scs_runoff_mm(float(rain_mm), float(cn))
    c_runoff = q_mm / float(rain_mm) if rain_mm else 0
    graded = "tipo" in names and any(f["tipo"] == "desnivel" for f in feats)
    rows = []
    for f, g, sp in zip(feats, geoms, spacings):
        length = g.length()
        area = length * sp
        vol = q_mm / 1000 * area
        cap = a_canal * length
        row = {"ordem": level[f.id()], "fid": f.id(), "comprimento_m": round(length, 1), "faixa_m": round(sp, 1),
               "area_contrib_ha": round(area / 1e4, 3), "escoamento_m3": round(vol, 1),
               "capacidade_m3": round(cap, 1), "folga_pct": round(100 * (cap - vol) / cap, 1) if cap else None,
               "aguenta": vol <= cap, "terra_m3": round(cut * length, 1)}
        if graded and intensity_mmh and channel_width_m and channel_depth_m:
            grad = (f["gradiente_pct"] if "gradiente_pct" in names and f["gradiente_pct"] else 0.5) / 100
            q_peak = c_runoff * float(intensity_mmh) / 1000 / 3600 * area
            q_cap = _manning_triangular(float(channel_width_m), float(channel_depth_m), grad, float(manning_n))
            row.update({"vazao_pico_l_s": round(q_peak * 1000, 1), "vazao_canal_l_s": round(q_cap * 1000, 1),
                        "aguenta_vazao": q_peak <= q_cap})
        rows.append(row)

    sel_ids = set(lyr.selectedFeatureIds())
    k = next((i for i, f in enumerate(feats) if f.id() in sel_ids), None)
    if k is None:
        k = min(range(len(rows)), key=lambda i: rows[i]["folga_pct"] if rows[i]["folga_pct"] is not None else 1e9)
        k_reason = "terraço com menor folga (nenhum selecionado)"
    else:
        k_reason = "terraço selecionado"
    released = rows[k]["escoamento_m3"]
    cascade = [{"ordem": rows[k]["ordem"], "fid": rows[k]["fid"], "libera_m3": round(released, 1)}]
    cur = k
    while True:
        below = [j for j in range(len(rows)) if rows[j]["ordem"] == rows[cur]["ordem"] + 1]
        if not below:
            break
        nxt = min(below, key=lambda j: geoms[j].distance(geoms[cur]))  # o trecho logo abaixo
        total_in = rows[nxt]["escoamento_m3"] + released
        holds = total_in <= rows[nxt]["capacidade_m3"]
        cascade.append({"ordem": rows[nxt]["ordem"], "fid": rows[nxt]["fid"], "recebe_m3": round(total_in, 1),
                        "segura": holds})
        if holds:
            released = 0.0
            break
        released, cur = total_in, nxt

    falhas = [r["ordem"] for r in rows if not r["aguenta"]]
    return {
        "chuva_mm": rain_mm, "cn": cn, "escoamento_mm": round(q_mm, 1), "coef_escoamento": round(c_runoff, 2),
        "secao_canal_m2": round(a_canal, 3),
        "resumo": {"terracos": len(levels), "trechos": len(rows), "comprimento_total_m": round(sum(r["comprimento_m"] for r in rows), 1),
                   "terra_movimentada_m3": round(sum(r["terra_m3"] for r in rows), 1),
                   "nao_aguentam": falhas or "todos aguentam"},
        "terracos": rows,
        "rompimento": {"simulado": f"ordem {rows[k]['ordem']} ({k_reason})", "cascata": cascade,
                       "volume_que_chega_na_base_m3": round(released, 1)},
        "premissas": "SCS-CN para o escoamento; área de contribuição = comprimento × espaçamento até o terraço de cima; "
                     "capacidade = seção útil × comprimento (sem infiltração no canal). Estimativa para apoio à "
                     "decisão: o projeto precisa de responsável técnico.",
    }
