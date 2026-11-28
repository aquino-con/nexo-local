/* Tela: Sistema — diagnóstico, modelos, configuração e auditoria */
(function () {
  "use strict";

  window.Views = window.Views || {};

  function $(id) { return document.getElementById(id); }

  function mount(root, ctx) {
    root.innerHTML = `
      <div class="grid grid-4" id="sys-cards"><div class="hint"><span class="spinner"></span> verificando…</div></div>
      <p class="hint mb" id="sys-note" style="margin:6px 0 18px"></p>

      <div class="card mb">
        <div class="card-head">
          <h2>Diagnóstico e manutenção</h2>
          <div class="spacer"></div>
          <button class="btn btn-sm" id="sys-detect">Detectar modelos</button>
          <button class="btn btn-sm" id="sys-selftest">Rodar autoteste</button>
          <button class="btn btn-sm" id="sys-backup">Baixar backup</button>
        </div>
        <div id="sys-selftest-result"></div>
        <div id="sys-models" class="mt"></div>
      </div>

      <div class="grid grid-2 mb">
        <section class="card">
          <div class="card-head">
            <h2>Configuração (config.json)</h2>
            <div class="spacer"></div>
            <button class="btn btn-sm" id="sys-config-reload">Recarregar</button>
          </div>
          <p class="hint mb">
            Editar aqui é equivalente a editar <span class="mono">config.json</span> na raiz do projeto.
            A URL do modelo é validada: apenas <span class="mono">127.0.0.1</span> ou
            <span class="mono">localhost</span> é aceita.
          </p>
          <textarea class="textarea code" id="sys-config" rows="16" spellcheck="false"></textarea>
          <div class="row mt">
            <span class="hint" id="sys-config-status"></span>
            <div class="spacer"></div>
            <button class="btn btn-primary" id="sys-config-save">Salvar configuração</button>
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2>Auditoria local</h2>
            <div class="spacer"></div>
            <button class="btn btn-sm" id="sys-audit-refresh">Atualizar</button>
          </div>
          <p class="hint mb">
            Registro do que o agente executou e do que mudou na configuração. Fica no próprio SQLite.
          </p>
          <div id="sys-audit"></div>
        </section>
      </div>`;

    $("sys-detect").addEventListener("click", detectModels);
    $("sys-selftest").addEventListener("click", runSelftest);
    $("sys-backup").addEventListener("click", downloadBackup);
    $("sys-config-reload").addEventListener("click", loadConfig);
    $("sys-config-save").addEventListener("click", saveConfig);
    $("sys-audit-refresh").addEventListener("click", loadAudit);

    loadCards(ctx);
    loadConfig();
    loadAudit();
    detectModels(true);
  }

  async function loadCards(ctx) {
    const holder = $("sys-cards");
    let health = ctx && ctx.health;
    try {
      const data = await API.get("/api/health");
      health = data;
    } catch (err) {
      holder.innerHTML = `<div class="empty">Servidor local sem resposta: ${UI.esc(err.message)}</div>`;
      return;
    }
    if (!holder) return;
    holder.innerHTML = `
      <div class="card"><div class="stat">
        <span class="label">Backend</span>
        <span class="value small">${UI.esc(health.backend || "—")}</span>
      </div></div>
      <div class="card"><div class="stat">
        <span class="label">Modelo</span>
        <span class="value small">${UI.esc(health.model || "—")}</span>
      </div></div>
      <div class="card"><div class="stat">
        <span class="label">Modo</span>
        <span class="value small">${health.demo ? "demonstração" : "modelo ativo"}</span>
      </div></div>
      <div class="card"><div class="stat">
        <span class="label">Base local</span>
        <span class="value">${UI.fmtNumber((health.knowledge || {}).docs || 0)}</span>
      </div></div>`;

    const note = document.getElementById("sys-note");
    if (note) {
      note.textContent = [
        health.note || "",
        `${UI.fmtNumber((health.knowledge || {}).chunks || 0)} trechos indexados`,
        (health.config || {}).base_url || "",
      ].filter(Boolean).join(" · ");
    }
  }

  async function detectModels(silent) {
    const holder = $("sys-models");
    if (!holder) return;
    if (!silent) holder.innerHTML = `<span class="spinner"></span>`;
    try {
      const data = await API.post("/api/models/detect");
      const active = data.ativo || {};
      const backends = data.backends || [];
      if (!backends.length) {
        holder.innerHTML = `
          <div class="empty" style="text-align:left">
            <strong>Nenhum servidor de modelo encontrado em 127.0.0.1</strong>
            O agente está em modo demonstração. Instale o Ollama e baixe um modelo:
            <pre class="pre mt">ollama pull qwen2.5:3b-instruct</pre>
          </div>`;
        return;
      }
      holder.innerHTML = backends.map((backend) => `
        <div class="card" style="margin-top:10px; padding:13px">
          <div class="row" style="justify-content:space-between">
            <strong>${UI.esc(backend.name)}</strong>
            <span class="badge badge-ok">online</span>
          </div>
          <div class="hint mono">${UI.esc(backend.base_url)}</div>
          <div class="row mt">
            ${(backend.models || []).map((model) => `<span class="badge badge-soft">${UI.esc(model)}</span>`).join("") || '<span class="hint">sem modelos instalados</span>'}
          </div>
        </div>`).join("") + `
        <div class="hint mt">Backend ativo: <strong>${UI.esc(active.backend || "—")}</strong> · modelo <strong>${UI.esc(active.model || "—")}</strong></div>`;
    } catch (err) {
      holder.innerHTML = `<div class="empty">Falha ao detectar: ${UI.esc(err.message)}</div>`;
    }
  }

  async function runSelftest() {
    const holder = $("sys-selftest-result");
    if (!holder) return;
    holder.innerHTML = `<span class="spinner"></span>`;
    try {
      const data = await API.post("/api/selftest");
      const report = data.relatorio || {};
      holder.innerHTML = `
        <div class="row mb">
          <span class="badge ${report.ok ? "badge-ok" : "badge-err"}">${report.passed}/${report.total} verificações</span>
          <span class="hint">${report.ok ? "ambiente adequado para operação offline" : "há itens a corrigir"}</span>
        </div>
        <div class="check-list">
          ${(report.checks || []).map((item) => `
            <div class="check-row ${item.ok ? "ok" : "fail"}">
              <span class="mark">${item.ok ? "✓" : "✗"}</span>
              <div><div>${UI.esc(item.check)}</div>${item.detail ? `<div class="detail">${UI.esc(item.detail)}</div>` : ""}</div>
            </div>`).join("")}
        </div>`;
    } catch (err) {
      holder.innerHTML = `<div class="empty">Falha no autoteste: ${UI.esc(err.message)}</div>`;
    }
  }

  async function loadConfig() {
    const area = $("sys-config");
    if (!area) return;
    try {
      const data = await API.get("/api/config");
      area.value = JSON.stringify(data.config, null, 2);
      $("sys-config-status").textContent = "";
    } catch (err) {
      UI.toast("Falha ao carregar config: " + err.message, "err");
    }
  }

  async function saveConfig() {
    const area = $("sys-config");
    let parsed;
    try {
      parsed = JSON.parse(area.value);
    } catch (err) {
      UI.toast("JSON inválido na configuração.", "err");
      return;
    }
    const button = $("sys-config-save");
    button.disabled = true;
    try {
      const data = await API.put("/api/config", { config: parsed });
      area.value = JSON.stringify(data.config, null, 2);
      $("sys-config-status").textContent = data.mensagem || "salvo";
      UI.toast("Configuração salva. O backend de modelo foi reiniciado.");
      loadCards();
    } catch (err) {
      UI.toast("Falha ao salvar: " + err.message, "err");
    } finally {
      button.disabled = false;
    }
  }

  async function loadAudit() {
    const holder = $("sys-audit");
    if (!holder) return;
    try {
      const data = await API.get("/api/audit?limit=60");
      const events = data.eventos || [];
      if (!events.length) {
        holder.innerHTML = `<div class="empty" style="padding:20px">Nenhum evento registrado.</div>`;
        return;
      }
      holder.innerHTML = `
        <table class="table">
          <thead><tr><th>Quando</th><th>Ação</th><th>Detalhe</th></tr></thead>
          <tbody>
            ${events.map((event) => `
              <tr>
                <td class="hint" style="white-space:nowrap">${UI.fmtRelative(event.ts)}</td>
                <td class="mono" style="font-size:.78rem">${UI.esc(event.action)}</td>
                <td class="hint truncate" style="max-width:260px" title="${UI.esc(event.detail || "")}">${UI.esc(event.detail || "")}</td>
              </tr>`).join("")}
          </tbody>
        </table>`;
    } catch (err) {
      holder.innerHTML = `<div class="empty">Falha ao carregar auditoria: ${UI.esc(err.message)}</div>`;
    }
  }

  async function downloadBackup() {
    try {
      const data = await API.get("/api/backup");
      UI.downloadJson("nexo-backup-" + new Date().toISOString().slice(0, 10) + ".json", data.backup);
      UI.toast("Backup gerado localmente.");
    } catch (err) {
      UI.toast("Falha ao gerar backup: " + err.message, "err");
    }
  }

  window.Views.sistema = { title: "Sistema", mount };
})();
