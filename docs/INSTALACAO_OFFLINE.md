# Instalação offline (modelo sem internet)

O Nexo Local **não precisa de internet para funcionar**. Só o *download* do modelo exige
conexão em algum momento — e mesmo esse pode ser feito em outra máquina e levado por pendrive.

Sem modelo, o app abre em **modo demonstração**: o loop, as ferramentas, o banco e a busca
funcionam; apenas a geração de texto é simulada.

---

## 0. Checklist do ambiente

```bash
python -m app doctor
```

Você deve ver algo assim:

```
[ok] Python >= 3.10
[ok] Diretório de dados gravável
[ok] Banco SQLite operacional
[ok] Modelo configurado em loopback
[ok] Sem dependências de terceiros
[ok] Interface sem recursos remotos (CDN)
[--] Modelo local ativo            <- esperado se ainda não instalou
[ok] Índice de conhecimento consultável
[ok] Ferramentas de escrita
8/9 verificações aprovadas
```

Se `Python` falhar no Windows, reinstale marcando **Add python.exe to PATH**, ou use
`py -3 -m app doctor`.

---

## Rota A — Ollama (recomendada)

### A.1 Instalar o Ollama

- **Máquina com internet:** baixe em <https://ollama.com/download> (instalador Windows ~150 MB,
  binário Linux ~1 GB).
- **Máquina sem internet:** copie o instalador para pendrive e execute. No Linux, o binário é
  estático e roda direto; no Windows o `.exe` é autossuficiente.

Confirme:

```bash
ollama --version
```

### A.2 Baixar o modelo (em máquina com internet)

Escolha pelo tamanho da sua RAM/VRAM:

| Modelo | Tamanho | RAM mínima | Perfil |
|---|---|---|---|
| `qwen2.5:1.5b-instruct` | ~1 GB | 4 GB | máquina fraca, respostas curtas |
| `qwen2.5:3b-instruct` | ~2 GB | 6 GB | **equilíbrio padrão deste projeto** |
| `llama3.2:3b-instruct` | ~2 GB | 6 GB | alternativa em inglês/português |
| `qwen2.5:7b-instruct` | ~4,7 GB | 12 GB | melhor raciocínio e JSON |
| `mistral:7b-instruct` | ~4,4 GB | 12 GB | bom em instruções |
| `qwen2.5:14b-instruct` | ~9 GB | 24 GB | quando há hardware sobrando |

```bash
ollama pull qwen2.5:3b-instruct
```

### A.3 Levar para a máquina offline

Os modelos ficam em:

| Sistema | Caminho |
|---|---|
| Windows | `%USERPROFILE%\.ollama\models` |
| Linux | `~/.ollama/models` |
| macOS | `~/.ollama/models` |

Copie a pasta `models` inteira para o mesmo caminho na máquina offline (a estrutura
`blobs/` + `manifests/` precisa ser preservada).

Para usar outro disco, defina a variável antes de iniciar o Ollama:

```powershell
# Windows (PowerShell)
$env:OLLAMA_MODELS = "D:\ollama\models"
ollama serve
```

```bash
# Linux
export OLLAMA_MODELS=/mnt/hd/ollama/models
ollama serve
```

### A.4 Subir o servidor do modelo

```bash
ollama serve
```

Deve responder em `http://127.0.0.1:11434`.

```bash
curl http://127.0.0.1:11434/api/tags
```

### A.5 Conectar o Nexo

`config.json` já aponta para `http://127.0.0.1:11434`. Ajuste o modelo se necessário:

```json
"llm": { "backend": "auto", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b-instruct" }
```

Ou pela UI: **Sistema → Configuração → Salvar**, depois **Detectar modelos**.

---

## Rota B — llama.cpp (um único `.gguf`)

Útil para máquinas sem Ollama, com hardware modesto ou para rodar de um pendrive.

1. Baixe um release do llama.cpp (`llama-server` para Windows/Linux) em
   <https://github.com/ggerganov/llama.cpp/releases>.
2. Baixe um modelo em formato GGUF (ex.: `Qwen2.5-3B-Instruct-Q4_K_M.gguf`).
3. Rode:

```bash
llama-server -m Qwen2.5-3B-Instruct-Q4_K_M.gguf --port 8080 -c 4096 --host 127.0.0.1
```

4. No Nexo: **Sistema → Configuração**:

```json
"llm": {
  "backend": "openai-compat",
  "base_url": "http://127.0.0.1:8080",
  "model": "Qwen2.5-3B-Instruct-Q4_K_M.gguf"
}
```

O Nexo detecta tanto `/v1/models` (llama.cpp, LM Studio) quanto `/api/tags` (Ollama).

> LM Studio também funciona: ative o servidor local (porta 1234) e escolha o modelo carregado.

---

## Ajustes para máquinas modestas

| Sintoma | Ajuste em `config.json` |
|---|---|
| resposta lenta | `llm.max_tokens: 400`, `agent.max_steps: 4` |
| estoura memória | `llm.num_ctx: 2048`, modelo 1.5B |
| modelo ignora ferramentas | `llm.native_tools: false` (força protocolo de texto) |
| JSON inválido frequente | `llm.temperature: 0.1` |
| base grande e contexto cortado | `rag.top_k: 3`, `agent.context_chars: 2500`, `rag.chunk_chars: 600` |

---

## Verificação final

1. **Sistema → Detectar modelos**: deve listar o backend como `online` com o modelo.
2. **Conversar**: pergunte "Que horas são?" — resposta em linguagem natural (não começa com
   `[modo demonstração]`).
3. **Sistema → Rodar autoteste**: 9/9.
4. Desligue o Wi-Fi e repita: tudo deve continuar funcionando.

---

## Problemas comuns

| Sintoma | Causa provável | Solução |
|---|---|---|
| "Nenhum servidor de modelo encontrado" | Ollama parado | `ollama serve` |
| HTTP 404 em `/v1/chat/completions` | versão antiga do Ollama | atualize o Ollama (o Nexo tenta o endpoint nativo como fallback) |
| "modelo não encontrado" | nome diferente do baixado | `ollama list` e copie o nome exato |
| Resposta em loop, repetindo ferramenta | modelo pequeno | aumente `max_steps` não resolve: troque para 7B ou reduza ferramentas |
| Interface abre mas fica vazia | porta ocupada / outra instância | `python -m app --port 8790` |
| Acentos estranhos no console | code page do Windows | é só exibição; `PYTHONIOENCODING=utf-8` |
| "Caminho fora da pasta inbox" | tentativa de ler fora de `inbox/` | copie o arquivo para `inbox/` |
