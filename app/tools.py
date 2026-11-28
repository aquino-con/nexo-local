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
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


def read_pdf_text(path: Path) -> str:
    """Extrai texto de PDF usando `pdftotext` local (sem dependências Python)."""
    exe = shutil.which("pdftotext")
    if not exe:
        raise ValueError(
            "Leitura de PDF requer o utilitário local `pdftotext` (poppler-utils) instalado no sistema."
        )
    try:
        proc = subprocess.run(
            [exe, "-layout", str(path), "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Tempo esgotado ao extrair texto do PDF.") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip()[:200]
        raise ValueError(f"Falha ao ler PDF com pdftotext: {detail or proc.returncode}")
    return proc.stdout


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
        self.register(
            Tool(
                name="conhecimento_listar_docs",
                description="Lista os títulos e metadados dos documentos indexados na base de conhecimento local.",
                params={},
                fn=self._tool_listar_docs,
                category="conhecimento",
                example={},
            )
        )
        self.register(
            Tool(
                name="anotacao_buscar",
                description="Busca anotações salvas por palavra-chave ou etiqueta (tag).",
                params={
                    "consulta": {"type": "string", "description": "Termo de busca"},
                    "limite": {
                        "type": "integer",
                        "description": "Quantidade máxima (1-50)",
                        "required": False,
                        "default": 15,
                    },
                },
                fn=self._tool_buscar_notas,
                category="memoria",
                example={"consulta": "reunião", "limite": 10},
            )
        )
        self.register(
            Tool(
                name="anotacao_apagar",
                description=(
                    "Apaga uma anotação pelo ID. Ferramenta de ESCRITA: "
                    "só use quando o usuário pedir explicitamente para remover a anotação."
                ),
                params={
                    "id": {"type": "string", "description": "ID da anotação (ex.: note_...)"},
                    "confirmado": {
                        "type": "boolean",
                        "description": "true somente após autorização do usuário",
                        "required": False,
                        "default": False,
                    },
                },
                fn=self._tool_apagar_nota,
                category="memoria",
                write=True,
                example={"id": "note_123456", "confirmado": True},
            )
        )
        self.register(
            Tool(
                name="arquivo_buscar",
                description="Busca um termo dentro dos arquivos de texto da pasta 'inbox' e retorna as linhas correspondentes.",
                params={
                    "termo": {"type": "string", "description": "Texto ou palavra-chave a procurar"},
                    "subpasta": {
                        "type": "string",
                        "description": "Subpasta dentro de inbox (opcional)",
                        "required": False,
                        "default": "",
                    },
                },
                fn=self._tool_buscar_arquivos,
                category="arquivos",
                example={"termo": "prazo"},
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

        for key, spec in tool.params.items():
            if spec.get("required", True) and key not in args:
                return {
                    "ok": False,
                    "erro": f"Argumento obrigatório ausente: '{key}'.",
                }
            if key in args and args[key] is not None:
                expected = spec.get("type", "string")
                val = args[key]
                if expected == "string" and not isinstance(val, str):
                    return {"ok": False, "erro": f"Argumento '{key}' deve ser texto (string)."}
                if expected == "boolean" and not isinstance(val, bool):
                    return {"ok": False, "erro": f"Argumento '{key}' deve ser booleano (true/false)."}
                if expected == "integer" and (isinstance(val, bool) or not isinstance(val, int)):
                    try:
                        int(val)
                    except (TypeError, ValueError):
                        return {"ok": False, "erro": f"Argumento '{key}' deve ser inteiro."}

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

    def _tool_listar_docs(self, args: dict[str, Any]) -> dict[str, Any]:
        docs = self.store.list_documents()
        return {"total": len(docs), "documentos": docs}

    def _tool_buscar_notas(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("consulta", "")).strip()
        if not query:
            raise ValueError("Informe o termo de busca em 'consulta'.")
        try:
            limit = max(1, min(50, int(args.get("limite", 15))))
        except (TypeError, ValueError):
            limit = 15
        notes = self.store.search_notes(query, limit)
        return {"total": len(notes), "anotacoes": notes}

    def _tool_apagar_nota(self, args: dict[str, Any]) -> dict[str, Any]:
        if not bool(args.get("confirmado", False)):
            return {
                "apagado": False,
                "erro": "Confirmação ausente. Peça autorização ao usuário e chame novamente com confirmado=true.",
            }
        note_id = str(args.get("id", "")).strip()
        if not note_id:
            raise ValueError("Informe o 'id' da anotação.")
        deleted = self.store.delete_note(note_id)
        if not deleted:
            return {"apagado": False, "erro": f"Anotação '{note_id}' não encontrada."}
        return {"apagado": True, "id": note_id}

    # Caminho confinado: nada fora de inbox/.
    def _safe_inbox_path(self, relative: str) -> Path:
        base = self.paths["inbox"].resolve()
        candidate = (base / relative).resolve() if relative else base
        if candidate != base and base not in candidate.parents:
            raise ValueError("Caminho fora da pasta inbox é proibido.")
        return candidate

    _ALLOWED_EXTS = {".md", ".txt", ".csv", ".json", ".log", ".html", ".htm", ".yaml", ".yml", ".pdf"}

    def _tool_listar_arquivos(self, args: dict[str, Any]) -> dict[str, Any]:
        folder = self._safe_inbox_path(str(args.get("subpasta", "")).strip())
        if not folder.exists():
            return {"existe": False, "arquivos": [], "observacao": "Subpasta inexistente."}
        if not folder.is_dir():
            raise ValueError("O caminho informado não é uma pasta.")

        files = []
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix.lower() in self._ALLOWED_EXTS:
                files.append(
                    {
                        "caminho": str(path.relative_to(self.paths["inbox"].resolve())).replace("\\", "/"),
                        "bytes": path.stat().st_size,
                    }
                )
            if len(files) >= 200:
                break
        return {"existe": True, "pasta": str(folder.name), "total": len(files), "arquivos": files}

    def _tool_buscar_arquivos(self, args: dict[str, Any]) -> dict[str, Any]:
        termo = str(args.get("termo", "")).strip()
        if not termo:
            raise ValueError("Informe o termo de busca em 'termo'.")
        folder = self._safe_inbox_path(str(args.get("subpasta", "")).strip())
        if not folder.exists() or not folder.is_dir():
            return {"total": 0, "ocorrencias": []}

        low_termo = termo.lower()
        hits: list[dict[str, Any]] = []
        inbox_root = self.paths["inbox"].resolve()
        text_exts = self._ALLOWED_EXTS - {".pdf"}

        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in text_exts:
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = str(path.relative_to(inbox_root)).replace("\\", "/")
            for lineno, line in enumerate(content.splitlines(), start=1):
                if low_termo in line.lower():
                    hits.append({"caminho": rel, "linha": lineno, "trecho": line.strip()[:240]})
                    if len(hits) >= 40:
                        return {"total": len(hits), "truncado": True, "ocorrencias": hits}
        return {"total": len(hits), "truncado": False, "ocorrencias": hits}

    def _tool_ler_arquivo(self, args: dict[str, Any]) -> dict[str, Any]:
        relative = str(args.get("caminho", "")).strip()
        if not relative:
            raise ValueError("Informe o caminho do arquivo dentro de inbox/.")
        path = self._safe_inbox_path(relative)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(2, "arquivo inexistente", str(path))
        if path.suffix.lower() not in self._ALLOWED_EXTS:
            raise ValueError(f"Extensão não suportada: {path.suffix}")

        try:
            limit = max(200, min(20000, int(args.get("max_caracteres", 6000))))
        except (TypeError, ValueError):
            limit = 6000

        if path.suffix.lower() == ".pdf":
            raw = read_pdf_text(path)
        else:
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
