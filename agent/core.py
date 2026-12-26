"""Loop do agente: usuário -> modelo (thread) -> tools (thread principal) -> modelo ... -> resposta.

Proteções contra o agente "enlouquecer":
  - limite de passos por pedido (config.MAX_STEPS);
  - a mesma tool com os mesmos argumentos falhando N vezes é bloqueada e o modelo é mandado perguntar;
  - botão Parar: descarta respostas atrasadas (contador de geração);
  - se a API cair no meio do pedido, as ações já executadas FICAM no histórico (o modelo não "esquece"
    que criou uma camada e não a cria de novo).
"""
import json
from collections import Counter

from qgis.PyQt.QtCore import QObject, pyqtSignal

from .. import config
from ..tools import registry
from .llm import LLMWorker
from .prompts import SYSTEM_PROMPT


def _snapshot():
    try:
        from ..tools.base import project_snapshot

        return json.dumps(project_snapshot(), ensure_ascii=False, default=str)
    except Exception as e:
        return json.dumps({"erro_ao_ler_projeto": str(e)})


class Agent(QObject):
    text = pyqtSignal(str)                # resposta do assistente
    tool_called = pyqtSignal(str, str)    # nome, argumentos (json)
    tool_finished = pyqtSignal(str, bool) # nome, ok
    tool_output = pyqtSignal(str)         # resultado (para a interface mostrar imagens etc.)
    status = pyqtSignal(str)              # avisos curtos (retry etc.)
    error = pyqtSignal(str)
    busy_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.history = []
        self._busy = False
        self._generation = 0
        self._worker = None
        self.usage = Counter()  # tokens acumulados (para avaliação de custo)

    # ---------------- API pública ----------------
    def reset(self):
        self.cancel()
        self.history = []

    def cancel(self):
        if not self._busy:
            return
        self._generation += 1  # respostas que ainda chegarem serão ignoradas
        if self._worker is not None:
            self._worker.requestInterruption()
        self._finish_turn()
        self.error.emit("Interrompido. O que já foi executado continua valendo.")

    def send(self, user_text):
        if self._busy:
            return
        if not config.api_key():
            self.error.emit("Sem API key. Clique em ⚙ e informe a chave (ou defina ANTHROPIC_API_KEY).")
            return
        self._close_pending_tools()
        self._checkpoint = len(self.history)
        self._tools_ran = False
        self._steps = 0
        self._failures = Counter()
        if self.history and self.history[-1]["role"] == "user":
            # turno anterior terminou depois de resultados de tools (erro/parada): junta na mesma mensagem
            last = self.history[-1]
            last["content"] = list(last["content"]) + [{"type": "text", "text": user_text}]
        else:
            self.history.append({"role": "user", "content": user_text})
        self._set_busy(True)
        self._call_llm()

    # ---------------- internos ----------------
    def _set_busy(self, value):
        self._busy = value
        self.busy_changed.emit(value)

    def _close_pending_tools(self):
        """A API exige tool_result para todo tool_use. Se um erro inesperado deixou algum sem resposta,
        fecha aqui; sem isso a conversa inteira passa a dar HTTP 400."""
        if not self.history or self.history[-1]["role"] != "assistant":
            return
        ids = [b["id"] for b in self.history[-1]["content"] if isinstance(b, dict) and b.get("type") == "tool_use"]
        if ids:
            self.history.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": i, "is_error": True,
                 "content": "Sem resultado: o pedido foi interrompido. Confira no projeto se esta ação chegou a rodar."}
                for i in ids]})

    def _finish_turn(self):
        """Fecha o pedido. Sem tool executada, desfaz o turno inteiro (o usuário pode reenviar sem duplicar nada)."""
        if not self._tools_ran:
            self.history = self.history[: self._checkpoint]
        self._worker = None
        self._set_busy(False)

    def _call_llm(self):
        self._steps += 1
        if self._steps > config.MAX_STEPS:
            self._finish_turn()
            self.error.emit("Parei: limite de passos atingido. Divida o pedido em partes menores.")
            return
        w = LLMWorker(self._generation, SYSTEM_PROMPT, self.history, registry.schemas(), _snapshot())
        w.done.connect(self._on_response)
        w.failed.connect(self._on_failed)
        w.retrying.connect(self.status.emit)
        self._worker = w
        w.start()

    def _on_failed(self, generation, msg):
        if generation != self._generation or not self._busy:
            return
        self._finish_turn()
        extra = " As ações já executadas neste pedido continuam valendo." if self._tools_ran else ""
        self.error.emit(msg + extra)

    def _run_tool(self, block):
        name, args = block["name"], block.get("input", {})
        key = name + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        self.tool_called.emit(name, json.dumps(args, ensure_ascii=False))
        if self._failures[key] >= config.MAX_SAME_FAILURE:
            out = {"content": f"BLOQUEADO: esta chamada já falhou {self._failures[key]}x com os mesmos argumentos. "
                              "Não repita. Explique o problema ao usuário ou pergunte como seguir.", "is_error": True}
        else:
            try:
                out = registry.execute(name, args)
            except Exception as e:  # nunca deixar o tool_use sem tool_result
                out = {"content": f"Erro: {e}", "is_error": True}
            self._tools_ran = True
            if out["is_error"]:
                self._failures[key] += 1
        self.tool_finished.emit(name, not out["is_error"])
        if not out["is_error"]:
            self.tool_output.emit(out["content"])
        item = {"type": "tool_result", "tool_use_id": block["id"], "content": out["content"]}
        if out["is_error"]:
            item["is_error"] = True
        return item

    def _on_response(self, generation, data):
        if generation != self._generation or not self._busy:
            return
        for k, v in (data.get("usage") or {}).items():
            if isinstance(v, int):
                self.usage[k] += v
        content = []
        for block in data.get("content", []):
            if block.get("type") == "text" and block.get("text", "").strip():
                content.append({"type": "text", "text": block["text"]})
            elif block.get("type") == "tool_use":
                content.append({"type": "tool_use", "id": block["id"], "name": block["name"],
                                "input": block.get("input", {})})
        if not content:
            content = [{"type": "text", "text": "(sem resposta)"}]
        assistant_msg = {"role": "assistant", "content": content}
        self.history.append(assistant_msg)

        # cortada no meio de um tool_use: os argumentos chegaram incompletos, não executa
        cut = content[-1] if data.get("stop_reason") == "max_tokens" and content[-1]["type"] == "tool_use" else None

        results = []
        for block in content:
            if block["type"] == "text":
                self.text.emit(block["text"])
            elif generation != self._generation:  # usuário clicou Parar durante uma confirmação
                results.append({"type": "tool_result", "tool_use_id": block["id"],
                                "content": "Cancelado pelo usuário.", "is_error": True})
            elif block is cut:
                results.append({"type": "tool_result", "tool_use_id": block["id"], "is_error": True,
                                "content": "Sua resposta foi cortada pelo limite de tokens no meio desta chamada e os "
                                           "argumentos chegaram incompletos. Não executei. Refaça com menos por vez "
                                           "(código mais curto ou em partes)."})
            else:
                results.append(self._run_tool(block))

        if results:
            # Parar durante a 1ª tool do pedido desfaz o turno: aí a mensagem do assistente já saiu do histórico
            if self.history and self.history[-1] is assistant_msg:
                self.history.append({"role": "user", "content": results})
            if generation == self._generation:
                self._call_llm()
            return
        if data.get("stop_reason") == "max_tokens":
            self.error.emit("A resposta foi cortada (limite de tokens).")
        self._tools_ran = True  # turno completo: mantém no histórico
        self._finish_turn()
