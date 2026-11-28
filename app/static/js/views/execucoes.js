/* Tela: Execuções — histórico auditável de cada rodada do agente */
(function () {
  "use strict";

  window.Views = window.Views || {};

  function mount(root) {
    root.innerHTML = `
      <div class="card">
        <div class="card-head">
          <h2>Execuções do agente</h2>
          <div class="spacer"></div>
          <span class="hint" id="runs-count"></span>
          <button class="btn btn-sm" id="runs-refresh">Atualizar</button>
        </div>
        <p class="hint mb">
          Cada pergunta gera uma execução com passos registrados: contexto recuperado,
          chamadas de ferramenta, tempos e resposta final. É o seu rastro de auditoria local.
        </p>
        <div id="runs-table"><div class="hint"><span class="spinner"></span> carregando…</div></div>
      </div>`;

    document.getElementById("runs-refresh").addEventListener("click", loadRuns);
    loadRuns();
  }

  async function loadRuns() {
    const holder = document.getElementById("runs-table");
    if (!holder) return;
    let runs = [];
    try {
      const data = await API.get("/api/runs?limit=80");
      runs = data.execucoes || [];
    } catch (err) {
      holder.innerHTML = `<div class="empty">Falha ao carregar execuções: ${UI.esc(err.message)}</div>`;
      return;
    }

    const count = document.getElementById("runs-count");
    if (count) count.textContent = `${runs.length} execução(ões)`;

    if (!runs.length) {
      holder.innerHTML = `<div class="empty"><strong>Nenhuma execução ainda</strong>Envie uma mensagem na aba Conversar.</div>`;
      return;
    }

    holder.innerHTML = `
      <table class="table">
        <thead>
          <tr><th>Quando</th><th>Status</th><th>Pergunta</th><th>Skill</th><th>Modelo</th><th class="num">Tempo</th><th></th></tr>
        </thead>
        <tbody>
          ${runs.map((run) => `
            <tr>
              <td class="hint" style="white-space:nowrap">${UI.fmtRelative(run.created_at)}</td>
              <td>${UI.statusBadge(run.status)}</td>
              <td style="max-width:340px"><span class="truncate" style="display:block">${UI.esc(run.question)}</span></td>
              <td class="hint">${UI.esc(run.skill || "—")}</td>
              <td class="hint">${UI.esc(run.model || "—")}${run.demo ? " · demo" : ""}</td>
              <td class="num">${UI.fmtMs(run.elapsed_ms)}</td>
              <td style="text-align:right"><button class="btn btn-sm" data-run="${UI.esc(run.id)}">ver</button></td>
            </tr>`).join("")}
        </tbody>
      </table>`;

    holder.querySelectorAll("[data-run]").forEach((button) => {
      button.addEventListener("click", () => showRun(button.getAttribute("data-run")));
    });
  }

  async function showRun(runId) {
    let run;
    try {
      const data = await API.get(`/api/runs/${encodeURIComponent(runId)}`);
      run = data.execucao;
    } catch (err) {
      UI.toast("Falha ao abrir execução: " + err.message, "err");
      return;
    }

    const overlay = UI.modal(`
      <div class="row" style="justify-content:space-between; align-items:flex-start">
        <h2>Execução</h2>
        ${UI.statusBadge(run.status)}
      </div>
      <p class="hint">
        ${UI.fmtDate(run.created_at)} · modelo ${UI.esc(run.model || "—")}${run.demo ? " (demo)" : ""}
        · ${UI.fmtMs(run.elapsed_ms)} · skill ${UI.esc(run.skill || "—")}
        · <span class="mono">${UI.esc(run.id)}</span>
      </p>
      <div class="field">
        <label>Pergunta</label>
        <div class="card" style="padding:11px; background:var(--panel-2)">${UI.esc(run.question)}</div>
      </div>
      <div class="field">
        <label>Passo a passo</label>
        ${UI.renderSteps(run.steps || [], { open: true })}
      </div>
      <div class="field">
        <label>Resposta</label>
        <div class="bubble" style="background:var(--panel-2); border:1px solid var(--line)">${UI.md(run.answer || "(sem resposta)")}</div>
      </div>
      ${run.error ? `<div class="field"><label>Erro</label><pre class="pre">${UI.esc(run.error)}</pre></div>` : ""}
      <div class="modal-actions">
        <button class="btn btn-danger" id="run-del">Apagar registro</button>
        <button class="btn btn-primary" id="run-close">Fechar</button>
      </div>`);

    overlay.querySelector("#run-close").addEventListener("click", () => overlay.remove());
    overlay.querySelector("#run-del").addEventListener("click", async () => {
      try {
        await API.del(`/api/runs/${encodeURIComponent(run.id)}`);
        overlay.remove();
        UI.toast("Registro apagado.");
        loadRuns();
      } catch (err) {
        UI.toast("Falha ao apagar: " + err.message, "err");
      }
    });
  }

  window.Views.execucoes = { title: "Execuções", mount };
})();
