/* Nexo Local — shell da aplicação: roteador por hash, boot e status global */
(function () {
  "use strict";

  const ROUTES = ["chat", "conhecimento", "ferramentas", "execucoes", "sistema", "ajuda"];

  const App = {
    state: { health: null, route: "chat", skills: [] },
    current: null,

    async boot() {
      bindShell();
      await this.refreshHealth();
      this.route();
      window.addEventListener("hashchange", () => this.route());
    },

    async refreshHealth() {
      try {
        const health = await API.get("/api/health");
        this.state.health = health;
        applyHealth(health);
      } catch (err) {
        applyHealth(null);
        UI.toast("Servidor local indisponível: " + err.message, "err");
      }
    },

    route() {
      const raw = (location.hash || "").replace(/^#\/?/, "").split("?")[0];
      const route = ROUTES.includes(raw) ? raw : "chat";
      if (raw !== route) location.hash = "#/" + route;

      const view = window.Views && window.Views[route];
      if (!view) return;

      if (this.current && typeof this.current.unmount === "function") {
        try { this.current.unmount(); } catch (err) { /* noop */ }
      }

      this.state.route = route;
      document.getElementById("page-title").textContent = view.title || route;
      document.querySelectorAll(".nav-item").forEach((item) => {
        item.classList.toggle("active", item.getAttribute("data-route") === route);
      });

      const container = document.getElementById("view");
      container.classList.remove("no-pad");
      container.innerHTML = "";
      container.scrollTop = 0;

      try {
        view.mount(container, this.state);
      } catch (err) {
        console.error(err);
        container.innerHTML = `<div class="empty">Erro ao montar a tela: ${UI.esc(err.message)}</div>`;
      }
      this.current = view;
      closeMobileMenu();
    },
  };

  function applyHealth(health) {
    const modelLine = document.getElementById("model-line");
    const badgeDemo = document.getElementById("badge-demo");
    const badgeModel = document.getElementById("badge-model");
    const pill = document.getElementById("offline-pill");

    if (!health) {
      if (modelLine) modelLine.textContent = "servidor offline";
      if (badgeModel) badgeModel.textContent = "sem conexão";
      if (pill) {
        pill.innerHTML = '<span class="dot" style="background:var(--danger)"></span> servidor parado';
        pill.style.color = "var(--danger)";
      }
      return;
    }

    if (modelLine) {
      modelLine.textContent = health.demo
        ? "modo demonstração · sem modelo"
        : `${health.backend || "local"} · ${health.model || ""}`;
    }
    if (badgeDemo) badgeDemo.hidden = !health.demo;
    if (badgeModel) {
      badgeModel.hidden = !!health.demo;
      badgeModel.textContent = health.backend || "local";
    }
    if (pill) {
      pill.innerHTML = '<span class="dot"></span> 100% offline';
      pill.style.color = "";
    }
  }

  function bindShell() {
    const toggle = document.getElementById("menu-toggle");
    if (toggle) {
      toggle.addEventListener("click", () => {
        document.getElementById("sidebar").classList.toggle("open");
      });
    }
    document.querySelectorAll(".nav-item").forEach((item) => {
      item.addEventListener("click", closeMobileMenu);
    });
    window.addEventListener("error", (event) => {
      if (event.message) UI.toast("Erro na interface: " + event.message, "err");
    });
  }

  function closeMobileMenu() {
    const sidebar = document.getElementById("sidebar");
    if (sidebar) sidebar.classList.remove("open");
  }

  window.App = App;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => App.boot());
  } else {
    App.boot();
  }
})();
