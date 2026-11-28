/* Tela: Ajuda — como o Nexo funciona, limites e operação offline */
(function () {
  "use strict";

  window.Views = window.Views || {};

  function mount(root) {
    root.innerHTML = `
      <div class="grid grid-2">
        <section class="card">
          <h2>O que é o Nexo Local</h2>
          <p class="mt">
            Um agente de IA que roda inteiramente no seu computador. Sem nuvem, sem chave de API,
            sem telemetria. O modelo roda em <span class="mono">127.0.0.1</span> e a interface é
            servida pelo próprio Python.
          </p>
          <p>O ciclo de trabalho é sempre o mesmo:</p>
          <ol>
            <li>Você faz uma pergunta.</li>
            <li>O agente recupera trechos relevantes da base local (BM25).</li>
            <li>O modelo decide: responder ou chamar uma ferramenta.</li>
            <li>A ferramenta roda localmente e o resultado volta ao modelo.</li>
            <li>O agente responde citando o que usou — e tudo fica registrado em Execuções.</li>
          </ol>
        </section>

        <section class="card">
          <h2>Garantias de offline</h2>
          <ul class="mt">
            <li>Modelo: apenas <span class="mono">127.0.0.1</span> ou <span class="mono">localhost</span>. Qualquer URL remota é rejeitada pela configuração.</li>
            <li>Conhecimento: busca lexical BM25 em SQLite — sem download de embeddings.</li>
            <li>Interface: CSS e JavaScript próprios, zero CDN e zero fontes externas.</li>
            <li>Dependências: somente a biblioteca padrão do Python 3.10+.</li>
            <li>Servidor: escuta em loopback e recusa outro host.</li>
            <li>Autoteste verifica tudo isso na aba <strong>Sistema</strong>.</li>
          </ul>
        </section>

        <section class="card">
          <h2>Instalar um modelo sem internet</h2>
          <p class="mt">Em uma máquina com internet:</p>
          <pre class="pre">ollama pull qwen2.5:3b-instruct</pre>
          <p class="mt">O modelo fica em:</p>
          <pre class="pre">Windows: %USERPROFILE%\\.ollama\\models
Linux:   ~/.ollama/models</pre>
          <p class="mt">
            Copie essa pasta para a máquina offline (pendrive/HD) e inicie o Ollama normalmente.
            Depois confirme na aba <strong>Sistema</strong> → Detectar modelos.
          </p>
          <p class="hint">
            Alternativa: baixe um arquivo <span class="mono">.gguf</span> e rode com
            <span class="mono">llama.cpp</span> em <span class="mono">127.0.0.1:8080</span>.
            O Nexo detecta automaticamente.
          </p>
        </section>

        <section class="card">
          <h2>Boas práticas</h2>
          <ul class="mt">
            <li><strong>Base primeiro:</strong> documento indexado reduz alucinação mais do que qualquer prompt.</li>
            <li><strong>Perguntas específicas</strong> funcionam melhor que pedidos vagos.</li>
            <li><strong>Modelos pequenos</strong> (3B–8B) seguem bem o protocolo de JSON; acima de 14B raciocinam melhor.</li>
            <li><strong>Ferramentas de escrita</strong> pedem <span class="mono">confirmado: true</span> e ficam na auditoria.</li>
            <li><strong>Contexto:</strong> o agente injeta os trechos mais relevantes antes de responder — mantenha a base enxuta.</li>
          </ul>
          <div class="sep"></div>
          <h3>Limites conhecidos</h3>
          <ul>
            <li>Sem embeddings: busca por palavra-chave não encontra sinônimos distantes.</li>
            <li>PDF não é lido direto: converta para texto/markdown antes de indexar.</li>
            <li>Modelos muito pequenos podem errar o formato JSON — o agente tenta reparar, mas o resultado degrada.</li>
            <li>Não há multiusuário nem autenticação: é uma ferramenta local de uso pessoal.</li>
          </ul>
        </section>

        <section class="card">
          <h2>Atalhos e CLI</h2>
          <p class="mt"><strong>Interface:</strong> Enter envia · Shift+Enter nova linha · Esc fecha diálogos.</p>
          <p class="mt"><strong>Terminal:</strong></p>
          <pre class="pre">python -m app doctor                 # diagnóstico
python -m app ingest inbox/          # indexa pasta
python -m app selftest               # autoteste em JSON
python -m app backup dados.json      # exporta dados
python -m app --port 8790            # outra porta</pre>
        </section>

        <section class="card">
          <h2>Estrutura do projeto</h2>
          <pre class="pre">nexo_local/
├─ app/            código (API, agente, RAG, ferramentas)
├─ app/static/     interface (HTML, CSS, JS)
├─ docs/           documentação completa
├─ skills/         molduras de comportamento (.md)
├─ samples/        documentos de exemplo para indexar
├─ inbox/          arquivos locais para o agente ler
├─ data/           banco SQLite, notas e logs
├─ tests/          testes automatizados
└─ config.json     configuração</pre>
          <p class="hint mt">
            Documentação detalhada: <span class="mono">docs/ARQUITETURA.md</span>,
            <span class="mono">docs/API.md</span>, <span class="mono">docs/FERRAMENTAS.md</span>,
            <span class="mono">docs/INSTALACAO_OFFLINE.md</span>.
          </p>
        </section>
      </div>

      <div class="card mt">
        <div class="row">
          <span class="badge badge-ok">100% offline</span>
          <span class="hint">Nenhum dado desta instalação sai da máquina. Faça backup da pasta <span class="mono">data/</span> de vez em quando.</span>
        </div>
      </div>`;
  }

  window.Views.ajuda = { title: "Ajuda", mount };
})();
