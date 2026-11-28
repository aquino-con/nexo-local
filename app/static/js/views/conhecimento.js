/* Tela: Conhecimento — base local (RAG lexical), ingestão e teste de busca */
(function () {
  "use strict";

  window.Views = window.Views || {};

  function $(id) { return document.getElementById(id); }

  function mount(root, ctx) {
    root.innerHTML = `
      <div class="grid grid-3" id="kb-stats"></div>
      <p class="hint mb" id="kb-mode" style="margin:6px 0 18px"></p>

      <div class="grid grid-2 mb">
        <section class="card">
          <div class="card-head"><h2>Colar documento</h2></div>
          <p class="hint mb">
            Aceita texto, markdown, relatório, tabela de preços, procedimento.
            O conteúdo é quebrado em trechos e indexado localmente (BM25), sem embeddings e sem rede.
          </p>
          <div class="field">
            <label for="kb-title">Título</label>
            <input class="input" id="kb-title" placeholder="Ex.: Política de devolução">
          </div>
          <div class="field">
            <label for="kb-content">Conteúdo</label>
            <textarea class="textarea" id="kb-content" rows="9" placeholder="Cole aqui o texto do documento…"></textarea>
          </div>
          <div class="row">
            <label class="btn btn-sm btn-ghost" style="cursor:pointer">
              Carregar arquivo
              <input type="file" id="kb-file" accept=".md,.txt,.csv,.json,.html,.htm,.yaml,.yml,.log" hidden>
            </label>
            <div class="spacer"></div>
            <button class="btn btn-primary" id="kb-save">Indexar localmente</button>
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2>Pasta inbox</h2>
            <div class="spacer"></div>
            <button class="btn btn-sm" id="kb-inbox-refresh">Atualizar</button>
          </div>
          <p class="hint mb">
            Arquivos de texto em <span class="mono">inbox/</span> podem ser indexados sem sair do computador.
            Use o CLI para pastas inteiras: <span class="mono">python -m app ingest inbox/</span>
          </p>
          <div id="kb-inbox"><div class="hint">carregando…</div></div>
        </section>
      </div>

      <section class="card mb">
        <div class="card-head"><h2>Testar busca</h2></div>
        <div class="row">
          <input class="input" id="kb-q" placeholder="Ex.: prazo de devolução" style="flex:1; min-width: 220px">
          <button class="btn" id="kb-search">Buscar</button>
        </div>
        <div id="kb-results" class="mt"></div>
      </section>

      <section class="card">
        <div class="card-head">
          <h2>Documentos indexados</h2>
          <div class="spacer"></div>
          <span class="hint" id="kb-doc-count"></span>
        </div>
        <div id="kb-docs"></div>
      </section>`;

    $("kb-save").addEventListener("click", saveDocument);
    $("kb-search").addEventListener("click", runSearch);
    $("kb-q").addEventListener("keydown", (event) => { if (event.key === "Enter") runSearch(); });
    $("kb-inbox-refresh").addEventListener("click", loadInbox);
    $("kb-file").addEventListener("change", loadFileIntoForm);

    loadStats();
    loadDocs();
    loadInbox();
  }

  async function loadStats() {
    const holder = $("kb-stats");
    if (!holder) return;
    try {
      const data = await API.get("/api/knowledge/stats");
      holder.innerHTML = `
        <div class="card"><div class="stat"><span class="label">Documentos</span><span class="value">${UI.fmtNumber(data.docs)}</span></div></div>
        <div class="card"><div class="stat"><span class="label">Trechos indexados</span><span class="value">${UI.fmtNumber(data.chunks)}</span></div></div>
        <div class="card"><div class="stat"><span class="label">Caracteres</span><span class="value">${UI.fmtNumber(data.chars)}</span></div></div>`;
      const mode = $("kb-mode");
      if (mode) mode.textContent = data.behavior || "";
    } catch (err) {
      holder.innerHTML = `<div class="empty">Falha ao carregar estatísticas: ${UI.esc(err.message)}</div>`;
    }
  }

  async function loadDocs() {
    const holder = $("kb-docs");
    if (!holder) return;
    try {
      const data = await API.get("/api/knowledge/docs");
      const docs = data.documentos || [];
      $("kb-doc-count").textContent = docs.length ? `${docs.length} documento(s)` : "";
      if (!docs.length) {
        holder.innerHTML = `<div class="empty"><strong>Base vazia</strong>Cole um documento acima ou indexe um arquivo do inbox para começar.</div>`;
        return;
      }
      holder.innerHTML = `
        <table class="table">
          <thead><tr><th>Título</th><th>Origem</th><th class="num">Caracteres</th><th class="num">Trechos</th><th>Indexado</th><th></th></tr></thead>
          <tbody>
            ${docs.map((doc) => `
              <tr>
                <td>${UI.esc(doc.title)}</td>
                <td class="hint">${UI.esc(doc.source || "—")}</td>
                <td class="num">${UI.fmtNumber(doc.chars)}</td>
                <td class="num">${UI.fmtNumber(doc.chunks)}</td>
                <td class="hint">${UI.fmtRelative(doc.created_at)}</td>
                <td style="text-align:right"><button class="btn btn-sm btn-danger" data-doc="${UI.esc(doc.id)}">remover</button></td>
              </tr>`).join("")}
          </tbody>
        </table>`;
      holder.querySelectorAll("[data-doc]").forEach((button) => {
        button.addEventListener("click", () => removeDocument(button.getAttribute("data-doc")));
      });
    } catch (err) {
      holder.innerHTML = `<div class="empty">Falha ao listar documentos: ${UI.esc(err.message)}</div>`;
    }
  }

  async function removeDocument(docId) {
    const ok = await UI.confirmDialog("Remover documento?", "Os trechos saem do índice local imediatamente.", "Remover");
    if (!ok) return;
    try {
      await API.del(`/api/knowledge/docs/${encodeURIComponent(docId)}`);
      UI.toast("Documento removido do índice.");
      loadDocs(); loadStats();
    } catch (err) {
      UI.toast("Falha ao remover: " + err.message, "err");
    }
  }

  async function saveDocument() {
    const title = $("kb-title").value.trim();
    const content = $("kb-content").value;
    if (!content.trim()) {
      UI.toast("Cole o conteúdo do documento.", "warn");
      return;
    }
    const button = $("kb-save");
    button.disabled = true;
    button.textContent = "Indexando…";
    try {
      const data = await API.post("/api/knowledge/docs", {
        title: title || "Documento sem título",
        content,
        source: "colado na interface",
      });
      UI.toast(`Documento indexado: ${data.documento.chunks} trecho(s).`);
      $("kb-title").value = "";
      $("kb-content").value = "";
      loadStats(); loadDocs();
    } catch (err) {
      UI.toast("Falha ao indexar: " + err.message, "err");
    } finally {
      button.disabled = false;
      button.textContent = "Indexar localmente";
    }
  }

  function loadFileIntoForm(event) {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      $("kb-content").value = String(reader.result || "");
      if (!$("kb-title").value.trim()) {
        $("kb-title").value = file.name.replace(/\.[^.]+$/, "");
      }
      UI.toast(`Arquivo carregado: ${file.name}`);
    };
    reader.onerror = () => UI.toast("Não consegui ler o arquivo.", "err");
    reader.readAsText(file);
    event.target.value = "";
  }

  async function loadInbox() {
    const holder = $("kb-inbox");
    if (!holder) return;
    try {
      const data = await API.get("/api/inbox");
      const files = (data.inbox && data.inbox.arquivos) || [];
      if (!files.length) {
        holder.innerHTML = `<div class="empty" style="padding:18px"><strong>inbox/ vazia</strong>Copie arquivos de texto para a pasta inbox/ do projeto.</div>`;
        return;
      }
      holder.innerHTML = files.map((file) => `
        <div class="row" style="justify-content:space-between; padding:7px 0; border-bottom:1px solid var(--line-soft)">
          <span class="mono" style="font-size:.8rem">${UI.esc(file.caminho)}</span>
          <span class="row" style="gap:10px">
            <span class="hint">${UI.fmtNumber(file.bytes)} B</span>
            <button class="btn btn-sm" data-inbox="${UI.esc(file.caminho)}">indexar</button>
          </span>
        </div>`).join("");
      holder.querySelectorAll("[data-inbox]").forEach((button) => {
        button.addEventListener("click", () => indexInboxFile(button.getAttribute("data-inbox"), button));
      });
    } catch (err) {
      holder.innerHTML = `<div class="empty">Falha ao ler inbox: ${UI.esc(err.message)}</div>`;
    }
  }

  async function indexInboxFile(path, button) {
    button.disabled = true;
    button.textContent = "…";
    try {
      const data = await API.post("/api/inbox/ingest", { caminho: path });
      UI.toast(`Indexado: ${data.documento.title} (${data.documento.chunks} trechos)`);
      loadStats(); loadDocs();
    } catch (err) {
      UI.toast("Falha ao indexar arquivo: " + err.message, "err");
    } finally {
      button.disabled = false;
      button.textContent = "indexar";
    }
  }

  async function runSearch() {
    const query = $("kb-q").value.trim();
    const holder = $("kb-results");
    if (!query) { holder.innerHTML = ""; return; }
    holder.innerHTML = `<span class="spinner"></span>`;
    try {
      const data = await API.post("/api/knowledge/search", { query, top_k: 5 });
      if (!data.total) {
        holder.innerHTML = `<div class="empty">Nenhum trecho encontrado para “${UI.esc(query)}”.</div>`;
        return;
      }
      holder.innerHTML = data.resultados.map((item) => `
        <div class="card" style="margin-top:10px; padding:13px">
          <div class="row" style="justify-content:space-between">
            <strong>${UI.esc(item.doc_title)}</strong>
            <span class="badge badge-soft">score ${item.score}</span>
          </div>
          <div class="hint">trecho ${item.idx + 1} · ${UI.esc(item.source || "local")}</div>
          <p class="mt" style="font-size:.87rem; color:var(--text-dim)">${UI.esc(item.snippet)}</p>
        </div>`).join("");
    } catch (err) {
      holder.innerHTML = `<div class="empty">Falha na busca: ${UI.esc(err.message)}</div>`;
    }
  }

  window.Views.conhecimento = { title: "Conhecimento", mount };
})();
