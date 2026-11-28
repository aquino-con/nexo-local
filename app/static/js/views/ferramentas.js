/* Tela: Ferramentas — catálogo e execução manual (playground) */
(function () {
  "use strict";

  window.Views = window.Views || {};

  let tools = [];

  function mount(root) {
    root.innerHTML = `
      <div class="card mb">
        <div class="card-head">
          <h2>Ferramentas do agente</h2>
          <div class="spacer"></div>
          <span class="hint" id="tool-count"></span>
        </div>
        <p class="hint">
          O modelo escolhe quando chamar cada ferramenta. Aqui você executa manualmente para testar
          argumentos e ver o resultado bruto — útil para depurar prompts e validar integrações.
          Ferramentas de <strong>escrita</strong> exigem <span class="mono">confirmado: true</span>.
        </p>
      </div>
      <div class="grid grid-2" id="tools-grid"></div>`;

    loadTools();
  }

  async function loadTools() {
    const grid = document.getElementById("tools-grid");
    try {
      const data = await API.get("/api/tools");
      tools = data.ferramentas || [];
    } catch (err) {
      grid.innerHTML = `<div class="empty">Falha ao carregar ferramentas: ${UI.esc(err.message)}</div>`;
      return;
    }
    document.getElementById("tool-count").textContent = `${tools.length} ferramenta(s)`;

    grid.innerHTML = tools.map((tool, index) => {
      const params = Object.entries(tool.params || {});
      const paramRows = params.length
        ? params.map(([name, spec]) => `
            <tr>
              <td class="mono">${UI.esc(name)}${spec.required === false ? "?" : ""}</td>
              <td class="hint">${UI.esc(spec.type || "string")}</td>
              <td class="hint">${UI.esc(spec.description || "")}</td>
            </tr>`).join("")
        : "";
      return `
        <section class="card tool-card">
          <div class="row" style="justify-content:space-between">
            <span class="name">${UI.esc(tool.name)}</span>
            <span class="row" style="gap:6px">
              <span class="badge badge-soft">${UI.esc(tool.category || "geral")}</span>
              ${tool.write ? '<span class="badge">escrita</span>' : ""}
            </span>
          </div>
          <p class="desc">${UI.esc(tool.description)}</p>
          ${params.length ? `<table class="table params"><tbody>${paramRows}</tbody></table>` : '<div class="hint">sem parâmetros</div>'}
          <div class="row">
            <button class="btn btn-sm" data-toggle="${index}">Testar</button>
          </div>
          <div data-panel="${index}" hidden>
            <div class="field mt">
              <label>Argumentos (JSON)</label>
              <textarea class="textarea code" data-args="${index}" rows="4">${UI.esc(JSON.stringify(tool.example || {}, null, 2))}</textarea>
            </div>
            <div class="row">
              <button class="btn btn-primary btn-sm" data-run="${index}">Executar</button>
              <span class="hint" data-status="${index}"></span>
            </div>
            <pre class="pre mt" data-result="${index}" hidden></pre>
          </div>
        </section>`;
    }).join("");

    grid.querySelectorAll("[data-toggle]").forEach((button) => {
      button.addEventListener("click", () => {
        const panel = grid.querySelector(`[data-panel="${button.getAttribute("data-toggle")}"]`);
        panel.hidden = !panel.hidden;
        button.textContent = panel.hidden ? "Testar" : "Fechar";
      });
    });

    grid.querySelectorAll("[data-run]").forEach((button) => {
      button.addEventListener("click", () => runTool(Number(button.getAttribute("data-run"))));
    });
  }

  async function runTool(index) {
    const tool = tools[index];
    const argsField = document.querySelector(`[data-args="${index}"]`);
    const resultField = document.querySelector(`[data-result="${index}"]`);
    const statusField = document.querySelector(`[data-status="${index}"]`);

    let args = {};
    try {
      args = argsField.value.trim() ? JSON.parse(argsField.value) : {};
    } catch (err) {
      UI.toast("JSON inválido nos argumentos.", "err");
      return;
    }

    statusField.innerHTML = '<span class="spinner"></span>';
    resultField.hidden = true;

    try {
      const data = await API.post(`/api/tools/${encodeURIComponent(tool.name)}/run`, { args });
      const result = data.resultado || {};
      resultField.hidden = false;
      resultField.textContent = JSON.stringify(result, null, 2);
      statusField.textContent = result.ok ? "ok" : "erro";
      if (!result.ok) UI.toast(`A ferramenta retornou erro: ${result.erro || ""}`, "err");
    } catch (err) {
      resultField.hidden = false;
      resultField.textContent = JSON.stringify(err.data || { erro: err.message }, null, 2);
      statusField.textContent = "falha";
    }
  }

  window.Views.ferramentas = { title: "Ferramentas", mount };
})();
