# Nexo Local

**Agente de IA 100% offline** — roda na sua máquina, sem nuvem, sem chave de API, sem telemetria.
Interface web local, modelo local (Ollama/llama.cpp), base de conhecimento local e ferramentas
executadas de verdade, com auditoria de cada passo.

```
Usuário → Interface (:8765) → Agente → Modelo local (:11434)
                                  ↓
                     bem: conhecimento BM25 + ferramentas (arquivos, cálculo, anotações)
```

![Tela de conversa](docs/screenshots/chat.png)

## Por que "100% offline" aqui é literal

| Camada | Garantia |
|---|---|
| Modelo | Só aceita `127.0.0.1` / `localhost`; qualquer URL remota é recusada na validação |
| Conhecimento | Busca lexical BM25 em SQLite — nada de baixar embeddings |
| Interface | CSS/JS próprios, **zero CDN**, zero fonte externa (CSP `default-src 'self'`) |
| Dependências | Apenas biblioteca padrão do Python 3.10+ |
| Servidor | Escuta em loopback e recusa bind em outro host |
| Verificação | Autoteste embutido confere cada item acima |

## Início rápido

Requisitos: Python 3.10+ (já instalado na maioria das máquinas Linux; no Windows, instale
marcando *Add python.exe to PATH*).

```powershell
# Windows
.\run.bat
```

```bash
# Linux / macOS
chmod +x run.sh && ./run.sh
```

Abra <http://127.0.0.1:8765>. Sem modelo instalado, o app abre em **modo demonstração**
(o loop real roda, a resposta é simulada) e mostra o que instalar.

Para ativar a IA de verdade (uma vez, com internet para baixar o modelo):

```bash
ollama pull qwen2.5:3b-instruct
```

Reinicie o Nexo, aba **Sistema** → *Detectar modelos*. Passo a passo completo, inclusive
transferência por pendrive para máquina sem internet: [docs/INSTALACAO_OFFLINE.md](docs/INSTALACAO_OFFLINE.md).

### Primeiros 3 minutos

1. Aba **Conhecimento** → *Pasta inbox* → indexe um arquivo, **ou** cole um documento e clique
   em *Indexar localmente*.
2. Aba **Conversar** → pergunte algo que esteja no documento.
3. Aba **Execuções** → veja o passo a passo: contexto recuperado, ferramenta chamada, tempos.

Base de exemplo para testar: `python -m app ingest samples/`

## Telas

| Conversar | Conhecimento |
|---|---|
| ![chat](docs/screenshots/chat.png) | ![conhecimento](docs/screenshots/conhecimento.png) |
| **Ferramentas** | **Sistema** |
| ![ferramentas](docs/screenshots/ferramentas.png) | ![sistema](docs/screenshots/sistema.png) |

## Comandos

```bash
python -m app                  # inicia servidor + interface (padrão: 127.0.0.1:8765)
python -m app --demo           # força o modo demonstração
python -m app --port 8790      # outra porta
python -m app --no-browser     # não abre o navegador
python -m app doctor           # diagnóstico do ambiente
python -m app selftest         # autoteste em JSON
python -m app ingest <pasta>   # indexa arquivos na base local
python -m app backup saida.json
```

Testes (69 casos, sem dependências):

```bash
python -m unittest discover -s tests -t . -v
```

## Estrutura

```
nexo_local/
├─ app/                  núcleo Python (só stdlib)
│  ├─ server.py          servidor HTTP local + arquivos estáticos
│  ├─ api.py             rotas /api/*
│  ├─ agent.py           loop do agente, prompt, parser de ferramentas
│  ├─ llm.py             cliente local (Ollama/llama.cpp) + motor demo
│  ├─ tools.py           ferramentas e execução segura (cálculo, arquivos…)
│  ├─ rag.py             chunking + BM25
│  ├─ store.py           SQLite (conversas, execuções, conhecimento, auditoria)
│  ├─ runtime.py         composição + autoteste
│  ├─ cli.py             linha de comando
│  └─ static/            interface (HTML, CSS, JS sem CDN)
├─ docs/                 documentação completa
├─ skills/               molduras de comportamento (.md)
├─ samples/              documentos de exemplo para indexar
├─ inbox/                arquivos que o agente pode ler
├─ data/                 banco, notas e logs (criado em tempo de execução)
├─ tests/                suíte de testes
└─ config.json           configuração
```

## Documentação

- [Arquitetura](docs/ARQUITETURA.md) — como o loop funciona por dentro
- [API](docs/API.md) — todos os endpoints
- [Ferramentas](docs/FERRAMENTAS.md) — contrato e como criar a sua
- [Instalação offline](docs/INSTALACAO_OFFLINE.md) — modelo sem internet
- [Manual do usuário](docs/MANUAL_USUARIO.md) — uso diário
- [Segurança e limites](docs/SEGURANCA_E_LIMITES.md) — o que protege e o que não protege
- [Roadmap](docs/ROADMAP.md) — próximos passos

## Limites conhecidos (v0.1)

- Busca por palavra-chave (BM25), não semântica: sinônimos distantes podem escapar.
- PDF não é lido direto — converta para texto/markdown.
- Modelos muito pequenos (1B–3B) às vezes erram o JSON; o agente tenta recuperar, mas a
  qualidade cai. 7B+ é o ponto confortável.
- Sem autenticação: é uma ferramenta local de uso pessoal, não multiusuário.
- Ferramenta de escrita pede `confirmado: true`, mas a confirmação é do modelo/usuário no
  fluxo — não há aprovação obrigatória na UI (item do roadmap).

## Licença

MIT — ver [LICENSE](LICENSE).
