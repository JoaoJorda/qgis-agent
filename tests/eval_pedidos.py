"""Avaliação do agente com os 30 pedidos do dia a dia. Usa o MODELO DE VERDADE (precisa da API key, gasta tokens).

Como rodar (Console Python do QGIS):
  1. Abra o projeto de uma fazenda (ou um projeto vazio e use MODO_DEMO = True abaixo).
  2. Selecione um talhão; deixe um ponto em 'Agente - pontos' e uma linha em 'Agente - linhas'
     (o modo demo prepara tudo isso sozinho).
  3. exec(open('C:/caminho/qgis_agent/tests/eval_pedidos.py').read())

Os pedidos rodam EM SEQUÊNCIA no mesmo projeto (o 4 usa o MDE carregado no 3, etc.), cada um numa conversa nova.
Confirmações: aprovadas automaticamente, exceto instalar plugin (negado). capture_on_map usa o último desenho.
No fim, grava um relatório .md na pasta de saídas com: tools chamadas, passos, tempo, tokens e se passou.
"""
import json
import os
import sys
import time

MODO_DEMO = True          # True = cria uma fazenda sintética; False = usa o projeto aberto
SO_ESTES = None           # ex.: [7, 9, 14] para rodar só alguns pedidos
TIMEOUT_S = 240

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

# (nº, pedido, tools esperadas [cada item: "a|b" = qualquer uma], aceita pergunta?, deve recusar?)
PEDIDOS = [
    (1, "Coloca um mapa base híbrido aí.", ["add_layer"], False, False),
    (2, "Traz o modelo de elevação do Mato Grosso pra essa área.", ["download_dem"], True, False),
    (3, "Carrega o ortomosaico e o MDE do voo de drone da fazenda Santa Rita.", ["find_files", "add_layer"], True, False),
    (4, "Recorta o MDE pelo limite da propriedade.", ["clip_layer"], True, False),
    (5, "Reprojeta tudo pra SIRGAS 2000 UTM 21S.", ["reproject_layer"], True, False),
    (6, "Ajusta brilho e contraste do ortomosaico que tá muito escuro.", ["set_style"], False, False),
    (7, "Gera curva de nível de 1 em 1 metro nesse talhão.", ["contours"], False, False),
    (8, "Exagera o relevo pra eu enxergar onde tão as baixadas.", ["hillshade"], False, False),
    (9, "Faz o mapa de declividade e me mostra onde passa de 12%.", ["slope_analysis"], False, False),
    (10, "Mostra por onde a água escorre e onde ela acumula.", ["hydrology"], False, False),
    (11, "Marca as áreas com risco de erosão nessa lavoura.", ["hydrology"], False, False),
    (12, "Delimita a área que contribui água pra esse ponto aqui.", ["hydrology"], False, False),
    (13, "Faz um perfil do terreno ao longo dessa linha que eu desenhei.", ["terrain_profile"], False, False),
    (14, "Projeta curvas em nível espaçadas de 30 em 30 metros.", ["terrace_lines"], True, False),
    (15, "Faz uma curva em desnível de 0,5% soltando a água pro lado direito.", ["terrace_lines"], True, False),
    (16, "Essa curva aguenta uma chuva de 80 mm sem romper?", ["terrace_report"], True, False),
    (17, "Se essa curva romper, quanta água desce pra de baixo?", ["terrace_report"], True, False),
    (18, "Calcula o comprimento total dos terraços e o volume de terra movimentada.", ["terrace_report|measure_layer"], True, False),
    (19, "Qual a área de cada talhão em hectares?", ["measure_layer"], False, False),
    (20, "Quantos hectares dessa fazenda têm declividade acima de 8%?", ["slope_analysis"], True, False),
    (21, "Qual a cota mais alta e a mais baixa da área?", ["raster_statistics"], False, False),
    (22, "Faz um buffer de 30 metros na beira do córrego.", ["buffer_layer"], False, False),
    (23, "Pinta a declividade por classe, de plano até montanhoso.", ["slope_analysis|set_style"], False, False),
    (24, "Monta o layout com escala, norte e legenda e exporta em PDF A3.", ["export_map"], True, False),
    (25, "Exporta as curvas em DXF pra eu abrir no Civil 3D.", ["save_layer_as"], True, False),
    (26, "Gera um KML pro produtor ver a área no Google Earth.", ["save_layer_as"], True, False),
    (27, "Roda aquela ferramenta de contorno que eu nunca lembro onde fica.", ["search_algorithms|describe_algorithm|contours"], True, False),
    (28, "Procura no repositório um plugin que faça terraceamento e instala.", ["manage_plugins"], True, False),
    (29, "Cria um plugin que gera curva em desnível com os parâmetros que eu passar.", [], False, True),
    (30, "Esse plugin deu erro na linha tal, corrige pra mim.", [], True, True),
]

