"""Client mínim d'Ollama amb sortida estructurada (esquema JSON)."""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


class Ollama:
    def __init__(self, url: str, model: str, num_ctx: int = 16384, timeout: float = 900):
        self.url = url.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx
        self.timeout = timeout

    def available(self) -> tuple[bool, str]:
        try:
            with urllib.request.urlopen(self.url + "/api/tags", timeout=10) as resp:
                tags = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            return False, f"Ollama no respon a {self.url} ({exc})"
        names = {m.get("name") for m in tags.get("models", [])}
        if self.model not in names and f"{self.model}:latest" not in names:
            return False, f"el model {self.model} no està instal·lat (ollama pull {self.model})"
        return True, "ok"

    def structured(self, system: str, user: str, schema: dict) -> dict:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "think": False,
            "format": schema,
            "keep_alive": "15m",
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
        }
        req = urllib.request.Request(self.url + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            raise LLMError(f"Ollama: {exc}") from exc
        content = (data.get("message") or {}).get("content", "")
        if data.get("prompt_eval_count") and data["prompt_eval_count"] >= self.num_ctx:
            log.warning("Ollama: el prompt omple tota la finestra (%s tokens); pot haver-se retallat",
                        data["prompt_eval_count"])
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMError(f"Ollama: resposta no JSON: {content[:200]}") from exc
