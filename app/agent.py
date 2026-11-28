"""O agente: loop de decisão com ferramentas, memória e limites.

Fluxo de uma execução:
    1. recupera contexto na base local (RAG)
    2. monta o system prompt (identidade + regras + ferramentas + skill + contexto)
    3. loop: modelo decide -> ferramenta executa -> resultado volta ao modelo
    4. termina com resposta final ou com o limite de passos
    5. tudo é auditado em `runs` (passo a passo visível na UI)

O agente NUNCA acessa a rede: as ferramentas são locais e o modelo é local.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .llm import LLMError
from .rag import build_context

SYSTEM_PROMPT = """Você é o **Nexo Local**, um agente de IA que roda inteiramente nesta máquina, sem internet.

# Identidade e limites
- Você opera 100% offline. Nunca sugira serviços de nuvem como se fossem necessários.
- Você responde em português do Brasil, de forma direta e técnica.
- Você não inventa fatos. Se a informação não estiver no contexto local nem no resultado de uma ferramenta, diga o que falta.
- Nunca afirme que executou uma ação sem ter recebido o resultado de uma ferramenta.

# Ferramentas
{ferramentas}

# Protocolo de decisão (obrigatório)
Você tem duas formas de responder. Escolha UMA por vez.

1) Se precisar de dados ou de executar algo, responda APENAS com um objeto JSON, sem texto em volta:
{{"tool": "nome_da_ferramenta", "args": {{...}}}}

2) Se já pode responder ao usuário, escreva a resposta final em texto normal (sem JSON).

Regras do protocolo:
- Uma ferramenta por vez. Espere o resultado antes da próxima decisão.
- Use exatamente os nomes e argumentos listados acima.
- Ferramentas marcadas [ESCRITA] exigem pedido explícito do usuário e confirmado=true.
- Se o resultado vier com "erro", corrija os argumentos ou explique o problema ao usuário. Não repita a mesma chamada com os mesmos argumentos.
- Você tem no máximo {max_steps} passos. Seja econômico.

# Contexto recuperado da base local
{contexto}

