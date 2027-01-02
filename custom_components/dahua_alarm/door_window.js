/* Dahua All-in-One: the door phone pop-up in its own window, opened by the Windows program.
 * Copyright Guillermo Scarantino. Apache License 2.0.
 *
 * Usa la sesión que Home Assistant ya guardó en este navegador: el programa no tiene ninguna. */
(() => {
  const es = navigator.language.startsWith("es");
  const say = (text, link) => {
    const note = document.getElementById("note");
    note.replaceChildren(text);
    if (link) {
      const a = document.createElement("a");
      a.href = "/";
      a.textContent = link;
      note.append(document.createElement("br"), a);
    }
  };

  let seen = false;
  const over = () => {
    say(es ? "La llamada terminó. Podés cerrar esta ventana." : "The call is over. You can close this window.");
    setTimeout(() => window.close(), 400); // antes sale la última orden (cortar o cerrar)
  };
  const limit = setTimeout(() => !seen && over(), 10000);
  const test = new URLSearchParams(location.search).has("test");

  window.dahuaDoorWindow = {
    /* busy: hay algo para mostrar. Cuando deja de haber, se cierra sola. */
    update(busy) {
      if (busy) {
        seen = true;
        clearTimeout(limit);
      } else if (seen) over();
    },
  };

  class Connection extends EventTarget {
    next = 1;
    waiting = new Map();

    async token() {
      const saved = JSON.parse(localStorage.getItem("hassTokens") || "null");
      if (!saved?.refresh_token) throw new Error("login");
      if (saved.access_token && saved.expires > Date.now() + 60000) return saved.access_token;
      const reply = await fetch("/auth/token", {
        method: "POST",
        body: new URLSearchParams({ client_id: saved.clientId, grant_type: "refresh_token", refresh_token: saved.refresh_token }),
      });
      if (!reply.ok) throw new Error(reply.status < 500 ? "login" : "link");
      return (await reply.json()).access_token;
    }

    async open() {
      const token = await this.token();
      await new Promise((resolve, reject) => {
        const socket = (this.socket = new WebSocket(`${location.origin.replace("http", "ws")}/api/websocket`));
        socket.onmessage = ({ data }) => {
          for (const msg of [JSON.parse(data)].flat()) {
            if (msg.type === "auth_required") socket.send(JSON.stringify({ type: "auth", access_token: token }));
            else if (msg.type === "auth_ok") {
              this.live = socket;
              resolve();
            }
            else if (msg.type === "auth_invalid") reject(new Error("login"));
            else this.receive(msg);
          }
        };
        socket.onclose = () => {
          reject(new Error("link"));
          for (const item of this.waiting.values()) item.reject?.(new Error("link"));
          this.waiting.clear();
          if (this.live !== socket) return; // no llegó a entrar: insiste quien la abrió
          this.live = undefined;
          this.dispatchEvent(new Event("disconnected"));
          this.retry();
        };
      });
      const again = this.started;
      this.started = true;
      if (again) this.dispatchEvent(new Event("ready"));
    }

    retry() {
      setTimeout(() => this.open().catch((err) => (err.message === "login" ? login() : this.retry())), 2000);
    }

    receive(msg) {
      const item = this.waiting.get(msg.id);
      if (!item) return;
      if (msg.type === "event") return item.onEvent?.(msg.event);
      if (msg.success) item.resolve(msg.result);
      else item.reject(msg.error);
      if (!item.onEvent || !msg.success) this.waiting.delete(msg.id);
    }

    send(message, onEvent) {
      const id = this.next++;
      return new Promise((resolve, reject) => {
        if (this.socket?.readyState !== 1) return reject(new Error("link"));
        this.waiting.set(id, { resolve, reject, onEvent });
        this.socket.send(JSON.stringify({ id, ...message }));
      }).then((result) => (onEvent ? () => this.stop(id) : result));
    }

    async stop(id) {
      this.waiting.delete(id);
      await this.send({ type: "unsubscribe_events", subscription: id });
    }

    sendMessagePromise(message) {
      return this.send(message);
    }

    subscribeMessage(onEvent, message) {
      return this.send(message, onEvent);
    }
  }

  const login = () => {
    clearTimeout(limit);
    say(es ? "Están tocando, pero en este navegador no está abierta tu sesión." : "Someone is at the door, but you are not signed in on this browser.",
      es ? "Entrar a Home Assistant" : "Sign in to Home Assistant");
  };

  const conn = new Connection();
  const start = async () => {
    for (;;) {
      try {
        await conn.open();
        return { conn };
      } catch (err) {
        if (err.message === "login") {
          login();
          return new Promise(() => {});
        }
        await new Promise((resolve) => setTimeout(resolve, 2000));
      }
    }
  };
  window.hassConnection = test ? new Promise(() => {}) : start();
  if (test) {
    window.addEventListener("load", () => {
      const wait = setInterval(() => {
        if (!window.dahuaDoor) return;
        clearInterval(wait);
        seen = true;
        window.dahuaDoor.test(es ? "Portero (prueba)" : "Door phone (test)");
      }, 50);
    });
  }
})();
