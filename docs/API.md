# API HTTP

Base: `http://127.0.0.1:8765` — apenas loopback. Todas as respostas são JSON
(`Content-Type: application/json; charset=utf-8`), exceto `/` e estáticos.

Formato de sucesso: `{"ok": true, ...}`
Formato de erro: `{"ok": false, "erro": "mensagem legível"}`

| Código | Quando |
|---|---|
| 200 | leitura/execução com sucesso |
| 201 | recurso criado (conversa, documento) |
| 202 | execução do agente iniciada (`/api/chat`) |
| 400 | entrada inválida (validação, JSON, faixa de valor) |
| 404 | rota ou recurso inexistente |
| 413 | corpo acima de 8 MB |
| 500 | falha interna (registrada em `audit`) |

---

## Sistema

### `GET /api/health`

```json
{
  "ok": true,
  "app": "Nexo Local",
  "version": "0.1.0",
  "offline": true,
  "demo": true,
  "backend": "demo",
  "model": "demo-rule-based",
  "note": "Nenhum servidor de modelo encontrado em 127.0.0.1...",
  "knowledge": {"docs": 2, "chunks": 4, "chars": 3007},
  "config": {"host": "127.0.0.1", "port": 8765, "base_url": "http://127.0.0.1:11434"}
}
```

### `GET /api/config` · `PUT /api/config`

`PUT` recebe `{"config": {...}}` com apenas as seções `app`, `llm`, `agent`, `rag`.
Campos fora do padrão ou URL remota retornam 400. A configuração é gravada em `config.json`.

| Campo | Regra |
|---|---|
| `app.port` | 1024–65535 |
| `app.host` | `127.0.0.1` ou `localhost` |
| `llm.backend` | `auto` · `ollama` · `openai-compat` · `demo` |
| `llm.base_url` | **somente loopback** |
| `llm.temperature` | 0.0–2.0 |
| `llm.max_tokens` | 64–8192 |
| `llm.timeout_s` | 5–900 |
| `agent.max_steps` | 1–20 |
| `agent.max_seconds` | 10–1800 |
| `rag.top_k` | 1–10 |
| `rag.chunk_chars` | 200–4000 |

### `GET /api/models` · `POST /api/models/detect`

`detect` reinicia o cliente e devolve o modelo ativo:

```json
{"ok": true, "ativo": {"backend": "ollama", "model": "qwen2.5:3b-instruct", "demo": false},
 "backends": [{"name": "ollama", "base_url": "http://127.0.0.1:11434", "online": true, "models": ["qwen2.5:3b-instruct"]}],
 "configured": {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b-instruct"}}
```

### `POST /api/selftest` (ou `GET`)

```json
{"ok": true, "relatorio": {"ok": false, "passed": 8, "total": 9,
 "checks": [{"check": "Python >= 3.10", "ok": true, "detail": "versão atual 3.12.6"}]}}
```

### `GET /api/skills`

Lista as skills de `skills/*.md`: `{"ok": true, "skills": [{"name": "geral", "title": "Geral", "description": "..."}]}`

### `GET /api/audit?limit=80`

Últimos eventos (config, execuções, ingestão, escrita de ferramenta).

### `GET /api/backup`

Exporta configuração, conversas, documentos e anotações em um JSON (não inclui o texto dos
trechos — o backup completo é copiar a pasta `data/`).

---

## Conversas

| Rota | Efeito |
|---|---|
| `GET /api/conversations` | lista (80 mais recentes) |
| `POST /api/conversations` | cria — `{"title": "..."}` |
| `DELETE /api/conversations/{id}` | apaga conversa e mensagens |
| `GET /api/conversations/{id}/messages` | histórico da conversa |
| `GET /api/conversations/{id}/runs` | execuções daquela conversa |

---

## Chat

### `POST /api/chat`

```json
{"message": "Qual o prazo de devolução?", "conversation_id": "conv_abc", "skill": "geral"}
```

