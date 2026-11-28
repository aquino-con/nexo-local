"""Camada de modelo — SEMPRE local.

Backends suportados (todos em loopback):
  * ollama           -> http://127.0.0.1:11434   (recomendado)
  * openai-compat    -> llama.cpp server (:8080), LM Studio (:1234), vLLM (qualquer porta)
  * demo             -> motor determinístico embutido (roda sem modelo instalado)

Nenhuma URL externa é aceita: `config.assert_loopback` barra qualquer host remoto.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from . import config as config_module


class LLMError(RuntimeError):
    """Erro de comunicação com o modelo local, com dica de correção."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    elapsed_ms: int = 0
    backend: str = ""

    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)


# --------------------------------------------------------------------- HTTP local
def _http_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 10.0) -> Any:
    config_module.assert_loopback(url)
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:600]
        except Exception:  # noqa: BLE001
            pass
        raise LLMError(f"HTTP {exc.code} em {url}: {detail or exc.reason}", status_code=exc.code) from exc
    except urllib.error.URLError as exc:
        raise LLMError(
            f"Não foi possível falar com {url}. O servidor local está rodando? ({exc.reason})"
        ) from exc
    except TimeoutError as exc:
        raise LLMError(f"Tempo esgotado ao chamar {url}.") from exc

    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError(f"Resposta não-JSON de {url}: {raw[:200]}") from exc


# --------------------------------------------------------------------- descoberta
CANDIDATES = [
    ("ollama", "http://127.0.0.1:11434", "tags"),
    ("llama.cpp", "http://127.0.0.1:8080", "models"),
    ("LM Studio", "http://127.0.0.1:1234", "models"),
]