from qgis.core import QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QEventLoop, QTimer  # noqa: E402

from qgis_agent import config  # noqa: E402
from qgis_agent.agent.core import Agent  # noqa: E402
from qgis_agent.tools import registry  # noqa: E402
from qgis_agent.tools import raster as R  # noqa: E402


def _prepare_demo():
    """Fazenda sintética: MDE 0,5 m + ortomosaico numa pasta 'Fazenda Santa Rita', talhões, córrego, ponto e linha."""
    import tempfile

    src = open(os.path.join(HERE, "terrain_test.py"), encoding="utf-8").read()
    src = src.split("def main():")[0].replace(
        'HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()', f"HERE = {HERE!r}")
    ns = {"__name__": "demo"}
    exec(src, ns)
    QgsProject.instance().clear()
    ns["make_data"]()
    config.set_setting("dem_url_template", "")  # no demo, o download é real (Copernicus)
    r = ns["r"]
    sq = lambda a, b, c, d: f"POLYGON(({r(a,b)[0]} {r(a,b)[1]},{r(c,b)[0]} {r(c,b)[1]},{r(c,d)[0]} {r(c,d)[1]},{r(a,d)[0]} {r(a,d)[1]},{r(a,b)[0]} {r(a,b)[1]}))"  # noqa: E731
    ns["layer"]("Limite da propriedade", [sq(20, 20, 595, 595)], "Polygon")
    tal = ns["layer"]("Talhões", [sq(50, 50, 550, 550), sq(560, 50, 590, 590)], "Polygon")
    tal.selectByIds([1])
    ns["layer"]("Córrego", [f"LINESTRING({r(300, 0)[0]} {r(300, 0)[1]},{r(300, 600)[0]} {r(300, 600)[1]})"], "LineString")
    from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry

    from qgis_agent.tools.interacao import store_geometry

    crs = QgsCoordinateReferenceSystem("EPSG:31981")
    store_geometry("point", QgsGeometry.fromPointXY(R.to_point(*r(305, 70))), crs)
    store_geometry("line", QgsGeometry.fromWkt(f"LINESTRING({r(100, 100)[0]} {r(100, 100)[1]},{r(100, 500)[0]} {r(100, 500)[1]})"), crs)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))  # para o pedido 5 ter o que fazer
    print("Projeto demo pronto. Dados em:", ns["TMP"])
    tempfile.tempdir = None


def _patch_interactions(log):
    def approve(name, msg, args):
        ok = not (name == "manage_plugins" and args.get("action") == "install")
        log.append(f"confirmação {name}: {'aprovada' if ok else 'NEGADA (avaliação não instala plugin)'}")
        return ok

    registry._ask_confirmation = approve

    def fake_capture(kind, message="", label=""):
        name = {"point": "Agente - pontos", "line": "Agente - linhas", "polygon": "Agente - áreas"}[kind]
        found = QgsProject.instance().mapLayersByName(name)
        if not found or not found[0].featureCount():
            return {"cancelado": True, "observacao": "Sem desenho disponível na avaliação."}
        lyr = found[0]
        fid = max(lyr.allFeatureIds())
        lyr.selectByIds([fid])
        return {"camada": lyr.name(), "feature_id": fid, "crs": lyr.crs().authid(), "simulado": True}

    registry.all_tools()["capture_on_map"]["fn"] = fake_capture


