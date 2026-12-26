"""Chamada ao modelo numa thread separada (a interface do QGIS não trava).

Só biblioteca padrão (urllib): nada para instalar no Python do QGIS.
Para trocar de provedor (Gemini, Ollama...), reescreva build_body() e o parse da resposta.

Cache de prompt (3 pontos):
  1. fim da lista de tools   2. system prompt   3. último bloco do histórico
O estado do projeto muda a cada passo, então vai DEPOIS do ponto 3, como bloco extra da última
mensagem (não é salvo no histórico). Assim tools + system + histórico continuam vindo do cache.
"""
import json
import time
import urllib.error
import urllib.request

from qgis.PyQt.QtCore import QThread, pyqtSignal

from .. import config

_RETRY_CODES = {408, 429, 500, 502, 503, 504, 529}
_WAIT = [3, 8, 20]
_RUNNING = set()  # mantém a thread viva até terminar (evita crash ao fechar o plugin no meio de uma chamada)


def build_body(system, history, tools, snapshot):
    msgs = list(history)
    last = msgs[-1]
    content = last["content"]
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else [dict(b) for b in content]
    blocks[-1] = dict(blocks[-1], cache_control={"type": "ephemeral"})
    blocks.append({"type": "text", "text": f"<estado_do_projeto>\n{snapshot}\n</estado_do_projeto>"})
    msgs[-1] = {"role": last["role"], "content": blocks}
    return {
        "model": config.model(),
        "max_tokens": config.MAX_TOKENS,
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "messages": msgs,
        "tools": tools,
    }


class LLMWorker(QThread):
    done = pyqtSignal(int, dict)     # geração, resposta
    failed = pyqtSignal(int, str)    # geração, erro
    retrying = pyqtSignal(str)

    def __init__(self, generation, system, history, tools, snapshot):
        super().__init__(None)
        # tudo que depende de QGIS/Qt é lido aqui, na thread principal
        self.generation = generation
        self._key = config.api_key()
        self._body = json.dumps(build_body(system, history, tools, snapshot)).encode("utf-8")
        _RUNNING.add(self)
        self.finished.connect(lambda: _RUNNING.discard(self))

    def _request(self):
        req = urllib.request.Request(
            config.API_URL,
            data=self._body,
            method="POST",
            headers={"content-type": "application/json", "x-api-key": self._key,
                     "anthropic-version": config.API_VERSION},
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def run(self):
        for attempt in range(config.RETRIES + 1):
            if self.isInterruptionRequested():
                return
            try:
                self.done.emit(self.generation, self._request())
                return
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "ignore")[:500]
                if e.code not in _RETRY_CODES or attempt == config.RETRIES:
                    self.failed.emit(self.generation, f"HTTP {e.code}: {detail}")
                    return
                wait = int(e.headers.get("retry-after") or _WAIT[min(attempt, len(_WAIT) - 1)])
                self.retrying.emit(f"API ocupada (HTTP {e.code}), tentando de novo em {wait}s…")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt == config.RETRIES:
                    self.failed.emit(self.generation, f"Falha de rede: {e}")
                    return
                wait = _WAIT[min(attempt, len(_WAIT) - 1)]
                self.retrying.emit(f"Falha de rede, tentando de novo em {wait}s…")
            except Exception as e:
                self.failed.emit(self.generation, str(e))
                return
            for _ in range(wait * 10):  # espera interrompível
                if self.isInterruptionRequested():
                    return
                time.sleep(0.1)