def detect_backends(cfg: dict[str, Any], timeout: float = 1.2) -> list[dict[str, Any]]:
    """Sonda portas locais conhecidas. Nunca sai da máquina."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    for name, base, kind in CANDIDATES:
        key = base
        if key in seen:
            continue
        seen.add(key)
        try:
            if kind == "tags":
                data = _http_json(f"{base}/api/tags", timeout=timeout)
                models = sorted({m.get("name", "") for m in data.get("models", []) if m.get("name")})
            else:
                data = _http_json(f"{base}/v1/models", timeout=timeout)
                models = sorted({m.get("id", "") for m in data.get("data", []) if m.get("id")})
            found.append({"name": name, "base_url": base, "online": True, "models": models})
        except (LLMError, ValueError, KeyError, TypeError):
            continue
    return found


def list_local_models(cfg: dict[str, Any]) -> dict[str, Any]:
    """Modelos disponíveis nos backends encontrados + o backend configurado."""
    found = detect_backends(cfg)
    configured = cfg["llm"]["base_url"]
    if not any(b["base_url"] == configured for b in found):
        try:
            data = _http_json(f"{configured}/v1/models", timeout=1.5)
            models = sorted({m.get("id", "") for m in data.get("data", []) if m.get("id")})
            found.append(
                {"name": "configurado", "base_url": configured, "online": True, "models": models}
            )
        except (LLMError, ValueError, KeyError, TypeError):
            pass
    return {"backends": found, "configured": {"base_url": configured, "model": cfg["llm"]["model"]}}


# --------------------------------------------------------------------- cliente
class LocalLLM:
    """Cliente OpenAI-compatible para servidores locais (Ollama, llama.cpp, LM Studio)."""

    def __init__(self, cfg: dict[str, Any], backend_name: str = "openai-compat") -> None:
        self.cfg = cfg
        self.base_url = str(cfg["llm"]["base_url"]).rstrip("/")
        self.model = str(cfg["llm"]["model"])
        self.backend_name = backend_name
        config_module.assert_loopback(self.base_url)

    # -------------------------------------------------------- requisição
    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        started = time.time()
        use_tools = bool(tools and self.cfg["llm"].get("native_tools", True))
        data = self._request_chat(messages, tools if use_tools else None)

        message = (data.get("choices") or [{}])[0].get("message") or {}
        text = message.get("content") or ""
        tool_calls = _normalize_tool_calls(message.get("tool_calls"))

        return LLMResponse(
            text=text if isinstance(text, str) else json.dumps(text, ensure_ascii=False),
            tool_calls=tool_calls,
            model=data.get("model", self.model),
            elapsed_ms=int((time.time() - started) * 1000),
            backend=self.backend_name,
        )

    def _request_chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> dict[str, Any]:
        try:
            return self._send_chat(messages, tools)
        except LLMError as exc:
            # Se o servidor/modelo recusou o payload de `tools` (HTTP 400/422), tenta sem native_tools.
            if tools and exc.status_code in (400, 422):
                return self._send_chat(messages, None)
            raise

    def _send_chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> dict[str, Any]:
        if self.backend_name == "ollama":
            try:
                return self._chat_ollama_native(messages, tools)
            except LLMError as exc:
                if exc.status_code != 404:
                    raise
                return self._chat_openai_compat(messages, tools)

        try:
            return self._chat_openai_compat(messages, tools)
        except LLMError as exc:
            if exc.status_code == 404:
                return self._chat_ollama_native(messages, tools)
            raise

    def _chat_openai_compat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": float(self.cfg["llm"]["temperature"]),
            "max_tokens": int(self.cfg["llm"]["max_tokens"]),
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return _http_json(
            f"{self.base_url}/v1/chat/completions",
            payload,
            timeout=float(self.cfg["llm"]["timeout_s"]),
        )

    def _chat_ollama_native(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": float(self.cfg["llm"]["temperature"]),
                "num_predict": int(self.cfg["llm"]["max_tokens"]),
                "num_ctx": int(self.cfg["llm"]["num_ctx"]),
            },
        }
        if tools and self.cfg["llm"].get("native_tools", True):
            payload["tools"] = tools

        data = _http_json(
            f"{self.base_url}/api/chat", payload, timeout=float(self.cfg["llm"]["timeout_s"])
        )
        # Converte para o formato OpenAI, que o agente entende.
        message = data.get("message") or {}
        return {
            "model": data.get("model", self.model),
            "choices": [{"message": {"content": message.get("content", ""), "tool_calls": message.get("tool_calls")}}],
        }

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        on_token: Any = None,
    ) -> LLMResponse:
        """Streaming de tokens (Ollama NDJSON ou OpenAI SSE) com fallback para chat()."""
        if not on_token:
            return self.chat(messages, tools)

        started = time.time()
        use_tools = bool(tools and self.cfg["llm"].get("native_tools", True))
        active_tools = tools if use_tools else None

        try:
            if self.backend_name == "ollama":
                text, tool_calls, model_name = self._stream_ollama_native(messages, active_tools, on_token)
            else:
                text, tool_calls, model_name = self._stream_openai_compat(messages, active_tools, on_token)
            return LLMResponse(
                text=text,
                tool_calls=tool_calls,
                model=model_name or self.model,
                elapsed_ms=int((time.time() - started) * 1000),
                backend=self.backend_name,
            )
        except LLMError as exc:
            if active_tools and exc.status_code in (400, 422):
                return self.chat(messages, None)
            if exc.status_code == 404:
                return self.chat(messages, tools)
            raise

    def _stream_ollama_native(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, on_token: Any
    ) -> tuple[str, list[dict[str, Any]], str]:
        url = f"{self.base_url}/api/chat"
        config_module.assert_loopback(url)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": float(self.cfg["llm"]["temperature"]),
                "num_predict": int(self.cfg["llm"]["max_tokens"]),
                "num_ctx": int(self.cfg["llm"]["num_ctx"]),
            },
        }
        if tools:
            payload["tools"] = tools

        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
            method="POST",
        )
        parts: list[str] = []
        raw_calls: list[Any] = []
        model_name = self.model
        try:
            with urllib.request.urlopen(req, timeout=float(self.cfg["llm"]["timeout_s"])) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    model_name = chunk.get("model", model_name)
                    msg = chunk.get("message") or {}
                    delta = msg.get("content") or ""
                    if delta:
                        parts.append(delta)
                        on_token(delta)
                    if msg.get("tool_calls"):
                        raw_calls.extend(msg["tool_calls"])
        except urllib.error.HTTPError as exc:
            raise LLMError(f"HTTP {exc.code} em {url}", status_code=exc.code) from exc
        except urllib.error.URLError as exc:
            raise LLMError(f"Não foi possível falar com {url}. ({exc.reason})") from exc
        except TimeoutError as exc:
            raise LLMError(f"Tempo esgotado ao chamar {url}.") from exc
        return "".join(parts), _normalize_tool_calls(raw_calls), model_name

    def _stream_openai_compat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, on_token: Any
    ) -> tuple[str, list[dict[str, Any]], str]:
        url = f"{self.base_url}/v1/chat/completions"
        config_module.assert_loopback(url)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": float(self.cfg["llm"]["temperature"]),
            "max_tokens": int(self.cfg["llm"]["max_tokens"]),
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method="POST",
        )
        parts: list[str] = []
        call_acc: dict[int, dict[str, Any]] = {}
        model_name = self.model
        try:
            with urllib.request.urlopen(req, timeout=float(self.cfg["llm"]["timeout_s"])) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    model_name = chunk.get("model", model_name)
                    delta = ((chunk.get("choices") or [{}])[0].get("delta")) or {}
                    content = delta.get("content") or ""
                    if content:
                        parts.append(content)
                        on_token(content)
                    for tc in delta.get("tool_calls") or []:
                        idx = int(tc.get("index", 0))
                        entry = call_acc.setdefault(idx, {"id": tc.get("id") or f"call_{idx}", "function": {"name": "", "arguments": ""}})
                        if tc.get("id"):
                            entry["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            entry["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            entry["function"]["arguments"] += fn["arguments"]
        except urllib.error.HTTPError as exc:
            raise LLMError(f"HTTP {exc.code} em {url}", status_code=exc.code) from exc
        except urllib.error.URLError as exc:
            raise LLMError(f"Não foi possível falar com {url}. ({exc.reason})") from exc
        except TimeoutError as exc:
            raise LLMError(f"Tempo esgotado ao chamar {url}.") from exc
        raw_calls = [call_acc[k] for k in sorted(call_acc)]
        return "".join(parts), _normalize_tool_calls(raw_calls), model_name


def _normalize_tool_calls(raw: Any) -> list[dict[str, Any]]:
    """Aceita formato OpenAI e formato Ollama nativo e devolve um padrão único."""
    calls: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return calls

    for item in raw:
        if not isinstance(item, dict):
            continue
        function = item.get("function") if isinstance(item.get("function"), dict) else item
        name = function.get("name") or item.get("name")
        args = function.get("arguments", item.get("arguments", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except json.JSONDecodeError:
                args = {}
        if not isinstance(args, dict):
            args = {}
        if name:
            calls.append({"id": item.get("id") or f"call_{len(calls)}", "name": str(name), "args": args})
    return calls


# --------------------------------------------------------------------- motor demo
_MARKDOWN_NOISE = re.compile(r"(#+|\*\*|`|^\s*>\s?|\|)", re.MULTILINE)


def _clean_excerpt(text: str, limit: int = 300) -> str:
    """Deixa o trecho legível: remove marcação markdown e tabelas, corta em palavra inteira."""
    cleaned = _MARKDOWN_NOISE.sub(" ", text)
    cleaned = re.sub(r"[-—]{2,}", " ", cleaned)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned.rfind(" ", 0, limit)
    return cleaned[: cut if cut > 0 else limit].rstrip(" .,;:-") + "…"


class DemoLLM:
    """Motor determinístico para rodar o agente SEM modelo instalado.

    Não é IA generativa: é um simulador de protocolo que exercita o loop real
    (decisão -> ferramenta -> resultado -> resposta) para validar a arquitetura.
    """

    backend_name = "demo"
    model = "demo-rule-based"

    def __init__(self, cfg: dict[str, Any], store) -> None:
        self.cfg = cfg
        self.store = store

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        started = time.time()
        question = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                question = str(message.get("content", ""))
                break

        tool_messages = [m for m in messages if m.get("role") == "tool"]
        available = {t["function"]["name"] for t in (tools or []) if "function" in t}

        def respond(text: str, calls: list[dict[str, Any]] | None = None) -> LLMResponse:
            return LLMResponse(
                text=text,
                tool_calls=calls or [],
                model=self.model,
                elapsed_ms=int((time.time() - started) * 1000) + 120,
                backend="demo",
            )

        # 2ª volta: já temos resultado de ferramenta -> compõe resposta.
        if tool_messages:
            return respond(self._compose(question, tool_messages[-1]))

        low = question.lower()

        # Escrita explícita
        if any(w in low for w in ("anote", "registre", "salve isso", "lembre")):
            if "anotacao_salvar" in available:
                body = re.sub(r"^(anote|registre|salve isso|lembre)[:,\s]*", "", question, flags=re.I).strip()
                return respond(
                    "",
                    [{
                        "id": "call_demo_note",
                        "name": "anotacao_salvar",
                        "args": {
                            "titulo": (body[:60] or "Anotação rápida"),
                            "texto": body or question,
                            "confirmado": True,
                        },
                    }],
                )

        # Conta simples
        if re.search(r"\d", question) and re.search(r"[+\-*/x×]", question) and "calcular" in available:
            expression = re.sub(r"[^\d\.\+\-\*/x×\(\)\s]", "", question).replace("x", "*").replace("×", "*")
            expression = expression.strip()
            if expression and any(ch.isdigit() for ch in expression):
                return respond("", [{"id": "call_demo_calc", "name": "calcular", "args": {"expressao": expression}}])

        # Conhecimento
        stats = self.store.knowledge_stats()
        if "conhecimento_buscar" in available and stats["docs"] > 0:
            return respond("", [{
                "id": "call_demo_kb",
                "name": "conhecimento_buscar",
                "args": {"consulta": question[:200], "limite": 3},
            }])

        return respond(self._no_model_text(question))

    # -------------------------------------------------------- auxiliares
    def _compose(self, question: str, tool_message: dict[str, Any]) -> str:
        try:
            payload = json.loads(tool_message.get("content") or "{}")
        except json.JSONDecodeError:
            payload = {}

        if not payload.get("ok", False):
            return (
                "[modo demonstração] A ferramenta respondeu com erro: "
                f"{payload.get('erro', 'desconhecido')}\n\n"
                "Sem um modelo local instalado eu não consigo reformular isso em linguagem natural. "
                "Veja docs/INSTALACAO_OFFLINE.md para ativar o modo com IA real."
            )

        if "resultado" in payload:
            return f"[modo demonstração] Resultado do cálculo `{payload.get('expressao', '')}`: **{payload['resultado']}**."

        if payload.get("salvo"):
            return f"[modo demonstração] Anotação gravada no banco local (id `{payload.get('id')}`)."

        if payload.get("trechos"):
            trechos = payload["trechos"]
            parts = [
                f"[modo demonstração] Encontrei {payload.get('total', 0)} trecho(s) relevante(s) "
                "na base local:\n"
            ]
            for index, item in enumerate(trechos, start=1):
                resumo = _clean_excerpt(str(item.get("texto", "")), 300)
                parts.append(f"{index}. **{item.get('documento')}** — {resumo}")
            parts.append(
                "\nCom um modelo local ativo, estes trechos seriam sintetizados em uma resposta "
                "direta, citando o documento de origem."
            )
            return "\n".join(parts)

        return f"[modo demonstração] Ferramenta executada: {json.dumps(payload, ensure_ascii=False)[:600]}"

    def _no_model_text(self, question: str) -> str:
        return (
            "[modo demonstração — nenhum modelo local ativo]\n\n"
            f"Recebi: “{question.strip()[:200]}”\n\n"
            "O agente, o loop de ferramentas, o banco e a busca funcionam, mas a geração de texto "
            "está desligada porque não encontrei um servidor de modelo em 127.0.0.1.\n\n"
            "Para ativar a IA real, instale o Ollama e baixe um modelo (uma vez, com internet):\n"
            "```\nollama pull qwen2.5:3b-instruct\n```\n"
            "Depois reinicie o Nexo Local. Passo a passo completo em docs/INSTALACAO_OFFLINE.md — "
            "inclusive como transferir o modelo por pendrive para uma máquina sem internet."
        )


# --------------------------------------------------------------------- fábrica
def resolve_llm(cfg: dict[str, Any], store) -> tuple[Any, dict[str, Any]]:
    """Escolhe o backend: explícito, autodetectado ou demo."""
    backend = str(cfg["llm"].get("backend", "auto")).lower()
    base_url = str(cfg["llm"]["base_url"]).rstrip("/")
    model = str(cfg["llm"]["model"])

    if backend == "demo":
        return DemoLLM(cfg, store), {
            "backend": "demo", "model": "demo-rule-based", "demo": True,
            "note": "Modo demonstração forçado na configuração.",
        }

    candidates: list[dict[str, Any]] = []
    try:
        candidates = detect_backends(cfg)
    except (LLMError, ValueError):
        candidates = []

    chosen: dict[str, Any] | None = None
    for item in candidates:
        if item["base_url"] == base_url:
            chosen = item
            break
    if chosen is None and candidates:
        chosen = candidates[0]

    if chosen:
        cfg["llm"]["base_url"] = chosen["base_url"]
        note = "Modelo local ativo."
        chat_models = [
            m for m in chosen["models"]
            if not any(tag in m.lower() for tag in ("embed", "bge-", "e5-"))
        ] or chosen["models"]
        if model not in chosen["models"] and chat_models:
            # modelo configurado não existe -> usa o primeiro modelo de chat disponível
            cfg["llm"]["model"] = chat_models[0]
            note = f"Modelo '{model}' não encontrado; usando '{chat_models[0]}'."
        return LocalLLM(cfg, chosen["name"]), {
            "backend": chosen["name"],
            "model": cfg["llm"]["model"],
            "demo": False,
            "models": chosen["models"],
            "note": note,
        }

    return DemoLLM(cfg, store), {
        "backend": "demo",
        "model": "demo-rule-based",
        "demo": True,
        "note": "Nenhum servidor de modelo encontrado em 127.0.0.1. Veja docs/INSTALACAO_OFFLINE.md.",
    }