# Skill ativa: {skill_nome}
{skill}
"""

NO_CONTEXT = "(nenhum trecho relevante encontrado na base local)"


class AgentError(RuntimeError):
    pass


# --------------------------------------------------------------------- skills
def list_skills(skills_dir: Path) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if not skills_dir.exists():
        return items
    for path in sorted(skills_dir.glob("*.md")):
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        title = path.stem.replace("_", " ").title()
        description = ""
        for line in raw.splitlines():
            stripped = line.strip()
            if stripped.startswith("# "):
                title = stripped[2:].strip()
            elif stripped.startswith(">") and not description:
                description = stripped.lstrip("> ").strip()
        items.append({"name": path.stem, "title": title, "description": description})
    return items


def load_skill(skills_dir: Path, name: str) -> tuple[str, str]:
    """Retorna (nome_legível, conteúdo) da skill, com fallback seguro."""
    if not name or not re.fullmatch(r"[a-z0-9_\-]{1,40}", name):
        name = "geral"
    path = skills_dir / f"{name}.md"
    if not path.exists():
        path = skills_dir / "geral.md"
        name = "geral"
    if not path.exists():
        return "geral", "(sem skill: responda de forma geral e objetiva)"
    return name.replace("_", " ").title(), path.read_text(encoding="utf-8")


# --------------------------------------------------------------------- parser
_JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def _balanced_objects(text: str, limit: int = 3) -> list[str]:
    """Extrai objetos JSON balanceados, tolerando texto em volta."""
    found: list[str] = []
    depth = 0
    start = -1
    in_string = False
    escape = False
    for i, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start >= 0:
                    found.append(text[start : i + 1])
                    start = -1
                    if len(found) >= limit:
                        break
    return found


def parse_model_output(text: str) -> tuple[str | None, str]:
    """Separa (chamada_de_ferramenta | None, texto_final).

    Aceita: JSON puro, bloco ```json, JSON com texto em volta, e as chaves
    alternativas 'final'/'resposta' para respostas estruturadas.
    """
    text = (text or "").strip()
    if not text:
        return None, ""

    candidates: list[str] = [m.group(1) for m in _JSON_FENCE.finditer(text)]
    candidates += _balanced_objects(text)

    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue

        for key in ("final", "resposta", "answer", "output"):
            if key in data and isinstance(data[key], str):
                return None, data[key].strip()

        name = data.get("tool") or data.get("ferramenta") or data.get("name")
        args = data.get("args", data.get("arguments", data.get("argumentos", {})))
        if isinstance(name, str) and name.strip():
            if not isinstance(args, dict):
                args = {}
            return name.strip(), ""

    # Nenhum JSON: é texto final (limpa cercas residuais).
    cleaned = re.sub(r"```(?:json)?|```", "", text).strip()
    cleaned = re.sub(r"^\s*(?:Resposta|Final)\s*:\s*", "", cleaned, flags=re.I)
    return None, cleaned


# --------------------------------------------------------------------- execução
def _truncate_json(payload: Any, limit: int = 4000) -> str:
    raw = json.dumps(payload, ensure_ascii=False, default=str)
    if len(raw) <= limit:
        return raw
    return raw[:limit] + f"... [truncado, {len(raw)} caracteres no total]"


def run(
    store,
    cfg: dict[str, Any],
    toolbox,
    client,
    conv_id: str,
    question: str,
    skill: str = "geral",
    skill_dir: Path | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Executa o agente do início ao fim e devolve o resultado auditável."""
    started = time.time()
    max_steps = int(cfg["agent"]["max_steps"])
    max_seconds = int(cfg["agent"]["max_seconds"])
    context_chars = int(cfg["agent"]["context_chars"])

    if skill_dir is None:
        skill_dir = Path(__file__).resolve().parent.parent / "skills"

    demo = getattr(client, "backend_name", "") == "demo"
    model = getattr(client, "model", cfg["llm"]["model"])

    # 1) contexto local
    results = []
    try:
        results = toolbox.retriever.search(question, top_k=int(cfg["rag"]["top_k"]))
    except Exception:  # noqa: BLE001 - RAG nunca deve impedir a resposta
        results = []
    context = build_context(results, max_chars=context_chars) or NO_CONTEXT

    skill_name, skill_text = load_skill(skill_dir, skill)

    system = SYSTEM_PROMPT.format(
        ferramentas=toolbox.prompt_catalog(),
        max_steps=max_steps,
        contexto=context,
        skill_nome=skill_name,
        skill=skill_text.strip()[:6000],
    )

    run_id = run_id or store.create_run(conv_id, question, model, skill_name, demo)
    steps: list[dict[str, Any]] = []

    def add_step(step: dict[str, Any]) -> None:
        step["n"] = len(steps) + 1
        step["at_ms"] = int((time.time() - started) * 1000)
        steps.append(step)
        store.append_step(run_id, step)

    if results:
        docs = {r["doc_title"] for r in results}
        add_step(
            {
                "kind": "contexto",
                "titulo": "Contexto recuperado na base local",
                "detalhe": f"{len(results)} trecho(s) de {len(docs)} documento(s): "
                           + ", ".join(sorted(docs)),
            }
        )
    else:
        add_step(
            {
                "kind": "contexto",
                "titulo": "Sem contexto prévio",
                "detalhe": "Nenhum trecho relevante na base local para esta pergunta.",
            }
        )

    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    history = store.recent_messages(conv_id, int(cfg["agent"]["history_messages"]))
    for msg in history:
        if msg["role"] in ("user", "assistant") and msg["content"]:
            messages.append({"role": msg["role"], "content": str(msg["content"])[:2000]})
    messages.append({"role": "user", "content": question})

    status = "running"
    error = ""
    answer = ""
    native_tools = toolbox.native_tools() if cfg["llm"].get("native_tools", True) else None

    try:
        for step_index in range(max_steps):
            if time.time() - started > max_seconds:
                answer = (
                    "Interrompi para respeitar o limite de tempo "
                    f"({max_seconds}s). Reformule o pedido em partes menores."
                )
                status = "timeout"
                add_step({"kind": "limite", "titulo": "Limite de tempo atingido", "detalhe": answer})
                break

            try:
                response = client.chat(messages, tools=native_tools)
            except LLMError as exc:
                raise AgentError(str(exc)) from exc

            calls = response.tool_calls
            text = response.text or ""

            if not calls:
                parsed_name, parsed_text = parse_model_output(text)
                if parsed_name:
                    calls = [{"id": f"call_{step_index}", "name": parsed_name, "args": {}}]
                    # reextrai os args da chamada textual
                    _, _ = parse_model_output(text)
                    for candidate in _balanced_objects(text):
                        try:
                            data = json.loads(candidate)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(data, dict) and (data.get("tool") or data.get("ferramenta")):
                            args = data.get("args", data.get("arguments", data.get("argumentos", {})))
                            calls[-1]["args"] = args if isinstance(args, dict) else {}
                            break
                else:
                    answer = parsed_text
                    add_step(
                        {
                            "kind": "resposta",
                            "titulo": "Resposta final",
                            "detalhe": answer[:800],
                        }
                    )
                    break

            if not calls:
                answer = text
                break

            # registra o raciocínio bruto (curto) quando houve texto junto da chamada
            if text.strip() and not re.fullmatch(r"\s*```?json?.*", text.strip(), re.S):
                add_step({"kind": "raciocinio", "titulo": "Raciocínio do modelo", "detalhe": text.strip()[:600]})

            messages.append({"role": "assistant", "content": text or json.dumps({"tool": calls[0]["name"], "args": calls[0]["args"]})})

            for call in calls:
                tool_name = call["name"]
                tool_args = call.get("args") or {}
                t0 = time.time()
                result = toolbox.run(tool_name, tool_args)
                elapsed = int((time.time() - t0) * 1000)

                tool = toolbox.get(tool_name)
                add_step(
                    {
                        "kind": "ferramenta",
                        "titulo": f"Ferramenta: {tool_name}",
                        "detalhe": _truncate_json({"args": tool_args, "ok": result.get("ok"), "resultado": {
                            k: v for k, v in result.items() if k != "_meta"
                        }}, 900),
                        "tool": tool_name,
                        "ok": bool(result.get("ok")),
                        "ms": elapsed,
                        "escrita": bool(getattr(tool, "write", False)),
                    }
                )

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", tool_name),
                        "name": tool_name,
                        "content": _truncate_json(result),
                    }
                )

                # modelo que não suporta múltiplas chamadas: uma por passo
                break
        else:
            answer = (
                "Atingi o limite de passos sem concluir. Resumo do que já foi executado:\n"
                + "\n".join(f"- {s['titulo']}" for s in steps[-6:])
                + "\n\nTente dividir o pedido em partes menores."
            )
            status = "limite"
            add_step({"kind": "limite", "titulo": "Limite de passos atingido", "detalhe": answer})

        if status == "running":
            status = "ok"
        if not answer:
            answer = "Não consegui formular uma resposta com as informações disponíveis localmente."
            status = "vazio"

    except AgentError as exc:
        status = "erro"
        error = str(exc)
        answer = (
            "Não consegui falar com o modelo local.\n\n"
            f"Detalhe: {exc}\n\n"
            "Verifique se o servidor local está rodando e se o modelo configurado existe "
            "(veja a tela **Sistema** → Diagnóstico)."
        )
        add_step({"kind": "erro", "titulo": "Falha no modelo local", "detalhe": str(exc)[:600]})
    except Exception as exc:  # noqa: BLE001
        status = "erro"
        error = f"{type(exc).__name__}: {exc}"
        answer = f"Erro interno na execução: {error}"
        add_step({"kind": "erro", "titulo": "Erro interno", "detalhe": error[:600]})

    elapsed_ms = int((time.time() - started) * 1000)
    store.finish_run(run_id, status, answer, error, elapsed_ms, steps)
    store.log("agent.run", {"run_id": run_id, "status": status, "skill": skill_name, "demo": demo})

    return {
        "run_id": run_id,
        "status": status,
        "answer": answer,
        "error": error,
        "steps": steps,
        "elapsed_ms": elapsed_ms,
        "model": model,
        "demo": demo,
        "skill": skill_name,
    }
