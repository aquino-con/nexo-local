/* Tela: Conversar — chat com o agente e passo a passo ao vivo */
(function () {
  "use strict";

  window.Views = window.Views || {};

  const state = {
    convs: [],
    convId: null,
    skills: [],
    skill: localStorage.getItem("nexo.skill") || "geral",
    running: false,
    runId: null,
    pollTimer: null,
  };

  const SUGGESTIONS = [
    { label: "O que tem na base local?", prompt: "Resuma o que existe na base de conhecimento local." },
    { label: "Testar cálculo", prompt: "Calcule 1850 * 12 / 100" },
    { label: "Que horas são?", prompt: "Que horas são agora?" },
    { label: "Salvar anotação", prompt: "Anote: revisar proposta do cliente Atlas na sexta-feira." },
  ];

  function $(id) { return document.getElementById(id); }

  function mount(root, ctx) {
    root.classList.add("no-pad");
    root.innerHTML = `
      <div class="chat-layout">
        <aside class="chat-aside">
          <div class="aside-head">
            <h2>Conversas</h2>
            <div class="spacer"></div>
            <button class="btn btn-sm btn-primary" id="btn-new">+ Nova</button>
          </div>
          <div class="conv-list" id="conv-list"></div>
          <div class="hint" style="padding: 0 4px">
            Tudo fica neste computador. Nenhuma mensagem sai da máquina.
          </div>
        </aside>

        <section class="chat-main">
          <div class="chat-scroll" id="chat-scroll"></div>

          <div class="composer">
            <div class="composer-tools">
              <label class="hint" for="skill-select">Skill</label>
              <select class="select" id="skill-select" style="max-width: 220px; padding: 5px 9px; font-size: .82rem;"></select>
              <button class="btn btn-sm btn-ghost" id="btn-edit-skill" title="Editar ou criar skill">Editar skill</button>
              <button class="btn btn-sm btn-ghost" id="btn-export-md" title="Exportar conversa em Markdown">Exportar .md</button>
              <div class="spacer"></div>
              <span class="hint" id="chat-status"></span>
              <button class="btn btn-sm btn-danger" id="btn-stop" hidden>Parar</button>
            </div>
            <div class="composer-box">
              <textarea id="msg-input" rows="1"
                placeholder="Pergunte algo…  (Enter envia · Shift+Enter quebra linha)"></textarea>
              <button class="btn btn-primary" id="btn-send">Enviar</button>
            </div>
          </div>
        </section>
      </div>`;

    $("btn-new").addEventListener("click", createConversation);
    $("btn-send").addEventListener("click", sendMessage);
    $("btn-stop").addEventListener("click", cancelRun);
    $("btn-edit-skill").addEventListener("click", openSkillEditor);
    $("btn-export-md").addEventListener("click", exportConversationMarkdown);
    $("msg-input").addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendMessage();
      }
    });
    $("msg-input").addEventListener("input", autoGrow);
    $("skill-select").addEventListener("change", (event) => {
      state.skill = event.target.value;
      localStorage.setItem("nexo.skill", state.skill);
    });
    $("chat-scroll").addEventListener("click", (event) => {
      const button = event.target.closest("[data-run-link]");
      if (button) showRun(button.getAttribute("data-run-link"));
    });

    renderConversations();
    loadSkills();
    loadConversations(ctx);
    if (state.running) resumePolling();
  }

  function unmount() {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function autoGrow() {
    const area = $("msg-input");
    if (!area) return;
    area.style.height = "auto";
    area.style.height = Math.min(area.scrollHeight, 180) + "px";
  }

  // ------------------------------------------------------------------ dados
  async function loadSkills() {
    try {
      const data = await API.get("/api/skills");
      state.skills = data.skills || [];
    } catch (err) {
      state.skills = [];
    }
    const select = $("skill-select");
    if (!select) return;
    if (!state.skills.length) {
      select.innerHTML = `<option value="geral">Geral</option>`;
      return;
    }
    if (!state.skills.some((s) => s.name === state.skill)) state.skill = state.skills[0].name;
    select.innerHTML = state.skills
      .map((s) => `<option value="${UI.esc(s.name)}" ${s.name === state.skill ? "selected" : ""}>${UI.esc(s.title)}</option>`)
      .join("");
  }

  async function loadConversations(ctx) {
    try {
      const data = await API.get("/api/conversations");
      state.convs = data.conversas || [];
    } catch (err) {
      state.convs = [];
      UI.toast("Não consegui carregar as conversas: " + err.message, "err");
    }
    renderConversations();

    if (state.convId && !state.convs.some((c) => c.id === state.convId)) state.convId = null;
    if (!state.convId && state.convs.length) state.convId = state.convs[0].id;

    if (state.convId) {
      await openConversation(state.convId, true);
    } else {
      renderWelcome(ctx);
    }
  }

  async function createConversation() {
    try {
      const data = await API.post("/api/conversations", { title: "Nova conversa" });
      state.convs.unshift(data.conversa);
      state.convId = data.conversa.id;
      renderConversations();
      renderWelcome(null);
      const input = $("msg-input");
      if (input) input.focus();
    } catch (err) {
      UI.toast("Falha ao criar conversa: " + err.message, "err");
    }
  }

  async function openConversation(convId, silent) {
    state.convId = convId;
    renderConversations();
    try {
      const data = await API.get(`/api/conversations/${encodeURIComponent(convId)}/messages`);
      renderMessages(data.mensagens || []);
    } catch (err) {
      if (!silent) UI.toast("Falha ao abrir conversa: " + err.message, "err");
    }
  }

  async function deleteConversation(convId) {
    const ok = await UI.confirmDialog(
      "Apagar conversa?",
      "As mensagens desta conversa serão removidas do banco local. O histórico de execuções é preservado.",
      "Apagar"
    );
    if (!ok) return;
    try {
      await API.del(`/api/conversations/${encodeURIComponent(convId)}`);
      state.convs = state.convs.filter((c) => c.id !== convId);
      if (state.convId === convId) state.convId = state.convs.length ? state.convs[0].id : null;
      renderConversations();
      if (state.convId) await openConversation(state.convId, true);
      else renderWelcome(null);
    } catch (err) {
      UI.toast("Falha ao apagar: " + err.message, "err");
    }
  }

  // ------------------------------------------------------------------ render
  function renderConversations() {
    const list = $("conv-list");
    if (!list) return;
    if (!state.convs.length) {
      list.innerHTML = `<div class="empty" style="padding:18px 10px">Nenhuma conversa ainda.</div>`;
      return;
    }
    list.innerHTML = state.convs.map((conv) => `
      <div class="conv-item ${conv.id === state.convId ? "active" : ""}" data-id="${UI.esc(conv.id)}" role="button" tabindex="0">
        <span class="title">${UI.esc(conv.title)}</span>
        <span class="meta">${UI.fmtRelative(conv.updated_at)} · ${conv.messages || 0} msg</span>
        <button class="conv-del" title="Apagar conversa" data-del="${UI.esc(conv.id)}">×</button>
      </div>`).join("");

    list.querySelectorAll(".conv-item").forEach((item) => {
      item.addEventListener("click", (event) => {
        if (event.target.hasAttribute("data-del")) return;
        openConversation(item.getAttribute("data-id"));
      });
      item.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          openConversation(item.getAttribute("data-id"));
        }
      });
    });
    list.querySelectorAll(".conv-del").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        deleteConversation(button.getAttribute("data-del"));
      });
    });
  }

  function renderWelcome(ctx) {
    const scroll = $("chat-scroll");
    if (!scroll) return;
    const demo = ctx && ctx.health && ctx.health.demo;
    scroll.innerHTML = `
      <div class="card" style="margin: auto; max-width: 620px; text-align: left;">
        <h2 style="margin-bottom: 6px">Conversar com o Nexo</h2>
        <p class="hint" style="margin-bottom: 14px">
          O agente decide sozinho quando usar uma ferramenta — consultar a base local,
          calcular, ler arquivos do <span class="mono">inbox</span> ou gravar anotações.
          Você vê cada passo na tela.
        </p>
        ${demo ? `<div class="badge" style="margin-bottom: 12px">modo demonstração — instale um modelo local para respostas geradas por IA</div>` : ""}
        <div class="row">
          ${SUGGESTIONS.map((s) => `<button class="btn btn-sm" data-prompt="${UI.esc(s.prompt)}">${UI.esc(s.label)}</button>`).join("")}
        </div>
      </div>`;
    scroll.querySelectorAll("[data-prompt]").forEach((button) => {
      button.addEventListener("click", () => {
        const input = $("msg-input");
        if (input) input.value = button.getAttribute("data-prompt");
        sendMessage();
      });
    });
  }

  function messageHtml(message) {
    const mine = message.role === "user";
    const meta = message.meta || {};
    const badges = [];
    if (meta.demo) badges.push('<span class="badge">demo</span>');
    if (meta.elapsed_ms) badges.push(`<span class="hint">${UI.fmtMs(meta.elapsed_ms)}</span>`);
    if (meta.run_id) {
      badges.push(`<button class="btn btn-sm btn-ghost" data-run-link="${UI.esc(meta.run_id)}"
        style="padding:1px 7px; font-size:.68rem">passos</button>`);
    }
    return `
      <div class="msg ${mine ? "user" : "assistant"}">
        <div class="bubble">${mine ? UI.esc(message.content).replace(/\n/g, "<br>") : UI.md(message.content)}</div>
        <div class="msg-meta">${UI.fmtRelative(message.created_at)} ${badges.join(" ")}</div>
      </div>`;
  }

  async function showRun(runId) {
    let run;
    try {
      const data = await API.get(`/api/runs/${encodeURIComponent(runId)}`);
      run = data.execucao;
    } catch (err) {
      UI.toast("Não consegui carregar a execução: " + err.message, "err");
      return;
    }
    const overlay = UI.modal(`
      <div class="row" style="justify-content:space-between; align-items:flex-start">
        <h2>Como o agente chegou nessa resposta</h2>
        ${UI.statusBadge(run.status)}
      </div>
      <p class="hint">${UI.fmtDate(run.created_at)} · ${UI.esc(run.model || "—")} · ${UI.fmtMs(run.elapsed_ms)}</p>
      <div class="field">
        <label>Pergunta</label>
        <div class="card" style="padding:11px; background:var(--panel-2)">${UI.esc(run.question)}</div>
      </div>
      <div class="field">
        <label>Passos</label>
        ${UI.renderSteps(run.steps || [], { open: true })}
      </div>
      <div class="modal-actions"><button class="btn btn-primary" data-close>Fechar</button></div>`);
    overlay.querySelector("[data-close]").addEventListener("click", () => overlay.remove());
  }

  function renderMessages(messages) {
    const scroll = $("chat-scroll");
    if (!scroll) return;
    if (!messages.length) {
      renderWelcome(window.App ? App.state : null);
      return;
    }
    scroll.innerHTML = messages.map(messageHtml).join("");
    scroll.scrollTop = scroll.scrollHeight;
  }

  function appendToChat(html) {
    const scroll = $("chat-scroll");
    if (!scroll) return null;
    const holder = document.createElement("div");
    holder.innerHTML = html;
    const node = holder.firstElementChild;
    scroll.appendChild(node);
    scroll.scrollTop = scroll.scrollHeight;
    return node;
  }

  // ------------------------------------------------------------------ envio
  async function sendMessage() {
    const input = $("msg-input");
    const button = $("btn-send");
    if (!input || !button || state.running) return;

    const text = input.value.trim();
    if (!text) return;

    const scroll = $("chat-scroll");
    if (scroll && !scroll.querySelector(".msg")) scroll.innerHTML = "";
    appendToChat(messageHtml({ role: "user", content: text, created_at: new Date().toISOString() }));

    input.value = "";
    autoGrow();
    setBusy(true);

    try {
      const payload = { message: text, skill: state.skill };
      if (state.convId) payload.conversation_id = state.convId;

      const data = await API.post("/api/chat", payload);
      state.convId = data.conversation_id;
      state.runId = data.run_id;
      state.running = true;

      renderLiveSteps([], "running");
      streamRun();
      refreshConversationList();
    } catch (err) {
      setBusy(false);
      UI.toast("Falha ao enviar: " + err.message, "err");
      appendToChat(`<div class="msg assistant"><div class="bubble">Não consegui enviar: ${UI.esc(err.message)}</div></div>`);
    }
  }

  function streamRun() {
    if (!state.runId || typeof EventSource === "undefined") {
      pollRun();
      return;
    }
    const steps = [];
    let streamText = "";
    let streamBubble = null;
    const es = new EventSource(`/api/runs/${encodeURIComponent(state.runId)}/stream`);

    const ensureStreamBubble = () => {
      if (!streamBubble) {
        streamBubble = appendToChat(`<div class="msg assistant" id="live-stream"><div class="bubble"></div></div>`);
      }
      return streamBubble.querySelector(".bubble");
    };

    es.onmessage = (event) => {
      let ev;
      try { ev = JSON.parse(event.data); } catch (e) { return; }
      if (ev.type === "step" && ev.step) {
        steps.push(ev.step);
        renderLiveSteps(steps, "running");
      } else if (ev.type === "token" && ev.delta) {
        streamText += ev.delta;
        const b = ensureStreamBubble();
        if (b) b.innerHTML = UI.md(streamText);
        const scroll = $("chat-scroll");
        if (scroll) scroll.scrollTop = scroll.scrollHeight;
      } else if (ev.type === "approval_needed") {
        renderLiveSteps(steps, "aguardando_aprovacao", { tool: ev.tool, args: ev.args });
      } else if (ev.type === "done") {
        es.close();
        const sb = document.getElementById("live-stream");
        if (sb) sb.remove();
        pollRun();
      }
    };

    es.onerror = () => {
      es.close();
      const sb = document.getElementById("live-stream");
      if (sb) sb.remove();
      pollRun();
    };
  }

  async function openSkillEditor() {
    const current = state.skill || "geral";
    let initial = "";
    try {
      const data = await API.get(`/api/skills/${encodeURIComponent(current)}`);
      initial = data.content || "";
    } catch (err) {
      initial = `# ${current}\n> Descrição curta da skill.\n\nInstruções para o agente...\n`;
    }
    const overlay = UI.modal(`
      <h2>Editar ou criar skill</h2>
      <div class="field">
        <label>Nome do arquivo (a-z, 0-9, _ ou -)</label>
        <input class="input" id="skill-name-input" value="${UI.esc(current)}">
      </div>
      <div class="field">
        <label>Conteúdo Markdown</label>
        <textarea class="textarea code" id="skill-content-input" style="min-height:240px">${UI.esc(initial)}</textarea>
      </div>
      <div class="modal-actions">
        <button class="btn" data-close>Cancelar</button>
        <button class="btn btn-primary" id="skill-save-btn">Salvar skill</button>
      </div>`);
    overlay.querySelector("[data-close]").addEventListener("click", () => overlay.remove());
    overlay.querySelector("#skill-save-btn").addEventListener("click", async () => {
      const name = overlay.querySelector("#skill-name-input").value.trim().toLowerCase();
      const content = overlay.querySelector("#skill-content-input").value;
      try {
        await API.put(`/api/skills/${encodeURIComponent(name)}`, { content });
        state.skill = name;
        localStorage.setItem("nexo.skill", name);
        await loadSkills();
        overlay.remove();
        UI.toast(`Skill '${name}' salva.`, "ok");
      } catch (err) {
        UI.toast("Falha ao salvar skill: " + err.message, "err");
      }
    });
  }

  function renderLiveSteps(steps, status, pendingAction) {
    let holder = document.getElementById("live-steps");
    if (!holder) {
      holder = appendToChat(`<div id="live-steps" style="width:100%"></div>`);
    }
    const running = status === "running" || status === "aguardando_aprovacao";
    const header = status === "aguardando_aprovacao"
      ? `<span class="badge">aguardando sua aprovação</span>`
      : running
        ? `<span class="spinner"></span> raciocinando…`
        : `Passo a passo · ${(steps || []).length} etapa(s)`;

    let approvalHtml = "";
    if (status === "aguardando_aprovacao" && pendingAction) {
      approvalHtml = `
        <div class="card" style="margin:10px 12px; border-color: var(--warn);">
          <div class="card-head" style="margin-bottom:8px">
            <strong>Aprovação necessária: <span class="mono">${UI.esc(pendingAction.tool)}</span></strong>
          </div>
          <pre class="pre" style="max-height:140px; margin-bottom:10px">${UI.esc(JSON.stringify(pendingAction.args || {}, null, 2))}</pre>
          <div class="row end">
            <button class="btn btn-sm btn-danger" id="btn-hitl-reject">Recusar</button>
            <button class="btn btn-sm btn-primary" id="btn-hitl-approve">Aprovar execução</button>
          </div>
        </div>`;
    }

    holder.innerHTML = `<details class="steps" ${running ? "open" : ""}>
      <summary class="steps-head">${header}</summary>
      ${UI.stepsBody(steps)}
      ${approvalHtml}
    </details>`;

    if (status === "aguardando_aprovacao" && pendingAction) {
      const btnApprove = document.getElementById("btn-hitl-approve");
      const btnReject = document.getElementById("btn-hitl-reject");
      if (btnApprove) btnApprove.addEventListener("click", () => resolveApproval(true));
      if (btnReject) btnReject.addEventListener("click", () => resolveApproval(false));
    }
  }

  async function resolveApproval(approved) {
    if (!state.runId) return;
    try {
      await API.post(`/api/runs/${encodeURIComponent(state.runId)}/${approved ? "approve" : "reject"}`, {});
      UI.toast(approved ? "Ação aprovada." : "Ação recusada.", approved ? "ok" : "warn");
    } catch (err) {
      UI.toast("Falha ao responder aprovação: " + err.message, "err");
    }
  }

  async function cancelRun() {
    if (!state.runId || !state.running) return;
    try {
      await API.post(`/api/runs/${encodeURIComponent(state.runId)}/cancel`, {});
      UI.toast("Cancelamento solicitado.", "warn");
    } catch (err) {
      UI.toast("Não foi possível cancelar: " + err.message, "err");
    }
  }

  async function exportConversationMarkdown() {
    if (!state.convId) {
      UI.toast("Selecione ou inicie uma conversa primeiro.", "warn");
      return;
    }
    try {
      const data = await API.get(`/api/conversations/${encodeURIComponent(state.convId)}/messages`);
      const conv = data.conversa || { title: "Conversa" };
      const msgs = data.mensagens || [];
      const lines = [`# ${conv.title}\n`, `_Exportado em ${new Date().toLocaleString()}_\n`];
      for (const m of msgs) {
        const who = m.role === "user" ? "Usuário" : "Nexo Local";
        lines.push(`\n## ${who} (${m.created_at || ""})\n\n${m.content}\n`);
      }
      const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${(conv.title || "conversa").toLowerCase().replace(/[^a-z0-9_-]+/g, "_")}.md`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      UI.toast("Falha ao exportar: " + err.message, "err");
    }
  }

  async function pollRun() {
    if (!state.runId) return;
    let run;
    try {
      const data = await API.get(`/api/runs/${encodeURIComponent(state.runId)}`);
      run = data.execucao;
    } catch (err) {
      setBusy(false);
      UI.toast("Perdi contato com a execução: " + err.message, "err");
      return;
    }

    renderLiveSteps(run.steps || [], run.status, run.pending_action);

    if (run.status === "running" || run.status === "aguardando_aprovacao") {
      state.pollTimer = setTimeout(pollRun, 650);
      return;
    }

    setBusy(false);
    const holder = document.getElementById("live-steps");
    if (holder) holder.removeAttribute("id");
    appendToChat(messageHtml({
      role: "assistant",
      content: run.answer || "(sem resposta)",
      created_at: run.finished_at || new Date().toISOString(),
      meta: { demo: !!run.demo, elapsed_ms: run.elapsed_ms, run_id: run.id },
    }));
    refreshConversationList();
    const scroll = $("chat-scroll");
    if (scroll) scroll.scrollTop = scroll.scrollHeight;

    if (run.status !== "ok") {
      UI.toast(`Execução terminou com status: ${run.status}`, run.status === "limite" || run.status === "cancelado" ? "warn" : "err");
    }
  }

  function resumePolling() {
    if (state.runId && state.running) pollRun();
  }

  function setBusy(busy) {
    state.running = busy;
    const button = $("btn-send");
    const stopBtn = $("btn-stop");
    const input = $("msg-input");
    if (button) {
      button.disabled = busy;
      button.textContent = busy ? "…" : "Enviar";
    }
    if (stopBtn) stopBtn.hidden = !busy;
    if (input) input.placeholder = busy
      ? "O agente está trabalhando…"
      : "Pergunte algo…  (Enter envia · Shift+Enter quebra linha)";
    const status = $("chat-status");
    if (status) status.textContent = busy ? "executando" : "";
  }

  async function refreshConversationList() {
    try {
      const data = await API.get("/api/conversations");
      state.convs = data.conversas || [];
      renderConversations();
    } catch (err) { /* silencioso */ }
  }

  window.Views.chat = { title: "Conversar", mount, unmount };
})();
