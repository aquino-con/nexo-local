/* Nexo Local — cliente da API local (sem dependências) */
(function () {
  "use strict";

  class ApiError extends Error {
    constructor(message, status, data) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.data = data;
    }
  }

  async function request(method, path, body) {
    const options = { method, headers: {} };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(path, options);
    } catch (err) {
      throw new ApiError(
        "Não consegui falar com o servidor local. Ele ainda está rodando?",
        0,
        null
      );
    }

    let data = null;
    const text = await response.text();
    if (text) {
      try { data = JSON.parse(text); } catch (e) { data = null; }
    }

    if (!response.ok) {
      const message = (data && (data.erro || data.error)) || `Falha HTTP ${response.status}`;
      throw new ApiError(message, response.status, data);
    }
    return data === null ? {} : data;
  }

  window.API = {
    ApiError,
    get: (path) => request("GET", path),
    post: (path, body) => request("POST", path, body === undefined ? {} : body),
    put: (path, body) => request("PUT", path, body === undefined ? {} : body),
    del: (path) => request("DELETE", path),
  };
})();
