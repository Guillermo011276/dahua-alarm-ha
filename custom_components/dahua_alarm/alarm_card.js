/* Dahua All-in-One: alarm card with its own keypad.
 * Copyright Guillermo Scarantino. Apache License 2.0. */
(() => {
  if (window.dahuaAlarmCard) return;
  window.dahuaAlarmCard = true;

  const TEXTS = {
    es: {
      name: "Alarma Dahua",
      about: "Armar y desarmar todas las áreas, con teclado propio y aviso de lo que quedó abierto.",
      house: "Toda la casa",
      away: "Ausente",
      home: "En casa",
      disarm: "Desarmar",
      armed_away: "Armada ausente",
      armed_home: "Armada en casa",
      armed_night: "Armada de noche",
      armed_custom_bypass: "Armada personalizada",
      mixed: "Armada, con modos distintos",
      disarmed: "Desarmada",
      ready: "Lista para armar",
      disarmed_ready: "Desarmada, lista para armar",
      not_ready: (list) => `Desarmada. Revisar: ${list}`,
      partial: (list, many) => `Parcial: falta${many ? "n" : ""} ${list}`,
      triggered: "¡Disparada!",
      triggered_in: (list) => `¡Disparada! ${list}`,
      offline: "Sin conexión",
      offline_in: (list) => `Sin conexión: ${list}`,
      sending: "Enviando…",
      and: " y ",
      more: (n) => ` y ${n} más`,
      empty: "No hay áreas de alarma para mostrar.",
      readonly: "Solo lectura: falta el código en las opciones de la integración.",
      title: { away: "Activar ausente: ", home: "Activar en casa: ", disarm: "Desarmar: " },
      enter: "Poné el código",
      left: (n) => (n === 1 ? "Te queda 1 intento." : `Te quedan ${n} intentos.`),
      wrong: "Código incorrecto.",
      wrong_last: "Código incorrecto. Tercer error.",
      locked: "Bloqueado",
      why_time: "Demasiados códigos incorrectos. Probá de nuevo en:",
      why_full: "Demasiados códigos incorrectos.",
      how_time: "Mientras tanto, desarmá desde DMSS, el llavero o el teclado físico. Armar sí se puede.",
      how_full: "Para desarmar y liberarlo, usá DMSS, el llavero o el teclado físico. Armar sí se puede.",
      still_locked: "Activada sin código. El teclado sigue bloqueado para desarmar.",
      locked_change: "con el teclado bloqueado no se puede cambiar un área armada",
      done: { away: "Ya se activó desde otro lado.", home: "Ya se activó desde otro lado.", disarm: "Ya se desarmó desde otro lado." },
      failed: "no se pudo cambiar",
      no_link: "Home Assistant no contestó. Probá de nuevo.",
      not_allowed: "Tu usuario no tiene permiso para esto.",
      close: "Cerrar",
      show: "Mostrar el código",
      code: "Código",
      delete: "Borrar",
      accept: "Aceptar",
      f_title: "Nombre",
      f_entities: "Áreas (vacío = todas)",
      f_show_areas: "Mostrar cada área por separado",
    },
    en: {
      name: "Dahua alarm",
      about: "Arm and disarm every area, with its own keypad and a warning about what is open.",
      house: "Whole house",
      away: "Away",
      home: "Home",
      disarm: "Disarm",
      armed_away: "Armed away",
      armed_home: "Armed home",
      armed_night: "Armed night",
      armed_custom_bypass: "Armed custom",
      mixed: "Armed, in different modes",
      disarmed: "Disarmed",
      ready: "Ready to arm",
      disarmed_ready: "Disarmed, ready to arm",
      not_ready: (list) => `Disarmed. Check: ${list}`,
      partial: (list) => `Partly armed: ${list} still off`,
      triggered: "Triggered!",
      triggered_in: (list) => `Triggered! ${list}`,
      offline: "Not connected",
      offline_in: (list) => `Not connected: ${list}`,
      sending: "Sending…",
      and: " and ",
      more: (n) => ` and ${n} more`,
      empty: "There are no alarm areas to show.",
      readonly: "Read only: the code is missing in the integration options.",
      title: { away: "Arm away: ", home: "Arm home: ", disarm: "Disarm: " },
      enter: "Enter the code",
      left: (n) => (n === 1 ? "1 attempt left." : `${n} attempts left.`),
      wrong: "Wrong code.",
      wrong_last: "Wrong code. Third error.",
      locked: "Locked",
      why_time: "Too many wrong codes. Try again in:",
      why_full: "Too many wrong codes.",
      how_time: "Meanwhile, disarm from DMSS, the keyfob or the physical keypad. You can still arm.",
      how_full: "To disarm and release it, use DMSS, the keyfob or the physical keypad. You can still arm.",
      still_locked: "Armed without a code. The keypad is still locked for disarming.",
      locked_change: "an armed area cannot be changed while the keypad is locked",
      done: { away: "Already armed from somewhere else.", home: "Already armed from somewhere else.", disarm: "Already disarmed from somewhere else." },
      failed: "could not be changed",
      no_link: "Home Assistant did not answer. Try again.",
      not_allowed: "Your user is not allowed to do this.",
      close: "Close",
      show: "Show the code",
      code: "Code",
      delete: "Delete",
      accept: "OK",
      f_title: "Name",
      f_entities: "Areas (empty = all)",
      f_show_areas: "Show each area separately",
    },
  };
  const textsFor = (hass) =>
    String(hass?.language || navigator.language).startsWith("es") ? TEXTS.es : TEXTS.en;

  const SHIELD = "M12 1 3 5v6c0 5.5 3.8 10.7 9 12 5.2-1.3 9-6.5 9-12V5z";
  const ICONS = {
    off: SHIELD,
    on: SHIELD + "M12 7a2 2 0 0 1 2 2v1.5h1V16H9v-5.5h1V9a2 2 0 0 1 2-2",
    part: "M12 1 3 5v6c0 5.5 3.8 10.7 9 12zm1.5 2.9v16.7C17 19 19.5 15.2 19.5 11V6.5z",
    warn: SHIELD + "m-1.3 5h2.6v7.5h-2.6zM10.7 15.5h2.6V18h-2.6z",
    alarm: SHIELD + "m-1.3 5h2.6v7.5h-2.6zM10.7 15.5h2.6V18h-2.6z",
    away: "M18 9h-1V7A5 5 0 0 0 7 7v2H6a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-9a2 2 0 0 0-2-2M9 7a3 3 0 0 1 6 0v2H9z",
    home: "M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z",
    disarm: SHIELD + "m0 2.2 7 3.1V11c0 4.5-3 8.7-7 9.9-4-1.2-7-5.4-7-9.9V6.3z",
    eye: "M12 5C6 5 2 12 2 12s4 7 10 7 10-7 10-7-4-7-10-7m0 11a4 4 0 1 1 0-8 4 4 0 0 1 0 8m0-6a2 2 0 1 0 0 4 2 2 0 0 0 0-4",
    del: "M22 4H8L1 12l7 8h14a1 1 0 0 0 1-1V5a1 1 0 0 0-1-1m-3.5 11.1-1.4 1.4L14 13.4l-3.1 3.1-1.4-1.4 3.1-3.1-3.1-3.1 1.4-1.4L14 10.6l3.1-3.1 1.4 1.4-3.1 3.1z",
    go: "m9 16.2-4.2-4.2-1.4 1.4L9 19 21 7l-1.4-1.4z",
    lock: "M12 2a5 5 0 0 0-5 5v3H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1V7a5 5 0 0 0-5-5m0 2a3 3 0 0 1 3 3v3H9V7a3 3 0 0 1 3-3",
  };

  /* Nombres, motivos y títulos entran siempre como texto, nunca como HTML. */
  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
    node.append(...children.filter((child) => child !== undefined && child !== ""));
    return node;
  };
  const icon = (name) => {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const path = document.createElementNS(ns, "path");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    path.setAttribute("fill-rule", "evenodd");
    path.setAttribute("d", ICONS[name]);
    svg.append(path);
    return svg;
  };

  const COLORS = `
    --ink: var(--primary-text-color, #212121);
    --dim: var(--secondary-text-color, #5f6368);
    --line: var(--divider-color, #d9dde1);
    --face: var(--ha-card-background, var(--card-background-color, #fff));
    --key: color-mix(in srgb, var(--ink) 9%, transparent);
    --ok: var(--success-color, #2e8b33);
    --part: var(--warning-color, #c65a00);
    --bad: var(--error-color, #c62828);
    --off: var(--secondary-text-color, #747a81);
    --focus: var(--primary-color, #1a73e8);`;

  const CARD_CSS = `
    :host { display: block; ${COLORS} }
    * { box-sizing: border-box; min-width: 0; }
    button { font: inherit; color: inherit; cursor: pointer; border: 0; min-height: 44px; }
    button:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
    .panel { display: grid; gap: 12px; padding: 16px; container-type: inline-size;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 200px), 1fr)); }
    .area { border: 1px solid var(--line); border-radius: 16px; padding: 12px; --c: var(--off); color: var(--ink);
      display: flex; flex-direction: column; justify-content: space-between; gap: 12px; }
    .all { grid-column: 1 / -1; padding: 16px; }
    .on { --c: var(--ok); }
    .part, .warn { --c: var(--part); }
    .alarm { --c: var(--bad); }
    .part, .warn, .alarm { border-color: var(--c); background: color-mix(in srgb, var(--c) 12%, transparent); }
    .top { display: flex; gap: 12px; align-items: center; }
    .top svg { width: 32px; height: 32px; flex: none; fill: var(--c); }
    .all .top svg { width: 44px; height: 44px; }
    .top b { display: block; font-weight: 500; line-height: 1.25; overflow-wrap: anywhere; }
    .all b { font-size: 20px; }
    .state { display: block; font-size: 14px; font-weight: 500; line-height: 1.3; overflow-wrap: anywhere;
      color: color-mix(in srgb, var(--c) 75%, var(--ink)); }
    .part .state, .warn .state { color: color-mix(in srgb, var(--c) 50%, var(--ink)); }
    .all .state { font-size: 16px; }
    .modes { display: flex; background: var(--key); border-radius: 12px; }
    .modes button { flex: 1; padding: 6px 4px; display: grid; place-items: center; gap: 2px; font-size: 13px;
      line-height: 1.2; background: none; border-radius: 12px; }
    .modes svg { width: 22px; height: 22px; fill: currentColor; }
    .modes [aria-pressed="true"] { background: var(--c); color: var(--text-primary-color, #fff); }
    .warn .modes [aria-pressed="true"] { background: var(--off); }
    .note { grid-column: 1 / -1; color: var(--dim); margin: 0; }`;

  const PAD_CSS = `
    :host { ${COLORS} }
    * { box-sizing: border-box; min-width: 0; }
    dialog { border: 0; padding: 20px; border-radius: 24px; width: min(360px, 94vw); max-height: 96dvh; overflow: auto;
      background: var(--card-background-color, #fff); color: var(--ink); box-shadow: 0 12px 48px #0007;
      font: 16px/1.5 var(--ha-font-family-body, Roboto, system-ui, sans-serif); }
    dialog:focus { outline: 0; }
    dialog::backdrop { background: #0009; }
    button { font: inherit; color: inherit; cursor: pointer; border: 0; min-height: 44px; background: var(--key); }
    button:focus-visible, input:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
    .head { display: flex; justify-content: space-between; gap: 8px; align-items: start; }
    h2 { margin: 0; font-size: 20px; line-height: 1.2; overflow-wrap: anywhere; }
    .close { width: 44px; flex: none; font-size: 22px; background: none; margin: -8px -8px 0 0; }
    .box { display: flex; align-items: center; border: 2px solid var(--line); border-radius: 14px; height: 60px;
      margin: 12px 0 6px; padding-inline-start: 44px; }
    .digits { flex: 1; display: flex; justify-content: center; gap: 10px; font-size: 30px; font-weight: 500; overflow: hidden; }
    .digits i { font-style: normal; width: 18px; text-align: center; }
    input { flex: 1; font: inherit; font-size: 22px; text-align: center; border: 0; background: none; color: inherit; height: 100%; }
    input:focus-visible { outline: 0; }
    .box:has(input:focus-visible) { border-color: var(--focus); }
    .eye { width: 44px; background: none; }
    .eye svg { width: 22px; fill: var(--dim); vertical-align: middle; }
    .eye[aria-pressed="true"] svg { fill: var(--focus); }
    .msg { min-height: 44px; font-size: 15px; line-height: 1.35; text-align: center; display: grid; place-items: center;
      border-radius: 10px; padding: 4px 8px; }
    .bad .box { border-color: var(--bad); color: var(--bad); animation: shake .35s; }
    .bad .msg { background: color-mix(in srgb, var(--bad) 12%, transparent); font-weight: 500;
      color: color-mix(in srgb, var(--bad) 80%, var(--ink)); }
    @keyframes shake { 25% { transform: translateX(-8px); } 50% { transform: translateX(7px); } 75% { transform: translateX(-4px); } }
    .keys { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 10px; }
    .keys button { height: 58px; font-size: 26px; font-weight: 500; border-radius: 18px; touch-action: manipulation; user-select: none; }
    .keys button.hit, .keys button:active { background: var(--focus); color: var(--text-primary-color, #fff); }
    .keys svg { width: 28px; height: 28px; fill: currentColor; vertical-align: middle; }
    .keys .go { background: var(--ok); color: var(--text-primary-color, #fff); }
    .keys .del { color: var(--bad); }
    .text .keys { grid-template-columns: 1fr; }
    .text .keys button:not(.go) { display: none; }
    .lock { display: none; text-align: center; padding: 12px 0 4px; }
    .lock svg { width: 56px; fill: var(--bad); }
    .lock p { margin: 8px 0 0; }
    .how { color: var(--dim); }
    .clock { font-size: 52px; font-weight: 700; line-height: 1.15; color: var(--bad); font-variant-numeric: tabular-nums; }
    .full .clock { font-size: 40px; }
    .locked .lock { display: block; }
    .locked .box, .locked .msg, .locked .keys { display: none; }
    @media (max-height: 600px) {
      .keys button { height: 46px; } .box { height: 50px; } .keys { gap: 7px; } dialog { padding: 14px 20px; }
    }
    @media (prefers-reduced-motion: reduce) { * { animation: none !important; } }`;

  const MAX = 32;

  /* Teclado del código. `send(code)` contesta undefined si el código sirvió, o la clave del error. */
  class Keypad {
    constructor({ title, t, text, keypad, send }) {
      Object.assign(this, { t, text, keypad, send });
      this.code = [];
      this.bad = "";
      this.host = el("div");
      const root = this.host.attachShadow({ mode: "open" });
      this.digits = text
        ? el("input", { type: "password", autocomplete: "one-time-code", "aria-label": t.code, oninput: () => this.clean() })
        : el("div", { class: "digits", role: "img", "aria-label": t.code });
      this.eye = el("button", { class: "eye", type: "button", "aria-pressed": "false", "aria-label": t.show, onclick: () => this.peek() }, icon("eye"));
      this.msg = el("div", { class: "msg", role: "status" });
      this.keys = el("div", { class: "keys" }, ...[1, 2, 3, 4, 5, 6, 7, 8, 9, "del", 0, "go"].map((k) => this.key(String(k))));
      this.why = el("p");
      this.clock = el("div", { class: "clock" });
      this.how = el("p", { class: "how" });
      this.dialog = el(
        "dialog",
        { tabindex: "-1", "aria-labelledby": "what" },
        el("div", { class: "head" }, el("h2", { id: "what" }, title),
          el("button", { class: "close", type: "button", "aria-label": t.close, onclick: () => this.close() }, "✕")),
        el("div", { class: "box" }, this.digits, this.eye),
        this.msg,
        this.keys,
        el("div", { class: "lock" }, icon("lock"), this.why, this.clock, this.how)
      );
      const style = el("style");
      style.textContent = PAD_CSS;
      root.append(style, this.dialog);
      this.dialog.addEventListener("close", () => this.close());
      this.onKey = (event) => this.typed(event);
    }

    key(k) {
      const label = { del: this.t.delete, go: this.t.accept }[k];
      const node = el(
        "button",
        { type: "button", "data-k": k, class: label ? k : "", ...(label ? { "aria-label": label } : {}), onclick: () => this.press(k) },
        label ? icon(k) : k
      );
      return node;
    }

    open() {
      document.body.append(this.host);
      this.dialog.showModal();
      (this.text ? this.digits : this.dialog).focus();
      // En "window" y antes que nadie: ninguna otra parte de la pantalla se queda con la tecla.
      window.addEventListener("keydown", this.onKey, true);
      this.timer = setInterval(() => this.draw(), 100);
      this.draw();
    }

    close() {
      if (this.closed) return;
      this.closed = true;
      clearInterval(this.timer);
      clearTimeout(this.wait);
      window.removeEventListener("keydown", this.onKey, true);
      this.code = [];
      if (this.text) this.digits.value = "";
      this.host.remove();
      this.onclose?.();
    }

    typed(event) {
      if (event.ctrlKey || event.altKey || event.metaKey) return;
      // Si se abrió otro cartel encima, las teclas son de ese.
      const focused = document.activeElement;
      if (focused && focused !== document.body && focused !== this.host) return;
      const inside = this.host.shadowRoot.activeElement;
      if (event.key === "Enter" && (inside === this.eye || inside?.className === "close")) return;
      // event.code sirve también para el numérico con Bloq Num apagado.
      const digit = /^Numpad(\d)$/.exec(event.code) || /^(\d)$/.exec(event.key);
      const key = event.key === "Enter" ? "go" : this.text ? "" : digit ? digit[1] : /^(Backspace|Delete)$/.test(event.key) ? "del" : "";
      if (key) {
        event.preventDefault();
        if (!event.repeat || key === "del") this.press(key, true);
      }
      if (event.key !== "Escape" && event.key !== "Tab") event.stopPropagation();
    }

    press(key, flash) {
      if (this.busy || this.keypad.locked) return;
      if (this.bad && key !== "go") this.clean(true);
      if (key === "go") this.accept();
      else if (key === "del") this.code.pop();
      else if (this.code.length < MAX) this.code.push({ v: key, t: Date.now() + 1000 });
      if (flash) {
        const node = this.keys.querySelector(`[data-k="${key}"]`);
        node.classList.add("hit");
        setTimeout(() => node.classList.remove("hit"), 130);
      }
      this.draw();
    }

    clean(empty) {
      clearTimeout(this.wait);
      this.bad = "";
      if (empty) this.code = [];
      this.draw();
    }

    async accept() {
      const code = this.text ? this.digits.value : this.code.map((d) => d.v).join("");
      if (!code || this.bad) return;
      this.busy = true;
      const error = await this.send(code);
      this.busy = false;
      if (this.closed) return;
      if (!error) return this.close();
      const { t, keypad } = this;
      this.code.forEach((d) => (d.t = 0));
      const wrong = error === "wrong_code" || error === "invalid_code";
      const last = error === "code_locked" || error === "code_locked_full";
      this.bad = wrong ? `${t.wrong} ${t.left(keypad.attempts)}` : last ? t.wrong_last : t[error] || t.no_link;
      this.draw();
      this.wait = setTimeout(() => {
        if (this.text) this.digits.value = "";
        this.clean(true);
      }, last ? 900 : 2200);
    }

    peek() {
      const on = this.eye.getAttribute("aria-pressed") !== "true";
      this.eye.setAttribute("aria-pressed", String(on));
      if (this.text) this.digits.type = on ? "text" : "password";
      this.draw();
    }

    draw() {
      const { t, keypad } = this;
      // El tercer error se ve un momento antes de pasar a la pantalla de bloqueo.
      const locked = keypad.locked && !this.bad;
      const name = [this.text && "text", this.bad && "bad", locked && "locked", locked && keypad.full && "full"].filter(Boolean).join(" ");
      if (this.dialog.className !== name) this.dialog.className = name;
      const put = (node, value) => {
        if (node.textContent !== value) node.textContent = value;
      };
      if (locked) {
        if (this.code.length) this.code = [];
        put(this.why, keypad.full ? t.why_full : t.why_time);
        put(this.how, keypad.full ? t.how_full : t.how_time);
        const s = Math.max(0, Math.ceil((keypad.until - Date.now()) / 1000));
        const pad = (n) => String(n).padStart(2, "0");
        put(this.clock, keypad.full ? t.locked : s >= 3600 ? "1:00:00" : `${pad(Math.floor(s / 60))}:${pad(s % 60)}`);
        return;
      }
      put(this.msg, this.bad || (keypad.attempts < 3 ? t.left(keypad.attempts) : t.enter));
      if (this.text) return;
      const shown = this.eye.getAttribute("aria-pressed") === "true";
      const now = Date.now();
      const view = this.code.slice(-8).map((d) => (shown || d.t > now ? d.v : "●"));
      if (this.view !== view.join()) {
        this.view = view.join();
        this.digits.replaceChildren(...view.map((v) => el("i", {}, v)));
      }
    }
  }

  const areasOf = (hass, config) => {
    if (config.entities?.length) return config.entities;
    return Object.keys(hass.states)
      .filter((id) => id.startsWith("alarm_control_panel.") && hass.entities?.[id]?.platform === "dahua_alarm" && !hass.entities[id].hidden)
      .sort();
  };

  class DahuaAlarmCard extends HTMLElement {
    static getStubConfig() {
      return {};
    }

    static getConfigForm() {
      const t = () => textsFor(document.querySelector("home-assistant")?.hass);
      return {
        schema: [
          { name: "title", selector: { text: {} } },
          {
            name: "entities",
            selector: { entity: { multiple: true, filter: { integration: "dahua_alarm", domain: "alarm_control_panel" } } },
          },
          { name: "show_areas", default: true, selector: { boolean: {} } },
        ],
        computeLabel: (field) => t()[`f_${field.name}`],
      };
    }

    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      const style = el("style");
      style.textContent = CARD_CSS;
      this._panel = el("div", { class: "panel" });
      this._card = el("ha-card", {}, this._panel);
      this.shadowRoot.append(style, this._card);
      this._sending = new Map(); // área -> hora en que se deja de esperar
      this._keypad = { locked: false, full: false, arm_free: false, attempts: 3, until: 0 };
    }

    setConfig(config) {
      if (config.entities !== undefined && !(Array.isArray(config.entities) && config.entities.every((id) => typeof id === "string"))) {
        throw new Error("entities: list of alarm_control_panel entities");
      }
      this._config = config;
      this._seen = undefined;
      if (this._hass) this.hass = this._hass;
    }

    set hass(hass) {
      this._hass = hass;
      if (!this._config) return;
      this._t = textsFor(hass);
      this._ids = areasOf(hass, this._config);
      if (this.isConnected) this._follow();
      this._render();
      this._already();
    }

    /* Con el teclado abierto, lo que se iba a pedir ya lo hicieron desde el llavero, DMSS u otra pantalla. */
    _already() {
      const pad = this._pad;
      if (!pad || pad.busy) return;
      const value = { away: "armed_away", home: "armed_home", disarm: "disarmed" }[pad.mode];
      if (!pad.ids.every((id) => this._hass.states[id]?.state === value)) return;
      pad.close();
      this._toast(this._t.done[pad.mode]);
    }

    connectedCallback() {
      if (this._hass && this._config) this._follow();
    }

    disconnectedCallback() {
      this._leave();
      this._pad?.close();
    }

    getCardSize() {
      return 3 + (this._config?.show_areas === false ? 0 : 2 * Math.ceil((this._ids?.length || 0) / 2));
    }

    getGridOptions() {
      return { columns: 12, min_columns: 6 };
    }

    /* Estado del teclado para este usuario: lo manda la integración, con cada cambio. */
    async _follow() {
      const key = this._ids.join();
      if (this._following === key || !key) return;
      this._leave();
      this._following = key;
      const { connection } = this._hass;
      const mine = (this._turn = {});
      const receive = (msg) => {
        if (this._turn !== mine) return;
        this._keypad = { ...msg, until: Date.now() + msg.seconds * 1000 };
        if (this._pad) this._pad.keypad = this._keypad;
        clearTimeout(this._unlock);
        // Los bloqueos con tiempo terminan solos.
        if (msg.locked && !msg.full) {
          this._unlock = setTimeout(() => {
            Object.assign(this._keypad, { locked: false, arm_free: false });
          }, msg.seconds * 1000);
        }
      };
      // Al reiniciar, Home Assistant acepta pantallas antes de cargar la integración: se insiste.
      const subscribe = async () => {
        const turn = (this._attempt = {});
        for (let i = 0; i < 60 && this._turn === mine && this._attempt === turn; i++) {
          try {
            const stop = await connection.subscribeMessage(receive, { type: "dahua_alarm/keypad", entity_ids: key.split(",") }, { resubscribe: false });
            if (this._turn === mine && this._attempt === turn) this._stop = stop;
            else stop().catch(() => {});
            return;
          } catch (err) {
            if (err?.code !== "unknown_command") return;
            await new Promise((resolve) => setTimeout(resolve, 5000));
          }
        }
      };
      connection.addEventListener("ready", subscribe);
      this._unready = () => connection.removeEventListener("ready", subscribe);
      subscribe();
    }

    _leave() {
      this._turn = this._following = undefined;
      clearTimeout(this._unlock);
      this._unready?.();
      this._stop?.()?.catch?.(() => {});
      this._stop = this._unready = undefined;
    }

    _areas() {
      const now = Date.now();
      return this._ids.map((id) => {
        const state = this._hass.states[id];
        const value = state?.state;
        const device = this._hass.devices?.[this._hass.entities?.[id]?.device_id];
        const deviceName = device?.name_by_user || device?.name;
        let name = state?.attributes.friendly_name || id;
        // "Central Patio" -> "Patio": en la tarjeta alcanza con el área.
        if (deviceName && name.startsWith(`${deviceName} `)) name = name.slice(deviceName.length + 1);
        return {
          id,
          name,
          value: !state || value === "unavailable" || value === "unknown" ? "offline" : value,
          open: [...new Set([...(state?.attributes.blockers_away || []), ...(state?.attributes.blockers_home || [])])],
          checked: Array.isArray(state?.attributes.blockers_away),
          writable: Boolean(state?.attributes.supported_features),
          text: state?.attributes.code_format === "text",
          sending: (this._sending.get(id) || 0) > now,
        };
      });
    }

    _join(list, max = 3) {
      const { and, more } = this._t;
      if (list.length > max) return list.slice(0, max).join(", ") + more(list.length - max);
      return list.length < 2 ? list.join("") : list.slice(0, -1).join(", ") + and + list.at(-1);
    }

    /* [aspecto, texto, modo marcado]. Verde = armada, gris = desarmada y lista, naranja = para mirar. */
    _one(area) {
      const t = this._t;
      const mode = { armed_away: "away", armed_home: "home", disarmed: "disarm" }[area.value] || "";
      if (area.sending) return ["off", t.sending, mode];
      if (area.value === "offline") return ["warn", t.offline, ""];
      if (area.value === "triggered") return ["alarm", t.triggered, ""];
      if (area.value !== "disarmed") return ["on", t[area.value] || area.value, mode];
      if (area.open.length) return ["warn", this._join(area.open), mode];
      return ["off", area.checked ? t.ready : t.disarmed, mode];
    }

    _total(areas) {
      const t = this._t;
      if (areas.length === 1) return this._one(areas[0]);
      const names = (list) => this._join(list.map((area) => area.name));
      const triggered = areas.filter((area) => area.value === "triggered");
      if (triggered.length) return ["alarm", t.triggered_in(names(triggered)), ""];
      if (areas.some((area) => area.sending)) return ["off", t.sending, ""];
      const offline = areas.filter((area) => area.value === "offline");
      if (offline.length) return ["warn", offline.length === areas.length ? t.offline : t.offline_in(names(offline)), ""];
      const off = areas.filter((area) => area.value === "disarmed");
      if (off.length === areas.length) {
        const open = off.filter((area) => area.open.length).map((area) => `${area.name} (${this._join(area.open, 2)})`);
        if (open.length) return ["warn", t.not_ready(this._join(open, 2)), "disarm"];
        return ["off", off.every((area) => area.checked) ? t.disarmed_ready : t.disarmed, "disarm"];
      }
      if (off.length) return ["part", t.partial(names(off), off.length > 1), ""];
      const values = new Set(areas.map((area) => area.value));
      return values.size === 1 ? this._one(areas[0]) : ["on", t.mixed, ""];
    }

    _render() {
      const areas = this._areas();
      const t = this._t;
      const house = this._config.title || (areas.length === 1 ? areas[0].name : t.house);
      const rows = areas.length
        ? [{ name: house, view: this._total(areas), ids: areas.map((area) => area.id), all: true }]
        : [];
      if (areas.length > 1 && this._config.show_areas !== false) {
        rows.push(...areas.map((area) => ({ name: area.name, view: this._one(area), ids: [area.id] })));
      }
      const writable = new Set(areas.filter((area) => area.writable).map((area) => area.id));
      const seen = JSON.stringify([rows, [...writable], t === TEXTS.es]);
      if (seen === this._seen) return;
      this._seen = seen;
      const focused = this.shadowRoot.activeElement?.dataset.focus;
      this._panel.replaceChildren(
        ...rows.map((row, i) => this._row(row, i, row.ids.filter((id) => writable.has(id)))),
        ...(areas.length ? [] : [el("p", { class: "note" }, t.empty)]),
        // Sin conexión tampoco hay controles, pero no es por falta de código.
        ...(areas.length && !writable.size && areas.some((area) => area.value !== "offline") ? [el("p", { class: "note" }, t.readonly)] : [])
      );
      if (focused) this._panel.querySelector(`[data-focus="${focused}"]`)?.focus();
    }

    _row({ name, view: [look, text, mode], all }, i, ids) {
      const t = this._t;
      const buttons = ids.length
        ? el(
            "div",
            { class: "modes" },
            ...["away", "home", "disarm"].map((m) =>
              el(
                "button",
                {
                  type: "button",
                  "data-focus": `${i}-${m}`,
                  "aria-pressed": String(mode === m),
                  "aria-label": `${name}: ${t[m]}`,
                  title: t[m],
                  onclick: () => mode !== m && this._ask(name, ids, m),
                },
                icon(m),
                all ? t[m] : ""
              )
            )
          )
        : undefined;
      return el(
        "div",
        { class: `area ${look} ${all ? "all" : ""}` },
        el("div", { class: "top" }, icon(look), el("div", {}, el("b", {}, name), el("span", { class: "state" }, text))),
        buttons
      );
    }

    async _ask(name, ids, mode) {
      if (this._pad) return;
      const t = this._t;
      if (mode !== "disarm" && this._keypad.arm_free) {
        // Bloqueado se puede armar, sin código.
        const error = await this._order(ids, mode, "", true);
        if (error) this._toast(t[error] || t.no_link);
        return;
      }
      const pad = new Keypad({
        title: t.title[mode] + name,
        t,
        text: this._areas().some((area) => ids.includes(area.id) && area.text),
        keypad: this._keypad,
        send: (code) => this._order(ids, mode, code),
      });
      Object.assign(pad, { ids, mode, onclose: () => (this._pad = undefined) });
      this._pad = pad;
      pad.open();
    }

    /* La integración contesta enseguida si el código sirve y, después, cómo quedó cada área. */
    async _order(ids, mode, code, free) {
      const t = this._t;
      let stop;
      let done;
      const wait = (until) => {
        ids.forEach((id) => (until ? this._sending.set(id, until) : this._sending.delete(id)));
        this._render();
      };
      const finish = (results) => {
        done = true;
        stop?.()?.catch?.(() => {});
        wait(0);
        const names = Object.fromEntries(this._areas().map((area) => [area.id, area.name]));
        const errors = Object.entries(results || {})
          .filter(([, result]) => !result.ok && !result.asked)
          .map(([id, { error }]) => `${names[id] || id}: ${t[error] || error || t.failed}`);
        if (errors.length) this._toast(errors.join(". "));
        else if (free && Object.values(results || {}).some((result) => result.ok)) this._toast(t.still_locked);
      };
      try {
        stop = await this._hass.connection.subscribeMessage(
          (msg) => finish(msg.results),
          { type: "dahua_alarm/alarm_set", entity_ids: ids, mode, ...(code ? { code } : {}) },
          { resubscribe: false }
        );
      } catch (err) {
        return { unauthorized: "not_allowed" }[err?.code] || err?.code || "no_link";
      }
      if (done) stop().catch(() => {});
      else {
        wait(Date.now() + 30000);
        setTimeout(() => !done && this._render(), 30100);
      }
      return undefined;
    }

    _toast(message) {
      this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
    }
  }

  // Este archivo puede correr antes que Home Assistant, que al arrancar cambia el registro de
  // elementos: lo anotado antes se pierde. Se espera a que exista la pantalla principal.
  customElements.whenDefined("home-assistant").then(() => {
    if (!window.customElements.get("dahua-alarm-card")) window.customElements.define("dahua-alarm-card", DahuaAlarmCard);
  });
  const t = textsFor();
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "dahua-alarm-card", name: t.name, description: t.about, preview: true });
})();
