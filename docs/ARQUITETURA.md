# Arquitetura

## Visão geral

O Nexo Local é um agente **single-process**: um servidor HTTP em Python (stdlib) serve a
interface e a API, e executa o loop do agente em threads, conversando com um servidor de
modelo que roda na mesma máquina.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Navegador (127.0.0.1:8765)                                              │
│  index.html · app.css · js/{api,ui,app}.js · js/views/*.js               │
└───────────────────────────┬──────────────────────────────────────────────┘
                            │ fetch JSON (mesma origem, CSP 'self')
┌───────────────────────────▼──────────────────────────────────────────────┐
│  app/server.py  (ThreadingHTTPServer, bind 127.0.0.1)                    │
│    ├── /            → app/static/**                                      │
│    └── /api/*       → app/api.py (dispatch por rota, validação de entrada)│
└───────────────────────────┬──────────────────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────────────────┐
│  Runtime (app/runtime.py)                                                │
│    config ─┬─ Store (SQLite)                                            │
│            ├─ Retriever (BM25 em memória, reindexa quando a base muda)   │
│            ├─ Toolbox (8 ferramentas locais)                             │
│            └─ LLM client (Ollama / llama.cpp / LM Studio / demo)         │
└───────────────────────────┬──────────────────────────────────────────────┘
                            │ HTTP em 127.0.0.1
┌───────────────────────────▼──────────────────────────────────────────────┐
│  Servidor de modelo local (Ollama :11434 ou llama.cpp :8080)             │
└──────────────────────────────────────────────────────────────────────────┘
```

Nada cruza a fronteira da máquina: a única URL permitida é loopback, validada em
`config.assert_loopback()` na carga da configuração, na criação do cliente e no salvamento.

## O loop do agente (`app/agent.py`)

```
run(pergunta):
    1. contexto ← Retriever.search(pergunta)        # BM25, top_k trechos
    2. prompt   ← identidade + regras + ferramentas + skill + contexto
    3. para cada passo (até max_steps):
         resposta ← modelo(prompt)
         se resposta tem chamada de ferramenta:
             resultado ← Toolbox.run(nome, args)     # erro vira contexto, não exceção
             prompt += resultado
             continua
         senão:
             responde e encerra
    4. grava execução (steps, tempos, status) em `runs`
```

Decisões importantes:

- **Contexto pré-injetado**: o RAG roda antes do modelo, então mesmo um modelo pequeno
  responde com base em documento sem precisar decidir buscar. A ferramenta
  `conhecimento_buscar` continua disponível para buscas adicionais.
- **Protocolo tolerante**: o agente aceita tool calls nativas (formato OpenAI/Ollama) e,
  se o modelo devolver texto, extrai JSON de cercas ```json ou de objetos balanceados no
  meio da frase (`parse_model_output`). Isso torna modelos pequenos utilizáveis.
- **Erro é dado**: ferramenta que falha devolve `{"ok": false, "erro": ...}` e o modelo pode
  corrigir os argumentos. Exceções não derrubam a execução.
- **Limites explícitos**: `max_steps`, `max_seconds`, `max_tokens` e timeout por chamada.
  Ao estourar, a execução termina com status `limite` ou `timeout` e mantém os passos.

## Módulos

| Arquivo | Responsabilidade |
|---|---|
| `server.py` | HTTP, estáticos, cabeçalhos de segurança, banner, CLI do servidor |
| `api.py` | rotas, validação/sanitização de entrada, disparo assíncrono do agente |
| `agent.py` | prompt de sistema, skills, parser, loop, persistência da execução |
| `llm.py` | detecção de backends, cliente OpenAI-compatible, fallback nativo Ollama, `DemoLLM` |
| `tools.py` | registro de ferramentas, schema JSON, cálculo seguro por AST, confinamento de caminho |
| `rag.py` | normalização, chunking com sobreposição, índice BM25, montagem de contexto |
| `store.py` | schema SQLite, acesso serializado por `RLock`, consultas |
| `runtime.py` | composição, recarga de config, autoteste (imports stdlib, assets remotos…) |
| `config.py` | defaults, merge, env vars, validação de loopback, caminhos |

## Modelo de dados (SQLite, `data/nexo.sqlite3`)

| Tabela | Campos principais | Uso |
|---|---|---|
| `conversations` | id, title, created_at, updated_at | lista lateral do chat |
| `messages` | id, conv_id, role, content, meta(json), created_at | histórico enviado ao modelo |
| `runs` | id, question, status, answer, steps(json), model, skill, demo, elapsed_ms | auditoria |
| `docs` | id, title, source, chars, chunks | documentos da base |
| `chunks` | id, doc_id, idx, text | trechos para BM25 |
| `notes` | id, title, body, tags | ferramenta `anotacao_salvar` |
| `audit` | ts, action, detail | ações do agente/config/CLI |

WAL habilitado; uma conexão compartilhada protegida por `RLock` (uso local, baixa
concorrência). O arquivo é autossuficiente: copiar `data/` é o backup completo.

## RAG: por que BM25

BM25 pondera frequência do termo, raridade (IDF) e tamanho do trecho. Vantagens para este caso:
zero dependências, zero download, determinístico e auditável. Limitação: não captura
sinônimos ("conserto" ≠ "reparo"). O ponto de extensão é `Retriever.search()` — trocar por
embeddings locais (llama.cpp com modelo de embedding) afeta apenas esse método.

Chunking: parágrafos agrupados até ~900 caracteres, com sobreposição de 120 caracteres para
não cortar uma regra no meio. Alterável em `config.rag`.

## Fluxo de uma requisição de chat

```
POST /api/chat {message, conversation_id?, skill?}
  → valida mensagem (≤ 8000 chars)
  → cria conversa se não existir
  → grava mensagem do usuário
  → cria linha em runs (status=running)
  → responde 202 {run_id}
  → thread: agent.run(...)
       a cada passo: UPDATE runs.steps (JSON incremental)
       ao final: status/answer/elapsed + mensagem do assistente
GET /api/runs/{id} (polling ~700 ms)
  → UI desenha os passos ao vivo e, ao terminar, a resposta
```

Polling em vez de SSE/WebSocket: menos peças móveis, funciona atrás de qualquer proxy local
e é trivial de depurar com `curl`.

## Segurança por construção

- `assert_loopback` em três pontos (carga, cliente, salvamento de config).
- Bind recusado fora de `127.0.0.1`/`localhost`.
- CSP `default-src 'self'` — a interface não pode carregar script/CDN externo.
- Escaping sistemático na UI; markdown renderizado por função própria, sem `innerHTML` cru.
- Caminhos de arquivo confinados à pasta `inbox/` (resolução + verificação de prefixo).
- Cálculo por AST com lista branca de operadores e funções (sem `eval`).
- Ferramentas de escrita exigem `confirmado=true` e registram auditoria.
- Body limitado a 8 MB; mensagens a 8000 caracteres; documentos a 2 milhões.

## Extensões previstas

| Extensão | Onde mexer |
|---|---|
| Nova ferramenta | `tools.py` → `Tool(...)` + documentar em `docs/FERRAMENTAS.md` |
| Novo backend de modelo | `llm.py` → `LocalLLM` já cobre OpenAI-compatible |
| Embeddings locais | `rag.py` → `Retriever.search()` |
| MCP (expor APIs próprias) | novo módulo `mcp_server.py` usando `Toolbox` como fonte |
| Empacotar .exe | PyInstaller com `app/static` como dados |
