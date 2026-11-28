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
              <select class="select" id="skill-select" style="max-width: 260px; padding: 5px 9px; font-size: .82rem;"></select>
              <div class="spacer"></div>
              <span class="hint" id="chat-status"></span>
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
      pollRun();
      refreshConversationList();
    } catch (err) {
      setBusy(false);
      UI.toast("Falha ao enviar: " + err.message, "err");
      appendToChat(`<div class="msg assistant"><div class="bubble">Não consegui enviar: ${UI.esc(err.message)}</div></div>`);
    }
  }

  function renderLiveSteps(steps, status) {
    let holder = document.getElementById("live-steps");
    if (!holder) {
      holder = appendToChat(`<div id="live-steps" style="width:100%"></div>`);
    }
    const running = status === "running";
    const header = running
      ? `<span class="spinner"></span> raciocinando…`
      : `Passo a passo · ${(steps || []).length} etapa(s)`;
    holder.innerHTML = `<details class="steps" ${running ? "open" : ""}>
      <summary class="steps-head">${header}</summary>
      ${UI.stepsBody(steps)}
    </details>`;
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

    renderLiveSteps(run.steps || [], run.status);

    if (run.status === "running") {
      state.pollTimer = setTimeout(pollRun, 700);
      return;
    }

    setBusy(false);
    const holder = document.getElementById("live-steps");
    if (holder) holder.removeAttribute("id");
    appendToChat(messageHtml({
      role: "assistant",
      content: run.answer || "(sem resposta)",
      created_at: run.finished_at || new Date().toISOString(),
      meta: { demo: !!run.demo, elapsed_ms: run.elapsed_ms },
    }));
    refreshConversationList();
    const scroll = $("chat-scroll");
    if (scroll) scroll.scrollTop = scroll.scrollHeight;

    if (run.status !== "ok") {
      UI.toast(`Execução terminou com status: ${run.status}`, run.status === "limite" ? "warn" : "err");
    }
  }

  function resumePolling() {
    if (state.runId && state.running) pollRun();
  }

  function setBusy(busy) {
    state.running = busy;
    const button = $("btn-send");
    const input = $("msg-input");
    if (button) {
      button.disabled = busy;
      button.textContent = busy ? "…" : "Enviar";
    }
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
