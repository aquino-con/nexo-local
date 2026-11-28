# Roadmap

Prioridades definidas por impacto no uso real, não por novidade técnica.

## v0.2 — confiança e fluidez

| # | Item | Por quê | Esforço |
|---|---|---|---|
| 1 | **Aprovação humana na UI** antes de ferramenta de escrita | hoje o `confirmado: true` vem do modelo; deve vir do usuário | M |
| 2 | **Streaming de tokens** (SSE) | percepção de velocidade em modelo local, que é lento por natureza | M |
| 3 | **Leitura de PDF** via `pdftotext`/`pypdf` opcional | é o formato real dos manuais | S |
| 4 | **Exportar conversa em Markdown** | levar o resultado para fora sem copiar e colar | S |
| 5 | **Cancelar execução** (botão parar) | hoje só esperando o limite de passos | S |

## v0.3 — qualidade de resposta

| # | Item | Por quê | Esforço |
|---|---|---|---|
| 6 | **Embeddings locais opcionais** (llama.cpp embedding) com fallback BM25 | sinônimos e paráfrases; mantém offline | G |
| 7 | **Re-ranking dos trechos** antes do prompt | reduz contexto irrelevante e alucinação | M |
| 8 | **Avaliação automatizada** (30 casos + nota) | medir prompt em vez de "achar" | M |
| 9 | **Citação obrigatória com verificação** — checa se a frase existe no trecho | combate alucinação de fonte | M |
| 10 | **Memória de longo prazo por projeto** | separar "cliente A" de "cliente B" | M |

## v0.4 — distribuição

| # | Item | Por quê | Esforço |
|---|---|---|---|
| 11 | **Executável único** (PyInstaller) com `static/` embutido | usar sem instalar Python | M |
| 12 | **Servidor MCP** expondo as ferramentas | usar o Nexo a partir de outros clientes | M |
| 13 | **Instalador do modelo assistido** (detecta e guia) | reduzir atrito do primeiro uso | S |
| 14 | **Tema claro / acessibilidade** | uso prolongado e leitura | S |
| 15 | **Empacotamento Docker (host network local)** | servidor caseiro | S |

## Ideias em avaliação

- Integração com o diário geológico (GeoLogix): importar registros como documentos citáveis.
- Skill de orçamento conectada à tabela de serviços real (hoje é exemplo).
- Busca híbrida (BM25 + embeddings) com peso configurável.
- Modo "somente leitura" de fábrica (escrita desligada) para demonstração a clientes.

## Não-objetivos

- Multiusuário, nuvem e login: contraria a proposta do projeto.
- Fine-tuning: custo alto, ganho baixo para uso pessoal.
- Agente autônomo de longo prazo sem supervisão: risco desproporcional ao benefício.
