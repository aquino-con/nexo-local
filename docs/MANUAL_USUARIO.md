# Manual do usuário

## Abrir o Nexo

- Windows: duplo clique em `run.bat`
- Linux/macOS: `./run.sh`
- Ou: `python -m app` (aceita `--port`, `--demo`, `--no-browser`)

O navegador abre em <http://127.0.0.1:8765>. Para encerrar: `Ctrl+C` no terminal.

O rodapé da barra lateral mostra **100% offline** e qual modelo está ativo. Se aparecer
"modo demonstração", veja `docs/INSTALACAO_OFFLINE.md`.

---

## Conversar

![chat](screenshots/chat.png)

1. **Skill** (seletor acima do campo de texto) muda o comportamento do agente:
   - **Geral** — assistente padrão
   - **Diário de Campo** — estrutura relato de campo e aponta o que faltou coletar
   - **Orçamento** — monta proposta em rascunho com premissas
   - **Resumo de Documento** — resumo com citação obrigatória
2. Digite e pressione **Enter** (Shift+Enter quebra linha).
3. Durante a execução aparece o cartão **Passo a passo**: contexto recuperado, ferramentas
   chamadas, tempos. Ao fim, a resposta é gravada no histórico.
4. Em cada resposta há o botão **passos** — abre o detalhe daquela execução.

O agente tem memória curta: as últimas 8 mensagens da conversa vão junto no pedido.

### O que ele faz sozinho

| Pedido | Ferramenta acionada |
|---|---|
| "Que horas são?" / "que dia é hoje?" | `agora` |
| "Calcule 1850*12/100" | `calcular` |
| "Qual o prazo de devolução?" | contexto do RAG (+ `conhecimento_buscar`) |
| "Anote: revisar proposta sexta" | `anotacao_salvar` (com confirmação) |
| "Leia o arquivo relatório.txt" | `arquivo_ler` |

---

## Conhecimento

![conhecimento](screenshots/conhecimento.png)

A base é **sua**: tudo fica em SQLite, dentro de `data/`.

### Adicionar documento

- **Colar**: preencha título e conteúdo → *Indexar localmente*.
- **Arquivo**: *Carregar arquivo* (lê no navegador e envia o texto) → *Indexar localmente*.
- **Pasta inbox**: copie arquivos para `inbox/` e clique em *indexar* linha a linha.
- **Pasta inteira (CLI)**: `python -m app ingest inbox/`

### Boas práticas

- Um documento = um assunto. "Política de devolução" separado de "Tabela de preços".
- Prefira texto limpo (sem cabeçalho/rodapé de PDF repetido).
- 2–5 mil caracteres por documento indexa melhor que um manual de 200 páginas.
- Depois de adicionar, use **Testar busca** com a pergunta real que você faria.

### Como a busca funciona

BM25 lexical: casa palavras (sem acento, sem caixa) e pondera raridade e tamanho do trecho.
Funciona muito bem para procedimentos, tabelas de preço, normas e políticas. Não encontra
sinônimos distantes ("conserto" ≠ "reparo") — escreva o documento com o vocabulário do cliente.

---

## Ferramentas

![ferramentas](screenshots/ferramentas.png)

Playground para testar cada ferramenta manualmente: veja o schema, edite os argumentos JSON e
execute. O resultado bruto aparece no painel. Use para depurar antes de culpar o modelo.

Ferramentas marcadas **escrita** exigem `"confirmado": true` no JSON.

---

## Execuções

Histórico auditável. Cada linha guarda pergunta, status, modelo, skill, tempo e o passo a
passo completo. É aqui que você investiga "por que respondeu errado": veja quais trechos
foram recuperados e quais ferramentas rodaram.

Status possíveis: `ok`, `erro`, `limite` (passos), `timeout`, `vazio`.

---

## Sistema

![sistema](screenshots/sistema.png)

- **Detectar modelos** — sonda `127.0.0.1` (Ollama, llama.cpp, LM Studio).
- **Rodar autoteste** — 9 verificações de offline e integridade.
- **Baixar backup** — JSON com config, conversas, documentos e notas.
- **Configuração** — edita `config.json` com validação (range de valores, URL local).
- **Auditoria** — últimos eventos: execuções, ingestão, escrita, mudança de config.

---

## Ajuda

Resumo de arquitetura, garantias de offline, instalação do modelo e limites.

---

## Backup e migração

```bash
# backup completo (banco + notas) — copie a pasta
cp -r data/ /destino/nexo-data-2026-11-28/

# exportação legível (JSON)
python -m app backup dados.json
```

Restaurar: pare o app e devolva a pasta `data/`.

---

## Atalhos

| Onde | Tecla | Ação |
|---|---|---|
| Chat | `Enter` | envia |
| Chat | `Shift+Enter` | nova linha |
| Qualquer | `Esc` | fecha diálogo |
| Mobile | botão ☰ | abre/fecha menu |

---

## Perguntas frequentes

**Preciso de internet?** Não, depois de instalar o modelo. A interface, o banco e as
ferramentas são locais.

**Meus dados vão para algum lugar?** Não. Não há telemetria; o servidor só aceita loopback.

**Posso usar com 4 GB de RAM?** Sim, com modelo 1.5B e `num_ctx` menor. Fica lento, mas roda.

**Ele lembra de conversas antigas?** Cada conversa tem seu histórico; o agente não cruza
conversas automaticamente. Para conhecimento permanente, indexe um documento ou use anotação.

**Como apago tudo?** Pare o app e apague a pasta `data/`. Não há nada fora dela.

**Dá para usar em rede (outro computador)?** Não por padrão — o bind é exclusivo em loopback.
Expor exige mudança de código e não é recomendado sem autenticação.
