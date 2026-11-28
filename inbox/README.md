# Pasta inbox

Coloque aqui arquivos de texto que o agente pode ler com as ferramentas
`arquivo_listar` e `arquivo_ler`.

Formatos aceitos: `.md`, `.txt`, `.csv`, `.json`, `.log`, `.html`, `.yaml`, `.yml`.

Como indexar na base de conhecimento (busca BM25):

```powershell
python -m app ingest inbox/
```

Ou pela interface: aba **Conhecimento** → seção "Pasta inbox" → botão *indexar*.

## Segurança

- O agente só lê arquivos **dentro** desta pasta (caminho confinado; `..` é rejeitado).
- Nada aqui é enviado para fora: a leitura é local, feita pela própria máquina.
- Cuidado com dados pessoais (LGPD): o conteúdo fica indexado no banco local.
  Use `python -m app backup` para exportar e apague `data/` quando não precisar mais.