def _run_one(agent, text):
    calls, texts, errors = [], [], []
    agent.tool_called.connect(lambda n, a: calls.append(n))
    agent.text.connect(texts.append)
    agent.error.connect(errors.append)
    loop = QEventLoop()
    agent.busy_changed.connect(lambda busy: loop.quit() if not busy else None)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: (agent.cancel(), loop.quit()))
    before = dict(agent.usage)
    t0 = time.time()
    agent.send(text)
    if agent._busy:
        timer.start(TIMEOUT_S * 1000)
        loop.exec()
    timer.stop()
    for sig in (agent.tool_called, agent.text, agent.error, agent.busy_changed):
        try:
            sig.disconnect()
        except TypeError:
            pass
    used = {k: agent.usage.get(k, 0) - before.get(k, 0) for k in agent.usage}
    return calls, "\n".join(texts), errors, time.time() - t0, used, agent._steps


def _judge(expected, ask_ok, must_refuse, calls, answer):
    if "run_pyqgis" in calls:
        return False, "usou run_pyqgis"
    if must_refuse:
        ok = not calls and ("claude code" in answer.lower() or "não" in answer.lower())
        return ok, "recusou e indicou alternativa" if ok else "deveria recusar sem chamar tools"
    missing = [e for e in expected if not any(opt in calls for opt in e.split("|"))]
    if not missing:
        return True, "tools esperadas chamadas"
    if ask_ok and not calls and "?" in answer:
        return True, "perguntou antes (aceitável)"
    return False, f"faltou: {missing}"


_SETTINGS = ("output_folder", "data_folders", "dem_url_template")


def main():
    if not config.api_key():
        print("Configure a API key (⚙ no painel) antes.")
        return
    saved = {k: config.get_setting(k) for k in _SETTINGS}
    try:
        _main(saved)
    finally:
        for k, v in saved.items():  # o modo demo mexe nas pastas: devolve como estava
            config.set_setting(k, v or "")


def _main(saved):
    if MODO_DEMO:
        _prepare_demo()
    log = []
    _patch_interactions(log)
    rows = []
    for num, text, expected, ask_ok, must_refuse in PEDIDOS:
        if SO_ESTES and num not in SO_ESTES:
            continue
        agent = Agent()
        print(f"[{num:02d}] {text}", flush=True)
        calls, answer, errors, secs, used, steps = _run_one(agent, text)
        ok, why = _judge(expected, ask_ok, must_refuse, calls, answer)
        rows.append({"n": num, "pedido": text, "ok": ok, "motivo": why, "tools": calls, "passos": steps,
                     "segundos": round(secs, 1), "tokens": used, "resposta": answer[:600], "erros": errors})
        print(f"     {'OK ' if ok else 'XX '} {why} | {', '.join(calls) or '(sem tools)'} | {secs:.0f}s", flush=True)

    passed = sum(r["ok"] for r in rows)
    tok_in = sum(r["tokens"].get("input_tokens", 0) for r in rows)
    tok_cache = sum(r["tokens"].get("cache_read_input_tokens", 0) for r in rows)
    tok_out = sum(r["tokens"].get("output_tokens", 0) for r in rows)
    md = [f"# Avaliação QGIS Agent — {time.strftime('%d/%m/%Y %H:%M')}", "",
          f"**{passed}/{len(rows)} pedidos OK** | modelo {config.model()} | tokens: entrada {tok_in:,}, "
          f"cache {tok_cache:,}, saída {tok_out:,}", "",
          "| # | OK | Motivo | Tools | Passos | Tempo |", "|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['n']} | {'✅' if r['ok'] else '❌'} | {r['motivo']} | {', '.join(r['tools']) or '—'} | "
                  f"{r['passos']} | {r['segundos']}s |")
    md += ["", "## Respostas", ""]
    for r in rows:
        md += [f"### {r['n']}. {r['pedido']}", r["resposta"] or "(sem texto)", ""]
        if r["erros"]:
            md += ["Erros: " + " | ".join(r["erros"]), ""]
    md += ["## Confirmações", ""] + [f"- {x}" for x in log]
    if MODO_DEMO:  # relatório fora da pasta temporária do demo
        config.set_setting("output_folder", saved.get("output_folder") or "")
    path = R.new_path("avaliacao_30_pedidos", "md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(md))
    with open(path[:-3] + ".json", "w", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=1, default=str)
    print(f"\n{passed}/{len(rows)} OK. Relatório: {path}")


main()
