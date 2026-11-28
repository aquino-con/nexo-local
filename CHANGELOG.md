# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).
Versionamento [SemVer](https://semver.org/lang/pt-BR/).

## [0.1.0] — 2026-11-28

Primeira versão funcional, 100% offline.

### Adicionado

- **Núcleo do agente** com loop de decisão, limite de passos, orçamento de tempo e
  persistência de cada execução (auditoria em SQLite).
- **Modelo local** via Ollama (`/api/chat` e `/v1/chat/completions`), llama.cpp/LM Studio
  (OpenAI-compatible) e detecção automática de backend em portas conhecidas.
- **Modo demonstração** determinístico: roda o loop real sem modelo instalado.
- **Parser tolerante de ferramentas**: aceita chamadas nativas, JSON puro, cerca ```json e
  objeto JSON no meio do texto; recupera `round(x, 2)` e vírgula decimal.
- **Base de conhecimento local** com chunking por parágrafo, sobreposição e BM25 puro em
  Python (sem embeddings, sem download).
- **8 ferramentas**: `agora`, `calcular` (AST seguro), `conhecimento_buscar`,
  `conhecimento_estatisticas`, `anotacao_salvar` (escrita confirmada), `anotacao_listar`,
  `arquivo_listar`, `arquivo_ler` (confinado em `inbox/`).
- **Interface web** em 6 telas (Conversar, Conhecimento, Ferramentas, Execuções, Sistema,
  Ajuda), CSS/JS próprios, sem CDN, com passo a passo ao vivo e polling de execução.
- **4 skills** em `skills/`: Geral, Diário de Campo, Orçamento, Resumo de Documento.
- **API HTTP** documentada, com validação de faixa, rejeição de URL remota e CSP restritiva.
- **CLI**: `doctor`, `ingest`, `selftest`, `backup`, `serve` e flags de porta/demo.
- **Autoteste** de 9 verificações (stdlib apenas, assets remotos, loopback, índice, escrita).
- **69 testes** automatizados cobrindo cálculo seguro, RAG, parser, loop, API HTTP e config.
- Documentação completa: arquitetura, API, ferramentas, instalação offline, manual,
  segurança e limites, roadmap.

### Segurança

- Validação de loopback em três pontos; bind exclusivo em `127.0.0.1`.
- Confinamento de caminho em `inbox/`; cálculo sem `eval`; CSP `default-src 'self'`;
  escape sistemático na renderização.
- Limite de corpo (8 MB), mensagem (8000 caracteres) e documento (2 milhões de caracteres).

### Conhecido

- Sem aprovação humana obrigatória na UI para ferramenta de escrita.
- Busca lexical não encontra sinônimos distantes.
- PDF e imagem não são lidos diretamente.
