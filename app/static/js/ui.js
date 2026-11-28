/* Nexo Local — utilidades de interface (DOM, markdown, toast, modal) */
(function () {
  "use strict";

  function esc(value) {
    return String(value === undefined || value === null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /** Formatação inline (chamada sempre depois de escapar o texto). */
  function inlineMd(text) {
    let out = esc(text);
    out = out.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    out = out.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    out = out.replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
    );
    return out;
  }

  /** Markdown mínimo e seguro: blocos de código, negrito, itálico, listas, títulos, links. */
  function md(text) {
    const source = String(text === undefined || text === null ? "" : text);
    if (!source.trim()) return "";

    const blocks = [];
    const work = source.replace(/```[a-zA-Z]*\n?([\s\S]*?)```/g, (_, code) => {
      blocks.push(code.replace(/^\n+|\n+$/g, ""));
      return `\n@@BLOCK${blocks.length - 1}@@\n`;
    });

    const out = [];
    let list = null;
    const closeList = () => {
      if (list) { out.push(`</${list}>`); list = null; }
    };

    for (const rawLine of work.split("\n")) {
      const trimmed = rawLine.replace(/\s+$/, "").trim();

      const blockRef = trimmed.match(/^@@BLOCK(\d+)@@$/);
      if (blockRef) {
        closeList();
        out.push(`<pre><code>${esc(blocks[Number(blockRef[1])] || "")}</code></pre>`);
        continue;
      }
      if (!trimmed) { closeList(); out.push(""); continue; }

      const bullet = trimmed.match(/^[-*]\s+(.*)$/);
      if (bullet) {
        if (list !== "ul") { closeList(); out.push("<ul>"); list = "ul"; }
        out.push(`<li>${inlineMd(bullet[1])}</li>`);
        continue;
      }
      const numbered = trimmed.match(/^\d+\.\s+(.*)$/);
      if (numbered) {
        if (list !== "ol") { closeList(); out.push("<ol>"); list = "ol"; }
        out.push(`<li>${inlineMd(numbered[1])}</li>`);
        continue;
      }
      const heading = trimmed.match(/^#{1,4}\s+(.*)$/);
      if (heading) {
        closeList();
        out.push(`<h4>${inlineMd(heading[1])}</h4>`);
        continue;
      }
      closeList();
      out.push(`<p>${inlineMd(trimmed)}</p>`);
    }
    closeList();
    return out.join("\n").replace(/\n{2,}/g, "\n");
  }

  function toast(message, type) {
    const stack = document.getElementById("toast-stack");
    if (!stack) return;
    const node = document.createElement("div");
    node.className = "toast " + (type || "");
    node.textContent = message;
    stack.appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transition = "opacity .25s";
      setTimeout(() => node.remove(), 260);
    }, type === "err" ? 7000 : 4200);
  }

  function modal(html) {
    const root = document.getElementById("modal-root");
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.innerHTML = `<div class="modal" role="dialog" aria-modal="true">${html}</div>`;
    overlay.addEventListener("click", (event) => {
      if (event.target === overlay) overlay.remove();
    });
    document.addEventListener(
      "keydown",
      function onEsc(event) {
        if (event.key === "Escape") { overlay.remove(); document.removeEventListener("keydown", onEsc); }
      }
    );
    root.appendChild(overlay);
    return overlay;
  }

  function confirmDialog(title, text, confirmLabel) {
    return new Promise((resolve) => {
      const overlay = modal(`
        <h2>${esc(title)}</h2>
        <p class="hint">${esc(text)}</p>
        <div class="modal-actions">
          <button class="btn btn-ghost" data-answer="no">Cancelar</button>
          <button class="btn btn-danger" data-answer="yes">${esc(confirmLabel || "Confirmar")}</button>
        </div>`);
      overlay.addEventListener("click", (event) => {
        const answer = event.target.getAttribute("data-answer");
        if (!answer) return;
        overlay.remove();
        resolve(answer === "yes");
      });
    });
  }

  const numberFormat = new Intl.NumberFormat("pt-BR");

  function fmtNumber(value) {
    return typeof value === "number" ? numberFormat.format(value) : String(value);
  }

  function fmtDate(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return String(iso);
    return date.toLocaleString("pt-BR", {
      day: "2-digit", month: "2-digit", year: "2-digit",
      hour: "2-digit", minute: "2-digit",
    });
  }

  function fmtRelative(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    const diff = (Date.now() - date.getTime()) / 1000;
    if (Number.isNaN(diff)) return fmtDate(iso);
    if (diff < 60) return "agora";
    if (diff < 3600) return `${Math.floor(diff / 60)} min`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} h`;
    if (diff < 604800) return `${Math.floor(diff / 86400)} d`;
    return fmtDate(iso);
  }

  function fmtMs(ms) {
    if (typeof ms !== "number") return "—";
    return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
  }

  const STATUS_LABEL = {
    running: "executando",
    ok: "concluído",
    erro: "erro",
    limite: "limite atingido",
    timeout: "tempo esgotado",
    vazio: "sem resposta",
  };

  function statusBadge(status) {
    const cls = status === "ok" ? "badge-ok" : status === "running" ? "badge-info" : "badge-err";
    return `<span class="badge ${cls}">${esc(STATUS_LABEL[status] || status || "?")}</span>`;
  }

  function stepIcon(kind) {
    return { contexto: "◈", ferramenta: "⚙", raciocinio: "✧", resposta: "✓", erro: "!", limite: "⏱" }[kind] || "•";
  }

  function stepsBody(steps) {
    const list = (steps || []).map((step) => {
      const failed = step.ok === false ? " fail" : "";
      const ms = typeof step.ms === "number" ? `<span class="ms">${fmtMs(step.ms)}</span>` : "";
      const detail = step.detalhe ? `<div class="detail">${esc(step.detalhe)}</div>` : "";
      return `<div class="step k-${esc(step.kind || "outro")}${failed}">
        <span class="dot"></span>
        <div>
          <div class="title"><span>${stepIcon(step.kind)}</span> ${esc(step.titulo)} ${ms}</div>
          ${detail}
        </div>
      </div>`;
    }).join("");
    return list || '<div class="step"><span class="dot"></span><div class="title">aguardando…</div></div>';
  }

  function renderSteps(steps, options) {
    const opts = options || {};
    const count = (steps || []).length;
    const title = opts.title || `Passo a passo · ${count} etapa(s)`;
    return `<details class="steps" ${opts.open === false ? "" : "open"}>
      <summary class="steps-head">${esc(title)}</summary>
      ${stepsBody(steps)}
    </details>`;
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    const area = document.createElement("textarea");
    area.value = text;
    document.body.appendChild(area);
    area.select();
    try { document.execCommand("copy"); } finally { area.remove(); }
    return Promise.resolve();
  }

  function downloadJson(filename, data) {
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    setTimeout(() => { URL.revokeObjectURL(url); link.remove(); }, 500);
  }

  window.UI = {
    esc, md, toast, modal, confirmDialog,
    fmtNumber, fmtDate, fmtRelative, fmtMs,
    statusBadge, renderSteps, stepsBody, stepIcon, copyText, downloadJson,
  };
})();
