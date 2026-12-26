"""Testa o loop do agente com um modelo SIMULADO (não chama a API, não gasta nada).

    QT_QPA_PLATFORM=offscreen python3 qgis_agent/tests/agent_loop_test.py

Cobre: histórico válido para a API, detector de repetição, queda da API depois de uma tool,
queda antes de qualquer tool, botão Parar, cache/estado do projeto no corpo da requisição,
exceção dentro da tool, resposta cortada por max_tokens e reparo de tool_use órfão.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("ANTHROPIC_API_KEY", "teste")

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402

QgsApplication.setPrefixPath("/usr", True)
app = QgsApplication([], False)
app.initQgis()

from qgis_agent.agent import core  # noqa: E402
from qgis_agent.agent.llm import build_body  # noqa: E402
from qgis_agent.tools import registry  # noqa: E402

SCRIPT = []   # respostas que o "modelo" vai dar, em ordem (dict = resposta, str = erro de API)
SENT = []     # corpos que o agente enviou


class FakeWorker:
    def __init__(self, generation, system, history, tools, snapshot):
        from qgis.PyQt.QtCore import QObject, pyqtSignal

        class _S(QObject):
            done = pyqtSignal(int, dict)
            failed = pyqtSignal(int, str)
            retrying = pyqtSignal(str)

        self._s = _S()
        self.done, self.failed, self.retrying = self._s.done, self._s.failed, self._s.retrying
        self.generation = generation
        SENT.append(build_body(system, history, tools, snapshot))

    def requestInterruption(self):
        pass

    def start(self):
        if not SCRIPT:
            return  # "pendurado": simula chamada em andamento
        nxt = SCRIPT.pop(0)
        if isinstance(nxt, str):
            self.failed.emit(self.generation, nxt)
        else:
            self.done.emit(self.generation, nxt)


core.LLMWorker = FakeWorker


def tool_use(i, name, args):
    return {"type": "tool_use", "id": f"tu_{i}", "name": name, "input": args}


def reply(*blocks, stop="tool_use"):
    return {"content": list(blocks), "stop_reason": stop}


def text(t):
    return reply({"type": "text", "text": t}, stop="end_turn")


def valid_history(h):
    """Regras da API: começa com user, alterna papéis, todo tool_use tem tool_result logo em seguida."""
    if not h or h[0]["role"] != "user":
        return False
    for a, b in zip(h, h[1:]):
        if a["role"] == b["role"]:
            return False
        if a["role"] == "assistant":
            uses = {c["id"] for c in a["content"] if c["type"] == "tool_use"}
            results = {c["tool_use_id"] for c in b["content"] if isinstance(b["content"], list)
                       and c.get("type") == "tool_result"}
            if uses != results:
                return False
    return True


results = []


def check(label, cond):
    results.append((label, bool(cond)))


QgsProject.instance().addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326&field=nome:string", "escolas", "memory"))
agent = core.Agent()
errors = []
agent.error.connect(errors.append)

# 1) fluxo normal: tool -> resposta
SCRIPT[:] = [reply(tool_use(1, "list_layers", {})), text("Você tem 1 camada.")]
agent.send("quais camadas eu tenho?")
check("fluxo normal termina e libera o agente", not agent._busy)
check("histórico válido para a API", valid_history(agent.history))
body = SENT[-1]
check("cache: última tool marcada", "cache_control" in body["tools"][-1])
check("cache: system marcado", "cache_control" in body["system"][0])
check("estado do projeto vai no fim da última mensagem", "estado_do_projeto" in body["messages"][-1]["content"][-1]["text"])
check("estado do projeto NÃO fica salvo no histórico", "estado_do_projeto" not in str(agent.history))

# 2) detector de repetição: mesma chamada falhando
bad = {"layer": "nao_existe"}
SCRIPT[:] = [reply(tool_use(10 + i, "get_layer_info", bad)) for i in range(3)] + [text("Não achei a camada.")]
agent.send("info da camada nao_existe")
last_results = [c for m in agent.history if m["role"] == "user" and isinstance(m["content"], list)
                for c in m["content"] if c.get("type") == "tool_result"]
check("3ª repetição da mesma falha é BLOQUEADA", "BLOQUEADO" in last_results[-1]["content"])
check("histórico válido após repetição", valid_history(agent.history))

# 3) API cai DEPOIS de executar uma tool: histórico mantém a ação
n_before = len(QgsProject.instance().mapLayers())
SCRIPT[:] = [reply(tool_use(20, "add_layer", {"path": "osm"})), "HTTP 529: overloaded"]
agent.send("coloca o mapa base")
check("camada criada antes da queda", len(QgsProject.instance().mapLayers()) == n_before + 1)
check("queda avisa que a ação continua valendo", "continuam valendo" in errors[-1])
check("histórico guarda a ação executada", "add_layer" in str(agent.history[-2]))
SCRIPT[:] = [text("Ok, o mapa base já está no projeto.")]
agent.send("e aí, deu certo?")
check("próxima mensagem se junta ao turno anterior (sem 2 'user' seguidos)", valid_history(agent.history))

# 4) API cai ANTES de qualquer tool: o turno é desfeito
size = len(agent.history)
SCRIPT[:] = ["HTTP 500: erro"]
agent.send("faz um buffer")
check("queda sem tool desfaz o turno", len(agent.history) == size)

# 5) botão Parar com chamada em andamento
SCRIPT[:] = []
agent.send("pedido demorado")
check("agente ocupado durante a chamada", agent._busy)
agent.cancel()
check("Parar libera o agente", not agent._busy)
check("Parar desfaz turno sem tool", len(agent.history) == size)
stale = agent._generation - 1
agent._busy = True
agent._on_response(stale, text("resposta atrasada"))
check("resposta atrasada é ignorada", len(agent.history) == size)
agent._busy = False

# 6) interface do chat
from qgis_agent.ui.chat_dock import ChatDock  # noqa: E402


class _Iface:
    def mainWindow(self):
        return None


dock = ChatDock(_Iface())
dock._on_text("**Pronto.** Criei 2 camadas:\n\n- raio_300m\n- escolas_utm")
html = dock.view.toHtml()
check("chat renderiza markdown (negrito/lista)", "font-weight" in html and "raio_300m" in html)
check("chat carrega as 41 tools", len(registry.all_tools()) == 41)


# tools de teste (removidas no fim para não contar nas 41)
@registry.tool("_quebra", "teste", {})
def _quebra():
    valor = None
    return valor["x"]  # TypeError comum, sem a palavra "argument"


@registry.tool("_para", "teste", {})
def _para():
    agent.cancel()  # simula clicar Parar enquanto a tool espera (ex.: capture_on_map)
    return "ok"


# 7) exceção dentro da tool não pode deixar tool_use sem tool_result (HTTP 400 em toda mensagem seguinte)
SCRIPT[:] = [reply(tool_use(70, "_quebra", {})), text("Deu erro.")]
agent.send("roda a tool que quebra")
check("TypeError dentro da tool vira tool_result de erro", "not subscriptable" in str(agent.history))
check("agente não trava depois da exceção", not agent._busy and valid_history(agent.history))
SCRIPT[:] = [reply(tool_use(71, "list_layers", {"camada": "x"})), text("ok")]
agent.send("lista com argumento errado")
check("argumento inválido continua sendo avisado", "Argumentos inválidos" in str(agent.history))

# 8) resposta cortada por max_tokens no meio de um tool_use
SCRIPT[:] = [reply(tool_use(72, "run_pyqgis", {}), stop="max_tokens"), text("Vou dividir em partes.")]
agent.send("faz tudo de uma vez")
check("tool_use cortado não executa e avisa o modelo", "cortada pelo limite" in str(agent.history))
check("histórico válido após corte", valid_history(agent.history))

# 9) histórico que já ficou com tool_use órfão é reparado no próximo envio
agent.history += [{"role": "user", "content": "pedido antigo"},
                  {"role": "assistant", "content": [tool_use(73, "list_layers", {})]}]
SCRIPT[:] = [text("Oi!")]
agent.send("oi?")
check("tool_use órfão é fechado antes de enviar", valid_history(agent.history))

# 10) Parar durante a 1ª tool do pedido: turno desfeito sem tool_result solto
size = len(agent.history)
SCRIPT[:] = [reply(tool_use(74, "_para", {}))]
agent.send("clica no mapa")
check("Parar durante a 1ª tool deixa histórico válido", valid_history(agent.history) and len(agent.history) == size)

registry.all_tools().pop("_quebra")
registry.all_tools().pop("_para")

fails = [r for r in results if not r[1]]
for label, ok in results:
    print(("OK    " if ok else "FALHA ") + label)
print(f"\n{len(results) - len(fails)}/{len(results)} verificações OK")
app.exitQgis()
sys.exit(1 if fails else 0)