`conversation_id` é opcional (cria uma se a omitir). `skill` é opcional (padrão `geral`).
Resposta `202`:

```json
{"ok": true, "run_id": "run_123", "conversation_id": "conv_abc", "demo": false}
```

### `GET /api/runs/{run_id}`

```json
{
  "ok": true,
  "execucao": {
    "id": "run_123",
    "status": "ok",
    "question": "Qual o prazo de devolução?",
    "answer": "O prazo é de 7 dias corridos...",
    "steps": [
      {"n": 1, "kind": "contexto", "titulo": "Contexto recuperado na base local", "detalhe": "3 trecho(s) de 1 documento(s)"},
      {"n": 2, "kind": "ferramenta", "titulo": "Ferramenta: conhecimento_buscar", "ok": true, "ms": 12, "detalhe": "{...}"},
      {"n": 3, "kind": "resposta", "titulo": "Resposta final", "detalhe": "..."}
    ],
    "model": "qwen2.5:3b-instruct",
    "demo": false,
    "elapsed_ms": 4210,
    "created_at": "2026-11-28T00:20:00-03:00",
    "finished_at": "2026-11-28T00:20:04-03:00"
  }
}
```

`status`: `running` · `ok` · `erro` · `limite` · `timeout` · `vazio`.

### `GET /api/runs?limit=40` · `DELETE /api/runs/{id}`

---

## Ferramentas

### `GET /api/tools`

Catálogo com schema JSON e exemplo:

```json
{"ok": true, "ferramentas": [{
  "name": "calcular", "category": "utilidades", "write": false,
  "description": "Calcula uma expressão aritmética exata...",
  "params": {"expressao": {"type": "string", "description": "Expressão matemática"}},
  "schema": {"type": "object", "properties": {...}, "required": ["expressao"]},
  "example": {"expressao": "(1850*12)/100"}
}]}
```

### `POST /api/tools/{nome}/run`

```json
{"args": {"expressao": "(1850*12)/100"}}
→ {"ok": true, "resultado": {"ok": true, "expressao": "...", "resultado": 222, "_meta": {...}}}
```

Erro de execução retorna 400 com `resultado.ok = false` e `resultado.erro`.

---

## Conhecimento

| Rota | Efeito |
|---|---|
| `GET /api/knowledge/stats` | documentos, trechos, caracteres, estratégia de busca |
| `GET /api/knowledge/docs` | lista documentos |
| `POST /api/knowledge/docs` | indexa texto — `{"title", "content", "source"?}` → 201 |
| `DELETE /api/knowledge/docs/{id}` | remove documento e trechos |
| `POST /api/knowledge/search` | `{"query", "top_k"?}` → trechos com score |

```json
{"ok": true, "total": 1, "resultados": [{
  "doc_id": "doc_1", "doc_title": "Política de Atendimento", "idx": 0,
  "score": 3.45, "text": "...", "snippet": "...15 dias corridos..."
}]}
```

### `GET /api/inbox` · `POST /api/inbox/ingest`

`GET` lista arquivos de texto em `inbox/`. `POST` recebe `{"caminho": "relatorio.md"}` e indexa.

---

## Exemplos

```bash
# bash
curl -s http://127.0.0.1:8765/api/health
curl -s -X POST http://127.0.0.1:8765/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"quanto é 1850*12?"}'
```

```powershell
# PowerShell
Invoke-RestMethod http://127.0.0.1:8765/api/health

$corpo = @{ message = "quanto e 1850*12?" } | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8765/api/chat -Method Post -Body $corpo `
  -ContentType "application/json"
```

> Dica: para acentuação correta em scripts, gere o corpo com `ConvertTo-Json` de um objeto
> e envie `-ContentType "application/json"`; ou use Python/curl, que enviam UTF-8 direto.

---

## Limites

- corpo: 8 MB
- mensagem de chat: 8000 caracteres
- documento: 2 000 000 caracteres
- execução: `agent.max_steps` e `agent.max_seconds` da configuração
