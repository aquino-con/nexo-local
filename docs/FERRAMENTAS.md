# Ferramentas

Ferramenta = função determinística que o **modelo** decide chamar. É o ponto onde o agente
deixa de "conversar" e passa a **fazer**.

## Contrato

```python
Tool(
    name="nome_curto",              # verbo + objeto, snake_case
    description="Quando usar...",   # o modelo lê isto para decidir
    params={...},                   # schema JSON simplificado
    fn=funcao,                      # fn(args: dict) -> dict
    category="geral",
    write=False,                    # True = exige confirmado=true + auditoria
    example={...},                  # aparece na UI e nos testes
)
```

Regras do contrato:

1. **Retorne sempre um `dict` JSON-serializável.** O agente converte em texto para o modelo.
2. **Nunca levante exceção para erro de negócio.** Retorne `{"ok": True, "encontrado": False, ...}`
   ou deixe o `Toolbox` capturar e transformar em `{"ok": False, "erro": "..."}`.
3. **Argumentos são validados antes**: nome desconhecido e argumento extra são rejeitados com
   mensagem que ensina o modelo a corrigir.
4. **Toda ferramenta de escrita** (`write=True`) precisa de um parâmetro de confirmação e
   registra evento em `audit`.

## Catálogo atual

| Ferramenta | Categoria | Escrita | Argumentos | Retorno |
|---|---|---|---|---|
| `agora` | utilidades | não | — | data, hora, fuso, offset |
| `calcular` | utilidades | não | `expressao` | resultado numérico |
| `conhecimento_buscar` | conhecimento | não | `consulta`, `limite?` | trechos com score |
| `conhecimento_estatisticas` | conhecimento | não | — | docs, trechos, chars |
| `anotacao_salvar` | memoria | **sim** | `titulo`, `texto`, `tags?`, `confirmado` | id da nota |
| `anotacao_listar` | memoria | não | `limite?` | últimas anotações |
| `arquivo_listar` | arquivos | não | `subpasta?` | arquivos de `inbox/` |
| `arquivo_ler` | arquivos | não | `caminho`, `max_caracteres?` | conteúdo (truncável) |

### Detalhes

**`calcular`** — avaliação por AST, sem `eval`. Permitido: `+ - * / // % **`, parênteses,
`round`, `abs`, `min`, `max`, `int`, `float`. Bloqueado: nomes, atributos, imports, listas,
compreensões, expoentes absurdos. Aceita vírgula decimal (`12,5`), mas não confunde com
separador de argumentos (`round(x, 2)`).

**`arquivo_ler`** — caminho confinado: resolve dentro de `inbox/` e recusa qualquer coisa que
saia dali (`..`, absoluto, unidade de rede). Extensões: `.md .txt .csv .json .log .html .yaml .yml`.
HTML é convertido para texto; leitura limitada a 20 000 caracteres.

**`anotacao_salvar`** — grava no SQLite. Sem `confirmado: true` retorna
`{"salvo": false, "erro": "Confirmação ausente..."}`, o que ensina o modelo a pedir autorização.

**`conhecimento_buscar`** — BM25; devolve `encontrado`, `total` e até 8 trechos com documento,
índice e score. Consulta vazia retorna erro explicativo.

## Criar uma nova ferramenta

Exemplo: consultar status de um pedido em uma API **local** (o Nexo não fala com internet).

```python
# app/tools.py, dentro de _register_all()
def _tool_status_pedido(self, args: dict) -> dict:
    numero = str(args.get("numero", "")).strip()
    if not numero.isdigit():
        raise ValueError("O número do pedido deve conter apenas dígitos.")
    # aqui entraria uma consulta ao banco local ou a uma API em 127.0.0.1
    pedidos = {"1234": {"status": "em separação", "previsao": "2026-12-02"}}
    pedido = pedidos.get(numero)
    if not pedido:
        return {"encontrado": False, "observacao": "Pedido não existe na base local."}
    return {"encontrado": True, "numero": numero, **pedido}

self.register(
    Tool(
        name="status_pedido",
        description="Consulta o status de um pedido pelo número. Use quando o cliente "
                    "perguntar 'onde está meu pedido'.",
        params={
            "numero": {"type": "string", "description": "Número do pedido, só dígitos"},
        },
        fn=self._tool_status_pedido,
        category="pedidos",
        example={"numero": "1234"},
    )
)
```

Depois:

1. Adicione o teste em `tests/test_tools.py`.
2. Documente na tabela acima e em `docs/API.md` se houver rota.
3. Rode `python -m unittest discover -s tests -t .`.
4. Abra **Ferramentas** na UI — a nova ferramenta aparece automaticamente.

## Boas práticas (o que separa um agente bom de um aleatório)

- **Poucas ferramentas, nomes óbvios.** Acima de ~15 o modelo começa a errar a escolha.
- **A descrição responde "quando"**, não "o que": *"Use quando o usuário pedir prazo ou data"*.
- **Erro que ensina.** `"Argumento 'data' deve estar no formato AAAA-MM-DD"` > `"invalid input"`.
- **Idempotência** em escrita: se a operação pode repetir, aceite uma chave de idempotência.
- **Retornos pequenos.** Trechos de 4000 caracteres já bastam; resultado gigante estoura o
  contexto e piora a resposta.
- **Teste com o modelo real**, não só com o demo: modelos pequenos escolhem ferramenta por
  palavra-chave; modelos maiores entendem intenção.
