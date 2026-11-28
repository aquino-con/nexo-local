"""Ferramentas (tools) do agente — todas locais, sem rede, sem dependências.

Uma ferramenta é uma função determinística que o modelo pode pedir para executar.
A qualidade do agente depende mais do desenho destas funções do que do modelo.

Contrato de cada ferramenta:
    fn(args: dict) -> dict   (sempre JSON-serializável)
    erros viram {"ok": False, "erro": "mensagem legível"} — nunca stack trace.

Para criar uma nova ferramenta: registre em `build_toolbox()` e documente em
docs/FERRAMENTAS.md.
"""

from __future__ import annotations

import ast
import json
import operator
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, dict[str, Any]]
    fn: Callable[[dict[str, Any]], dict[str, Any]]
    category: str = "geral"
    write: bool = False
    example: dict[str, Any] = field(default_factory=dict)

    def schema(self) -> dict[str, Any]:
        properties = {}
        required = []
        for key, spec in self.params.items():
            prop: dict[str, Any] = {
                "type": spec.get("type", "string"),
                "description": spec.get("description", ""),
            }
            if "enum" in spec:
                prop["enum"] = spec["enum"]
            if spec.get("default") is not None:
                prop["default"] = spec["default"]
            properties[key] = prop
            if spec.get("required", True):
                required.append(key)
        return {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }

    def native(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.schema(),
            },
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "write": self.write,
            "params": self.params,
            "schema": self.schema(),
            "example": self.example,
        }


# --------------------------------------------------------------------- cálculo seguro
_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_ALLOWED_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_ALLOWED_FUNCS = {
    "round": (round, 1, 2),
    "abs": (abs, 1, 1),
    "min": (min, 2, 8),
    "max": (max, 2, 8),
    "int": (int, 1, 1),
    "float": (float, 1, 1),
}
MAX_EXPR_LEN = 200


def safe_calc(expression: str) -> float | int:
    """Avalia aritmética sem `eval`, sem imports, sem acesso a atributos."""
    expression = (expression or "").strip()
    # vírgula decimal (12,5) -> ponto, sem quebrar separador de argumentos round(x, 2)
    expression = re.sub(r"(?<=\d),(?=\d)", ".", expression)
    if not expression:
        raise ValueError("Expressão vazia.")
    if len(expression) > MAX_EXPR_LEN:
        raise ValueError(f"Expressão longa demais (máx. {MAX_EXPR_LEN} caracteres).")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Expressão inválida: {exc.msg}") from exc

    def walk(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return node.value
            raise ValueError("Somente números são permitidos.")
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 64 or abs(left) > 1e12):
                raise ValueError("Potência fora do limite permitido.")
            return _ALLOWED_BINOPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARY:
            return _ALLOWED_UNARY[type(node.op)](walk(node.operand))
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
                raise ValueError("Função não permitida.")
            fn, min_args, max_args = _ALLOWED_FUNCS[node.func.id]
            if node.keywords:
                raise ValueError("Argumentos nomeados não são permitidos.")
            args = [walk(arg) for arg in node.args]
            if not min_args <= len(args) <= max_args:
                raise ValueError(
                    f"{node.func.id} espera entre {min_args} e {max_args} argumento(s)."
                )
            return fn(*args)
        raise ValueError("Estrutura não permitida na expressão.")

    result = walk(tree)
    if isinstance(result, complex):
        raise ValueError("Resultado complexo não suportado.")
    return result


