/* Dahua All-in-One: door phone settings, administrators only.
 * Copyright Guillermo Scarantino. Apache License 2.0. */
(() => {
  if (customElements.get("dahua-door-panel")) return;

  const TEXTS = {
    es: {
      title: "Portero",
      menu: "Menú",
      intro: "Acá se elige quién recibe el aviso cuando tocan el portero, en qué dispositivos y quién puede abrir la puerta. Solo lo ve un administrador.",
      users: "Usuarios",
      user: "Usuario",
      alert: "Recibe el aviso",
      door: "Puede abrir la puerta",
      admin: "Administrador",
      users_note: "El permiso para abrir vale en todo Home Assistant: la ventana, el botón, los paneles y los scripts. Hablar por la cámara del portero y cortar la llamada pide \"Recibe el aviso\". Las automatizaciones pueden abrir y cortar igual.",
      devices: "Dispositivos",
      device: "Dispositivo",
      shows: "Muestra el aviso",
      sound: "Suena",
      here: "Este dispositivo",
      online: "Abierto ahora",
      seen: (when) => `Visto el ${when}`,
      name: "Nombre del dispositivo",
      when: "Cuándo avisa",
      when_open: "Solo con el navegador abierto",
      when_always: "Siempre, con el programa",
      pc_missing: "Falta instalarlo: abrí Home Assistant en esa PC y seguí el cartel de abajo.",
      pc_on: (pc) => `Programa en escucha en ${pc}`,
      pc_off: (pc) => `Programa sin conexión en ${pc}`,
      pc_drop: "Desconectar el programa",
      forget: "Quitar de la lista",
      devices_note: "Cada navegador o app aparece solo en la lista la primera vez que abre Home Assistant, con el aviso apagado. En el celular donde ya usás DMSS conviene dejarlo apagado. Avisa con Home Assistant abierto, aunque esté minimizado. En una PC con Windows también podés elegir que avise siempre, con un programa.",
      no_devices: "Todavía no hay dispositivos.",
      test: "Probar en este dispositivo",
      test_wait: "Sale en 5 segundos. Podés minimizar la ventana para probar también eso.",
      test_name: "Portero (prueba)",
      log: "Registro de llamadas",
      empty: "Todavía no hay llamadas.",
      failed: "No se pudo guardar. Probá de nuevo.",
      auto: "una automatización",
      result: {
        ringing: () => "Están tocando",
        answered: (who) => `Atendió ${who}`,
        declined: (who) => `Cortó ${who}`,
        missed: () => "Nadie atendió",
        elsewhere: () => "Atendida o cortada fuera de Home Assistant",
        restarted: () => "Home Assistant se reinició durante la llamada",
        opened: (who) => `Abrió la puerta ${who}`,
      },
      opened: (who) => `. Abrió la puerta ${who}`,
    },
    en: {
      title: "Door phone",
      menu: "Menu",
      intro: "Choose who gets the alert when someone rings, on which devices, and who can open the door. Only administrators see this.",
      users: "Users",
      user: "User",
      alert: "Gets the alert",
      door: "Can open the door",
      admin: "Administrator",
      users_note: "Permission to open applies across Home Assistant: the pop-up, the button, dashboards and scripts. Talking through the door phone camera and hanging up need \"Gets the alert\". Automations can always open and hang up.",
      devices: "Devices",
      device: "Device",
      shows: "Shows the alert",
      sound: "Rings",
      here: "This device",
      online: "Open now",
      seen: (when) => `Last seen ${when}`,
      name: "Device name",
      when: "When it alerts",
      when_open: "Only with the browser open",
      when_always: "Always, with the program",
      pc_missing: "Not installed yet: open Home Assistant on that PC and follow the message at the bottom.",
      pc_on: (pc) => `Program listening on ${pc}`,
      pc_off: (pc) => `Program not connected on ${pc}`,
      pc_drop: "Disconnect the program",
      forget: "Remove from the list",
      devices_note: "Every browser or app is added to the list the first time it opens Home Assistant, with the alert off. On a phone that already uses DMSS it is best left off. It alerts while Home Assistant is open, even if minimised. On a Windows PC you can also choose to always be alerted, with a program.",
      no_devices: "No devices yet.",
      test: "Test on this device",
      test_wait: "It will show in 5 seconds. You can minimise the window to test that too.",
      test_name: "Door phone (test)",
      log: "Call log",
      empty: "No calls yet.",
      failed: "It could not be saved. Try again.",
      auto: "an automation",
      result: {
        ringing: () => "Ringing",
        answered: (who) => `Answered by ${who}`,
        declined: (who) => `Hung up by ${who}`,
        missed: () => "No answer",
        elsewhere: () => "Answered or hung up outside Home Assistant",
        restarted: () => "Home Assistant restarted during the call",
        opened: (who) => `Door opened by ${who}`,
      },
      opened: (who) => `. Door opened by ${who}`,
    },
  };

  const CSS = `
    :host { display: block; min-height: 100vh; background: var(--primary-background-color, #fafafa); color: var(--primary-text-color, #212121);
      font: 16px/1.45 var(--ha-font-family-body, Roboto, system-ui, sans-serif); --dim: var(--secondary-text-color, #5f6368);
      --line: var(--divider-color, #ddd); --focus: var(--primary-color, #1a73e8); }
    * { box-sizing: border-box; min-width: 0; }
    header { position: sticky; top: 0; z-index: 1; display: flex; align-items: center; gap: 8px; min-height: 56px; padding: 0 12px;
      background: var(--app-header-background-color, var(--primary-color, #1a73e8)); color: var(--app-header-text-color, #fff); }
    h1 { font-size: 20px; font-weight: 400; margin: 0 8px; }
    h2 { font-size: 18px; font-weight: 500; margin: 0 0 8px; }
    main { max-width: 1000px; margin: auto; padding: 16px; display: grid; gap: 16px; }
    section { background: var(--ha-card-background, var(--card-background-color, #fff)); border: 1px solid var(--line); border-radius: 12px; padding: 16px; }
    p { margin: 0; }
    .dim, small { color: var(--dim); font-size: 14px; }
    section > p { margin-top: 12px; }
    small { display: block; line-height: 1.3; overflow-wrap: break-word; }
    table { width: 100%; border-collapse: collapse; }
    th { font-weight: 500; font-size: 14px; color: var(--dim); line-height: 1.2; padding: 4px; }
    td { border-top: 1px solid var(--line); text-align: center; padding: 4px; }
    th:first-child, td:first-child { text-align: start; overflow-wrap: break-word; }
    label { display: grid; place-items: center; min-height: 48px; cursor: pointer; }
    input[type="checkbox"] { width: 22px; height: 22px; margin: 0; accent-color: var(--focus); }
    input[type="text"] { font: inherit; color: inherit; background: none; border: 1px solid transparent; border-bottom-color: var(--line);
      border-radius: 6px; width: 100%; min-height: 40px; padding: 4px 6px; margin-inline-start: -6px; }
    button { font: inherit; color: inherit; cursor: pointer; border: 0; min-height: 44px; min-width: 44px; border-radius: 12px; background: none; }
    select { font: inherit; font-size: 14px; color: inherit; background: var(--card-background-color, #fff); border: 1px solid var(--line);
      border-radius: 8px; min-height: 40px; max-width: 100%; padding: 4px 6px; margin: 6px 0; }
    .text { color: var(--focus); font-size: 14px; padding: 0; text-align: start; }
    .go { background: var(--focus); color: var(--text-primary-color, #fff); padding: 0 16px; margin-top: 12px; }
    :focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
    ul { list-style: none; margin: 0; padding: 0; }
    li { border-top: 1px solid var(--line); padding: 10px 4px; display: flex; gap: 14px; }
    li:first-child { border: 0; }
    li span:first-child { flex: none; color: var(--dim); font-variant-numeric: tabular-nums; }
    .bad { color: var(--error-color, #c62828); }
    @media (max-width: 480px) { main { padding: 8px; } section { padding: 12px; } th { font-size: 13px; } }`;

  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (key === "checked") node.checked = value;
      else if (value !== undefined) node.setAttribute(key, value);
    }
    node.append(...children.filter((child) => child !== undefined));
    return node;
  };

  class DoorPanel extends HTMLElement {
    set hass(hass) {
      const first = !this._hass;
      this._hass = hass;
      if (first) this.start();
    }

    get t() {
      return String(this._hass.language).startsWith("es") ? TEXTS.es : TEXTS.en;
    }

    connectedCallback() {
      if (this._hass) this.start();
    }

    disconnectedCallback() {
      clearInterval(this.timer);
    }

    start() {
      if (!this.shadowRoot) {
        const { t } = this;
        this.body = el("main");
        this.attachShadow({ mode: "open" }).append(
          el("style", {}, CSS),
          el("header", {},
            el("button", { type: "button", "aria-label": t.menu,
              onclick: () => this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true })) }, "☰"),
            el("h1", {}, t.title)),
          this.body
        );
      }
      clearInterval(this.timer);
      this.timer = setInterval(() => document.hidden || this.load(), 5000);
      this.load();
    }

    async load(change) {
      const turn = (this.turn = (this.turn || 0) + 1);
      try {
        const data = await this._hass.callWS(change ? { type: "dahua_alarm/door_config_set", ...change } : { type: "dahua_alarm/door_config" });
        if (turn !== this.turn) return;
        this.error = false;
        const text = JSON.stringify(data);
        if (text === this.shown && !change) return;
        // No se redibuja mientras se está escribiendo un nombre.
        if (!change && this.shadowRoot.activeElement?.matches('[type="text"], select')) return;
        this.shown = text;
        this.draw(data);
      } catch {
        if (turn === this.turn && change) {
          this.error = true;
          this.shown = "";
          this.load();
        }
      }
    }

    when(seconds) {
      return new Date(seconds * 1000).toLocaleString(this._hass.language, {
        day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", timeZone: this.zone,
      });
    }

    get zone() {
      const { locale, config } = this._hass;
      return locale?.time_zone === "server" ? config?.time_zone : undefined;
    }

    draw(data) {
      const { t } = this;
      const focus = this.shadowRoot.activeElement?.id;
      const check = (kind, item, key, label) => el("td", {}, el("label", {}, el("input", {
        type: "checkbox", id: `${kind}-${item.id}-${key}`, checked: item[key], "aria-label": `${item.name}: ${label}`,
        onchange: (event) => this.load({ kind, target: item.id, [key]: event.target.checked }),
      })));
      const heads = (...names) => el("thead", {}, el("tr", {}, ...names.map((name) => el("th", {}, name))));
      const mine = window.dahuaDoor?.device();
      const devices = data.devices.map((item) => {
        const where = [item.id === mine ? t.here : undefined, item.user, item.online ? t.online : t.seen(this.when(item.seen))];
        return el("tr", {},
          el("td", {},
            el("input", { type: "text", id: `device-${item.id}-name`, value: item.name, maxlength: "60", "aria-label": t.name,
              onchange: (event) => this.load({ kind: "device", target: item.id, name: event.target.value }),
              onkeydown: (event) => event.key === "Enter" && event.target.blur() }),
            el("small", {}, where.filter(Boolean).join(" · ")),
            ...(item.windows && item.alert ? this.program(item) : [])),
          check("device", item, "alert", t.shows),
          check("device", item, "sound", t.sound),
          el("td", {}, item.online ? "" : el("button", { type: "button", "aria-label": `${t.forget}: ${item.name}`, title: t.forget,
            onclick: () => this.load({ kind: "device", target: item.id, forget: true }) }, "✕")));
      });
      const people = (item) => [item.user || (item.result === "opened" ? t.auto : ""), item.device].filter(Boolean).join(", ");
      const log = data.log.map((item) => {
        const opened = item.opened.map((who) => who || t.auto).join(", ");
        const door = data.doors.length > 1 ? `${item.door}: ` : "";
        return el("li", {}, el("span", {}, this.when(item.at)),
          el("span", {}, `${door}${t.result[item.result](people(item))}${opened ? t.opened(opened) : ""}`));
      });
      this.waiting = this.waiting || el("p", { class: "dim", role: "status" });
      this.body.replaceChildren(
        el("p", { class: "dim" }, t.intro),
        ...(this.error ? [el("p", { class: "bad", role: "alert" }, t.failed)] : []),
        el("section", {}, el("h2", {}, t.users),
          el("table", {}, heads(t.user, t.alert, t.door), el("tbody", {}, ...data.users.map((item) =>
            el("tr", {}, el("td", {}, item.name, ...(item.admin ? [el("small", {}, t.admin)] : [])),
              check("user", item, "alert", t.alert), check("user", item, "door", t.door))))),
          el("p", { class: "dim" }, t.users_note)),
        el("section", {}, el("h2", {}, t.devices),
          devices.length ? el("table", {}, heads(t.device, t.shows, t.sound, ""), el("tbody", {}, ...devices)) : el("p", {}, t.no_devices),
          el("p", { class: "dim" }, t.devices_note),
          el("button", { type: "button", class: "go", id: "test", onclick: () => this.test() }, t.test), this.waiting),
        el("section", {}, el("h2", {}, t.log), log.length ? el("ul", {}, ...log) : el("p", {}, t.empty))
      );
      if (focus) this.shadowRoot.getElementById(focus)?.focus();
    }

    /* "Siempre" es solo para Windows: el programa queda en escucha con el navegador cerrado. */
    program(item) {
      const { t } = this;
      const change = (key, value) => this.load({ kind: "device", target: item.id, [key]: value });
      const pick = el("select", { id: `device-${item.id}-always`, "aria-label": `${item.name}: ${t.when}`,
        onchange: (event) => change("always", event.target.value === "1") },
        el("option", { value: "0" }, t.when_open), el("option", { value: "1" }, t.when_always));
      pick.value = item.always ? "1" : "0";
      const nodes = [pick];
      if (item.always) nodes.push(el("small", {}, !item.pc ? t.pc_missing : item.listening ? t.pc_on(item.pc) : t.pc_off(item.pc)));
      if (item.pc) nodes.push(el("button", { type: "button", class: "text", onclick: () => change("unpair", true) }, t.pc_drop));
      return nodes;
    }

    async test() {
      const { t } = this;
      if ("Notification" in window && Notification.permission === "default") await Notification.requestPermission().catch(() => {});
      this.waiting.textContent = t.test_wait;
      setTimeout(() => {
        this.waiting.textContent = "";
        window.dahuaDoor?.test(t.test_name);
      }, 5000);
    }
  }
  customElements.define("dahua-door-panel", DoorPanel);
})();