# --------------------------------------------------------------------- Toolbox
class Toolbox:
    def __init__(self, cfg: dict[str, Any], store, retriever, paths: dict[str, Path]) -> None:
        self.cfg = cfg
        self.store = store
        self.retriever = retriever
        self.paths = paths
        self._tools: dict[str, Tool] = {}
        self._register_all()

    # ---------------------------------------------------------- registro
    def _register_all(self) -> None:
        self.register(
            Tool(
                name="agora",
                description=(
                    "Retorna data, hora e fuso horário atuais da máquina local. "
                    "Use quando o pedido envolver 'hoje', prazos, datas relativas."
                ),
                params={},
                fn=self._tool_agora,
                category="utilidades",
                example={},
            )
        )
        self.register(
            Tool(
                name="calcular",
                description=(
                    "Calcula uma expressão aritmética exata (+, -, *, /, //, %, **, round, abs, min, max). "
                    "Use para qualquer conta em vez de calcular de cabeça."
                ),
                params={
                    "expressao": {
                        "type": "string",
                        "description": "Expressão matemática, ex.: (1850*12)/100",
                    }
                },
                fn=self._tool_calcular,
                category="utilidades",
                example={"expressao": "(1850*12)/100"},
            )
        )
        self.register(
            Tool(
                name="conhecimento_buscar",
                description=(
                    "Busca trechos na base de conhecimento local (documentos indexados). "
                    "Use sempre que a resposta depender de informação específica da empresa, "
                    "procedimentos, tabelas de preço ou normas."
                ),
                params={
                    "consulta": {"type": "string", "description": "Termos de busca"},
                    "limite": {
                        "type": "integer",
                        "description": "Quantidade de trechos (1-8)",
                        "required": False,
                        "default": 4,
                    },
                },
                fn=self._tool_buscar,
                category="conhecimento",
                example={"consulta": "política de devolução", "limite": 3},
            )
        )
        self.register(
            Tool(
                name="anotacao_salvar",
                description=(
                    "Salva uma anotação permanente no banco local. Ferramenta de ESCRITA: "
                    "só use quando o usuário pedir explicitamente para registrar/lembrar algo, "
                    "e sempre com confirmado=true."
                ),
                params={
                    "titulo": {"type": "string", "description": "Título curto"},
                    "texto": {"type": "string", "description": "Conteúdo da anotação"},
                    "tags": {
                        "type": "string",
                        "description": "Etiquetas separadas por vírgula (opcional)",
                        "required": False,
                        "default": "",
                    },
                    "confirmado": {
                        "type": "boolean",
                        "description": "true somente após o usuário autorizar o registro",
                        "required": False,
                        "default": False,
                    },
                },
                fn=self._tool_salvar_nota,
                category="memoria",
                write=True,
                example={"titulo": "Reunião Cliente X", "texto": "Definido prazo 20/12.", "confirmado": True},
            )
        )
        self.register(
            Tool(
                name="anotacao_listar",
                description="Lista as anotações salvas, mais recentes primeiro.",
                params={
                    "limite": {
                        "type": "integer",
                        "description": "Quantidade (1-50)",
                        "required": False,
                        "default": 10,
                    }
                },
                fn=self._tool_listar_notas,
                category="memoria",
                example={"limite": 5},
            )
        )
        self.register(
            Tool(
                name="arquivo_listar",
                description=(
                    "Lista os arquivos de texto disponíveis na pasta 'inbox' local, "
                    "que podem ser lidos com arquivo_ler."
                ),
                params={
                    "subpasta": {
                        "type": "string",
                        "description": "Subpasta dentro de inbox (opcional)",
                        "required": False,
                        "default": "",
                    }
                },
                fn=self._tool_listar_arquivos,
                category="arquivos",
                example={"subpasta": ""},
            )
        )
        self.register(
            Tool(
                name="arquivo_ler",
                description=(
                    "Lê o conteúdo de um arquivo de texto da pasta 'inbox' (caminho relativo). "
                    "Aceita .md, .txt, .csv, .json, .log e .html."
                ),
                params={
                    "caminho": {"type": "string", "description": "Ex.: relatorios/laudo.txt"},
                    "max_caracteres": {
                        "type": "integer",
                        "description": "Limite de leitura (padrão 6000)",
                        "required": False,
                        "default": 6000,
                    },
                },
                fn=self._tool_ler_arquivo,
                category="arquivos",
                example={"caminho": "exemplo.txt"},
            )
        )
        self.register(
            Tool(
                name="conhecimento_estatisticas",
                description="Mostra quantos documentos/trechos existem na base de conhecimento local.",
                params={},
                fn=self._tool_stats,
                category="conhecimento",
                example={},
            )
        )

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    # ---------------------------------------------------------- API
    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs(self) -> list[dict[str, Any]]:
        return [self._tools[n].as_dict() for n in self.names()]

    def native_tools(self) -> list[dict[str, Any]]:
        return [self._tools[n].native() for n in self.names()]

    def prompt_catalog(self) -> str:
        lines = []
        for name in self.names():
            tool = self._tools[name]
            params = ", ".join(
                f"{key}{'' if spec.get('required', True) else '?'}"
                for key, spec in tool.params.items()
            )
            mark = " [ESCRITA]" if tool.write else ""
            lines.append(f"- {name}({params}){mark}: {tool.description}")
        return "\n".join(lines)

    def run(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Executa uma ferramenta com validação mínima e erro amigável."""
        tool = self._tools.get(name)
        started = time.time()
        if tool is None:
            return {
                "ok": False,
                "erro": f"Ferramenta desconhecida: {name}. Disponíveis: {', '.join(self.names())}",
            }

        args = args or {}
        if not isinstance(args, dict):
            return {"ok": False, "erro": "Argumentos devem ser um objeto JSON."}

        allowed = set(tool.params)
        unknown = set(args) - allowed
        if unknown:
            return {
                "ok": False,
                "erro": f"Argumentos não reconhecidos: {', '.join(sorted(unknown))}. "
                        f"Permitidos: {', '.join(sorted(allowed)) or '(nenhum)'}",
            }

        if tool.write and not self.cfg["agent"].get("allow_write_tools", True):
            return {"ok": False, "erro": "Ferramentas de escrita estão desativadas na configuração."}

        try:
            result = tool.fn(args)
            if not isinstance(result, dict):
                result = {"resultado": result}
            payload = {"ok": True, **result}
        except ValueError as exc:
            payload = {"ok": False, "erro": str(exc)}
        except FileNotFoundError as exc:
            payload = {"ok": False, "erro": f"Arquivo não encontrado: {exc.filename or exc}"}
        except Exception as exc:  # noqa: BLE001 - erro nunca derruba o agente
            payload = {"ok": False, "erro": f"Falha ao executar {name}: {type(exc).__name__}: {exc}"}

        payload["_meta"] = {
            "tool": name,
            "elapsed_ms": int((time.time() - started) * 1000),
        }
        if tool.write:
            self.store.log("tool.write", {"tool": name, "args": args, "ok": payload["ok"]})
        return payload

    # ---------------------------------------------------------- implementações
    def _tool_agora(self, args: dict[str, Any]) -> dict[str, Any]:
        moment = datetime.now().astimezone()
        return {
            "iso": moment.isoformat(timespec="seconds"),
            "data": moment.strftime("%d/%m/%Y"),
            "hora": moment.strftime("%H:%M:%S"),
            "dia_semana": moment.strftime("%A"),
            "fuso": moment.tzname() or "",
            "utc_offset": moment.strftime("%z"),
        }

    def _tool_calcular(self, args: dict[str, Any]) -> dict[str, Any]:
        expression = str(args.get("expressao", ""))
        value = safe_calc(expression)
        if isinstance(value, float):
            value = round(value, 10)
            if value.is_integer():
                value = int(value)
        return {"expressao": expression, "resultado": value}

    def _tool_buscar(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("consulta", "")).strip()
        if not query:
            return {"encontrado": False, "erro": "Consulta vazia.", "trechos": []}
        try:
            limit = int(args.get("limite", self.cfg["rag"]["top_k"]))
        except (TypeError, ValueError):
            limit = int(self.cfg["rag"]["top_k"])
        limit = max(1, min(8, limit))

        results = self.retriever.search(query, top_k=limit)
        if not results:
            return {
                "encontrado": False,
                "trechos": [],
                "observacao": "Nenhum trecho relevante. A base pode estar vazia ou o termo não existe.",
            }
        return {
            "encontrado": True,
            "total": len(results),
            "trechos": [
                {
                    "documento": r["doc_title"],
                    "indice": r["idx"],
                    "score": r["score"],
                    "texto": r["text"][:1200],
                }
                for r in results
            ],
        }

    def _tool_salvar_nota(self, args: dict[str, Any]) -> dict[str, Any]:
        if not bool(args.get("confirmado", False)):
            return {
                "salvo": False,
                "erro": "Confirmação ausente. Peça autorização ao usuário e chame novamente com confirmado=true.",
            }
        title = str(args.get("titulo", "")).strip() or "Anotação"
        body = str(args.get("texto", "")).strip()
        if not body:
            return {"salvo": False, "erro": "Texto da anotação vazio."}
        note = self.store.add_note(title[:120], body, str(args.get("tags", "")))
        return {"salvo": True, "id": note["id"], "titulo": note["title"], "criado_em": note["created_at"]}

    def _tool_listar_notas(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            limit = max(1, min(50, int(args.get("limite", 10))))
        except (TypeError, ValueError):
            limit = 10
        notes = self.store.list_notes(limit)
        return {"total": len(notes), "anotacoes": notes}

    def _tool_stats(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.store.knowledge_stats()

    # Caminho confinado: nada fora de inbox/.
    def _safe_inbox_path(self, relative: str) -> Path:
        base = self.paths["inbox"].resolve()
        candidate = (base / relative).resolve() if relative else base
        if candidate != base and base not in candidate.parents:
            raise ValueError("Caminho fora da pasta inbox é proibido.")
        return candidate

    def _tool_listar_arquivos(self, args: dict[str, Any]) -> dict[str, Any]:
        folder = self._safe_inbox_path(str(args.get("subpasta", "")).strip())
        if not folder.exists():
            return {"existe": False, "arquivos": [], "observacao": "Subpasta inexistente."}
        if not folder.is_dir():
            raise ValueError("O caminho informado não é uma pasta.")

        allowed = {".md", ".txt", ".csv", ".json", ".log", ".html", ".htm", ".yaml", ".yml"}
        files = []
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix.lower() in allowed:
                files.append(
                    {
                        "caminho": str(path.relative_to(self.paths["inbox"].resolve())).replace("\\", "/"),
                        "bytes": path.stat().st_size,
                    }
                )
            if len(files) >= 200:
                break
        return {"existe": True, "pasta": str(folder.name), "total": len(files), "arquivos": files}

    def _tool_ler_arquivo(self, args: dict[str, Any]) -> dict[str, Any]:
        relative = str(args.get("caminho", "")).strip()
        if not relative:
            raise ValueError("Informe o caminho do arquivo dentro de inbox/.")
        path = self._safe_inbox_path(relative)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(2, "arquivo inexistente", str(path))
        if path.suffix.lower() not in {".md", ".txt", ".csv", ".json", ".log", ".html", ".htm", ".yaml", ".yml"}:
            raise ValueError(f"Extensão não suportada: {path.suffix}")

        try:
            limit = max(200, min(20000, int(args.get("max_caracteres", 6000))))
        except (TypeError, ValueError):
            limit = 6000

        raw = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix.lower() in {".html", ".htm"}:
            raw = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.S | re.I)
            raw = re.sub(r"<[^>]+>", " ", raw)
            raw = re.sub(r"[ \t]{2,}", " ", raw)
        text = raw[:limit]
        return {
            "caminho": relative,
            "caracteres": len(raw),
            "truncado": len(raw) > limit,
            "conteudo": text,
        }


def build_toolbox(cfg: dict[str, Any], store, retriever, paths: dict[str, Path]) -> Toolbox:
    return Toolbox(cfg, store, retriever, paths)


def tools_to_json(toolbox: Toolbox) -> str:
    return json.dumps(toolbox.specs(), ensure_ascii=False, indent=2)
