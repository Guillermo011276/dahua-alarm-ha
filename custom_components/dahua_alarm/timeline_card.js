/* Dahua All-in-One: recordings timeline card.
 * Copyright Guillermo Scarantino. Apache License 2.0. */
(() => {
  if (window.dahuaTimelineCard) return;
  window.dahuaTimelineCard = true;

  const TEXTS = {
    es: {
      name: "Grabaciones Dahua",
      about: "La barra del día de cada cámara del grabador, con los eventos marcados. Tocás y se reproduce desde ahí.",
      camera: "Cámara",
      day: "Día",
      before: "Día anterior",
      after: "Día siguiente",
      bar: "Línea de tiempo. Flechas para mover, Enter para reproducir.",
      span: { 86400: "24 h", 21600: "6 h", 3600: "1 h", 600: "10 min" },
      zoom: "Ver",
      motion: "Movimiento",
      person: "Persona",
      vehicle: "Vehículo",
      pet: "Mascota",
      line: "Cruce de línea",
      region: "Intrusión",
      other: "Otro aviso",
      recorded: "Grabado",
      none: "Sin grabación",
      hint: "Tocá la barra para ver desde ahí.",
      loading: "Cargando el día…",
      opening: (time) => `Abriendo desde las ${time}…`,
      paused: (time) => `En pausa a las ${time}.`,
      go_on: "Seguir",
      back: "Evento anterior",
      next: "Evento siguiente",
      less: "30 segundos antes",
      more: "30 segundos después",
      no_more: "No hay más eventos para ese lado en este día.",
      last: "Llegaste a lo último que hay grabado.",
      empty_day: "No hay nada grabado en este día.",
      no_cameras: "No hay cámaras de un grabador para mostrar.",
      no_recorder: "El grabador no contestó.",
      no_link: "Home Assistant no contestó.",
      no_video: "El grabador no mandó el video de esa hora.",
      slow: "El video no aparece. Si la cámara graba en H.265, puede que este navegador no lo admita.",
      retry: "Reintentar",
      f_title: "Título",
      f_camera: "Cámara con la que abre (su nombre, vacío = la primera)",
    },
    en: {
      name: "Dahua recordings",
      about: "The day of each camera of the recorder as a bar, with its events marked. Tap to play from there.",
      camera: "Camera",
      day: "Day",
      before: "Previous day",
      after: "Next day",
      bar: "Timeline. Arrows to move, Enter to play.",
      span: { 86400: "24 h", 21600: "6 h", 3600: "1 h", 600: "10 min" },
      zoom: "Show",
      motion: "Motion",
      person: "Person",
      vehicle: "Vehicle",
      pet: "Pet",
      line: "Line crossing",
      region: "Intrusion",
      other: "Other alert",
      recorded: "Recorded",
      none: "Not recorded",
      hint: "Tap the bar to play from there.",
      loading: "Loading the day…",
      opening: (time) => `Opening from ${time}…`,
      paused: (time) => `Paused at ${time}.`,
      go_on: "Resume",
      back: "Previous event",
      next: "Next event",
      less: "30 seconds back",
      more: "30 seconds forward",
      no_more: "There are no more events that way on this day.",
      last: "You reached the end of what is recorded.",
      empty_day: "Nothing was recorded on this day.",
      no_cameras: "There are no recorder cameras to show.",
      no_recorder: "The recorder did not answer.",
      no_link: "Home Assistant did not answer.",
      no_video: "The recorder did not send the video of that time.",
      slow: "The video does not appear. If the camera records in H.265, this browser may not support it.",
      retry: "Try again",
      f_title: "Title",
      f_camera: "Camera to open with (its name, empty = the first one)",
    },
  };
  const textsFor = (hass) =>
    String(hass?.language || navigator.language).startsWith("es") ? TEXTS.es : TEXTS.en;

  const DAY = 86400;
  const SPANS = [DAY, 21600, 3600, 600];
  const MIN_SPAN = 120;
  /* Como en los grabadores: verde grabado, amarillo movimiento, azul inteligencia artificial. */
  const GREEN = "#2e9e44";
  const YELLOW = "#f5b800";
  const BLUE = "#1e78e6";
  const RED = "#e53935";
  const KINDS = { other: YELLOW, motion: YELLOW, line: BLUE, region: BLUE, pet: BLUE, vehicle: BLUE, person: BLUE };
  const SKIPPED = 5; // segundos que el reproductor de Home Assistant se saltea al abrir
  const LEAD = 5; // segundos que se ven antes de un evento
  const SLOW = 30000;
  const PAUSE = 15000; // en pausa, el video en vivo de Home Assistant se pierde: se corta y se retoma

  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
    node.append(...children.filter((child) => child !== undefined && child !== ""));
    return node;
  };
  const two = (n) => String(n).padStart(2, "0");
  const clock = (s, short) => {
    const t = Math.max(0, Math.min(DAY, Math.floor(s)));
    return `${two(Math.floor(t / 3600))}:${two(Math.floor(t / 60) % 60)}${short ? "" : `:${two(t % 60)}`}`;
  };
  const addDays = (day, n) => {
    const [y, m, d] = day.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
  };

  const CSS = `
    :host { display: block; --ink: var(--primary-text-color, #212121); --dim: var(--secondary-text-color, #5f6368);
      --line: var(--divider-color, #d9dde1); --key: color-mix(in srgb, var(--ink) 9%, transparent);
      --focus: var(--primary-color, #1a73e8); }
    * { box-sizing: border-box; min-width: 0; }
    .all { display: grid; gap: 12px; padding: 16px; color: var(--ink); }
    h2 { margin: 0; font-size: 20px; font-weight: 500; line-height: 1.25; overflow-wrap: anywhere; }
    .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    button, select, input { font: inherit; color: inherit; background: var(--key); border: 0; border-radius: 12px;
      min-height: 44px; padding: 6px 12px; }
    select { flex: 1 1 140px; } option { color: #212121; background: #fff; }
    input { color-scheme: light dark; flex: 0 1 auto; }
    button { cursor: pointer; } button:disabled { opacity: .4; cursor: default; }
    :is(button, select, input, canvas):focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
    .days { display: flex; gap: 4px; flex: 1 1 220px; } .days input { flex: 1; } .days button { flex: none; width: 44px; padding: 0; }
    .screen { position: relative; aspect-ratio: 16 / 9; background: #000; color: #fff; border-radius: 12px; overflow: hidden;
      display: grid; place-items: center; }
    .screen ha-hls-player { position: absolute; inset: 0; width: 100%; height: 100%; }
    .cover { z-index: 1; display: grid; gap: 12px; justify-items: center; text-align: center; padding: 16px; max-width: 100%; }
    .cover p { margin: 0; background: #000a; border-radius: 8px; padding: 4px 10px; } .cover button { background: #fff; color: #212121; }
    .cover:empty { display: none; }
    canvas { display: block; width: 100%; height: 76px; touch-action: pan-y; cursor: pointer; border-radius: 6px; }
    .under { height: 1.5em; line-height: 1.5; overflow: hidden; font-size: 15px; color: var(--dim); font-variant-numeric: tabular-nums; }
    .spread { justify-content: space-between; }
    .pick { display: flex; background: var(--key); border-radius: 12px; }
    .pick button { background: none; padding: 6px 10px; } .pick [aria-pressed="true"] { background: var(--focus); color: var(--text-primary-color, #fff); }
    .legend button { display: inline-flex; gap: 8px; align-items: center; font-size: 14px; min-height: 36px; }
    .legend i { width: 12px; height: 12px; border-radius: 3px; flex: none; }
    .legend [aria-pressed="false"] { opacity: .5; text-decoration: line-through; }
    [hidden] { display: none !important; }`;

  /* El reproductor de Home Assistant se baja recién cuando una pantalla lo usa: crear una tarjeta con video lo trae. */
  let loading;
  const loadPlayer = () => {
    if (customElements.get("ha-hls-player")) return Promise.resolve();
    loading ||= (async () => {
      const helpers = await window.loadCardHelpers?.();
      helpers?.createCardElement({ type: "picture-entity", entity: "camera.none", camera_view: "live" });
      await customElements.whenDefined("ha-hls-player");
    })();
    return loading;
  };

  class DahuaTimelineCard extends HTMLElement {
    static getStubConfig() {
      return {};
    }

    static getConfigForm() {
      const t = () => textsFor(document.querySelector("home-assistant")?.hass);
      return {
        schema: [
          { name: "title", selector: { text: {} } },
          { name: "camera", selector: { text: {} } },
        ],
        computeLabel: (field) => t()[`f_${field.name}`],
      };
    }

    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._view = [0, DAY];
      this._off = new Set(); // avisos que no se quieren ver
      this._fingers = new Map();
      this._ask = 0; // pedidos del día: vale el último
      this._key = (event) => this._typed(event);
      this._hide = () => this._hidden();
      this._ready = () => this._reconnected();
    }

    setConfig(config) {
      for (const key of ["title", "camera"]) {
        if (config[key] !== undefined && typeof config[key] !== "string") throw new Error(`${key}: text`);
      }
      this._config = config;
      if (this._built) this._heading();
    }

    set hass(hass) {
      const first = !this._hass;
      this._hass = hass;
      this._t = textsFor(hass);
      if (this._player) this._player.hass = hass;
      if (first && this.isConnected) this._start();
    }

    connectedCallback() {
      if (this._hass) this._start();
    }

    disconnectedCallback() {
      this._stop();
      this._on = false;
      this._ask++;
      clearInterval(this._timer);
      this._size?.disconnect();
      document.removeEventListener("visibilitychange", this._hide);
      this._link?.removeEventListener("ready", this._ready);
    }

    getCardSize() {
      return 8;
    }

    getGridOptions() {
      return { columns: 12, min_columns: 6 };
    }

    _start() {
      if (this._on) return;
      this._on = true;
      if (!this._built) this._build();
      this._link = this._hass.connection;
      this._link.addEventListener("ready", this._ready);
      document.addEventListener("visibilitychange", this._hide);
      this._size = new ResizeObserver(() => this._draw());
      this._size.observe(this._bar);
      this._timer = setInterval(() => this._tick(), 250);
      this._load();
    }

    _build() {
      this._built = true;
      const t = this._t;
      const button = (label, text, onclick) => el("button", { type: "button", "aria-label": label, title: label, onclick }, text);
      this._title = el("h2");
      this._camera = el("select", { "aria-label": t.camera, onchange: () => this._pick(this._cameras[this._camera.value]) });
      this._date = el("input", { type: "date", "aria-label": t.day, onchange: () => this._date.value && this._open(this._date.value) });
      this._before = button(t.before, "‹", () => this._open(addDays(this._day, -1)));
      this._after = button(t.after, "›", () => this._open(addDays(this._day, 1)));
      this._cover = el("div", { class: "cover", role: "status" });
      this._screen = el("div", { class: "screen" }, this._cover);
      this._bar = el("canvas", { tabindex: "0", role: "slider", "aria-label": t.bar, "aria-valuemin": "0", "aria-valuemax": String(DAY) });
      this._under = el("div", { class: "under" });
      this._legend = el("div", { class: "row legend" });
      this._zooms = SPANS.map((span) => el("button", { type: "button", onclick: () => this._zoom(span) }, t.span[span]));
      const style = el("style");
      style.textContent = CSS;
      this.shadowRoot.append(
        style,
        el("ha-card", {}, el("div", { class: "all" },
          this._title,
          el("div", { class: "row" }, this._camera, el("div", { class: "days" }, this._before, this._date, this._after)),
          this._screen,
          el("div", {}, this._bar, this._under),
          el("div", { class: "row spread" },
            el("div", { class: "row" },
              button(t.back, "⏮", () => this._step(-1)), button(t.less, "−30 s", () => this._skip(-30)),
              button(t.more, "+30 s", () => this._skip(30)), button(t.next, "⏭", () => this._step(1))),
            el("div", { class: "pick", role: "group", "aria-label": t.zoom }, ...this._zooms)),
          this._legend))
      );
      this._heading();
      const bar = this._bar;
      bar.addEventListener("keydown", this._key);
      bar.addEventListener("wheel", (event) => this._wheel(event), { passive: false });
      bar.addEventListener("pointerdown", (event) => this._down(event));
      bar.addEventListener("pointermove", (event) => this._move(event));
      bar.addEventListener("pointerup", (event) => this._up(event));
      bar.addEventListener("pointercancel", (event) => this._fingers.delete(event.pointerId));
      bar.addEventListener("pointerleave", () => this._fingers.size || this._tell());
    }

    _heading() {
      this._title.textContent = this._config?.title || "";
      this._title.hidden = !this._config?.title;
    }

    /* Mensaje sobre el video, con un botón si hay algo para hacer. */
    _say(text, label, action) {
      this._cover.replaceChildren(
        ...(text ? [el("p", {}, text)] : []),
        ...(label ? [el("button", { type: "button", onclick: action }, label)] : [])
      );
    }

    // --- Cámaras y día ---

    async _load() {
      const t = this._t;
      let found;
      // Al reiniciar, Home Assistant acepta pantallas antes de cargar la integración: se insiste.
      for (let i = 0; i < 60 && this._on; i++) {
        try {
          found = (await this._hass.callWS({ type: "dahua_alarm/timeline_cameras" })).cameras;
          if (found.length || i > 5) break;
        } catch (err) {
          if (err?.code !== "unknown_command") return this._say(t.no_link, t.retry, () => this._load());
        }
        if (!found?.length) this._say(t.loading);
        await new Promise((resolve) => setTimeout(resolve, 5000));
      }
      if (!this._on) return;
      this._cameras = found || [];
      if (!this._cameras.length) return this._say(t.no_cameras, t.retry, () => this._load());
      this._camera.replaceChildren(
        ...this._cameras.map((camera, i) => el("option", { value: String(i) }, camera.recorder ? `${camera.recorder} · ${camera.name}` : camera.name))
      );
      const same = (camera) => this._cam && camera.entry_id === this._cam.entry_id && camera.channel === this._cam.channel;
      const wanted = String(this._config?.camera || "").trim().toLowerCase();
      this._pick(this._cameras.find(same) || this._cameras.find((camera) => wanted && camera.name.toLowerCase() === wanted) || this._cameras[0]);
    }

    _pick(camera) {
      this._cam = camera;
      this._camera.value = String(this._cameras.indexOf(camera));
      this._date.min = camera.oldest || "";
      return this._open(this._day);
    }

    /* Abre un día. Con `quiet` solo actualiza lo que se ve. */
    async _open(day, quiet) {
      const t = this._t;
      const ask = ++this._ask;
      if (!quiet) {
        this._stop();
        this._data = this._at = this._pos = undefined;
        this._say(t.loading);
        this._paint();
      }
      let data;
      try {
        const { entry_id, channel } = this._cam;
        data = await this._hass.callWS({ type: "dahua_alarm/timeline_day", entry_id, channel, ...(day ? { day } : {}) });
      } catch (err) {
        if (ask === this._ask && !quiet) {
          this._day = day || this._day;
          this._say(t[err?.code] || t.no_link, t.retry, () => this._open(day));
        }
        return false;
      }
      if (ask !== this._ask) return false;
      this._data = data;
      this._day = data.day;
      this._loaded = Date.now();
      this._date.value = data.day;
      this._date.max = data.today;
      this._before.disabled = Boolean(this._cam.oldest) && data.day <= this._cam.oldest;
      this._after.disabled = data.day >= data.today;
      if (!quiet) this._say(data.recorded.length ? t.hint : t.empty_day);
      this._paint();
      return true;
    }

    _reconnected() {
      if (this._play) this._halt();
      if (this._cameras?.length && this._day) this._open(this._day, true);
      else this._load();
    }

    // --- Barra ---

    _paint() {
      const t = this._t;
      this._legend.replaceChildren(
        ...Object.keys(KINDS).reverse().filter((kind) => this._data?.marks[kind]?.length).map((kind) => {
          const dot = el("i");
          dot.style.background = KINDS[kind];
          return el("button", {
            type: "button",
            "aria-pressed": String(!this._off.has(kind)),
            onclick: () => {
              if (!this._off.delete(kind)) this._off.add(kind);
              this._paint();
            },
          }, dot, `${t[kind]} ${this._data.marks[kind].length}`);
        })
      );
      const span = this._view[1] - this._view[0];
      this._zooms.forEach((node, i) => node.setAttribute("aria-pressed", String(Math.abs(span - SPANS[i]) < 1)));
      this._tell();
      this._draw();
    }

    _draw() {
      const bar = this._bar;
      const width = bar.clientWidth;
      const height = bar.clientHeight;
      if (!width) return;
      const ratio = window.devicePixelRatio || 1;
      if (bar.width !== Math.round(width * ratio) || bar.height !== Math.round(height * ratio)) {
        bar.width = Math.round(width * ratio);
        bar.height = Math.round(height * ratio);
      }
      const g = bar.getContext("2d");
      g.setTransform(ratio, 0, 0, ratio, 0, 0);
      g.clearRect(0, 0, width, height);
      const ink = getComputedStyle(this).color;
      const [from, to] = this._view;
      const x = (s) => ((s - from) / (to - from)) * width;
      const top = 8;
      const tall = height - 30;
      const fill = (spans, color, least) => {
        g.fillStyle = color;
        for (const [a, b] of spans || []) {
          if (b < from || a > to) continue;
          g.fillRect(x(a), top, Math.max(least, x(b) - x(a)), tall);
        }
      };
      g.globalAlpha = 0.12;
      fill([[0, DAY]], ink, 0);
      g.globalAlpha = 1;
      fill(this._data?.recorded, GREEN, 1);
      for (const [kind, color] of Object.entries(KINDS)) {
        if (!this._off.has(kind)) fill(this._data?.marks[kind], color, color === BLUE ? 3 : 2);
      }
      const step = [60, 300, 600, 1800, 3600, 7200, 10800, 21600].find((s) => (s / (to - from)) * width >= 52) || 21600;
      g.fillStyle = ink;
      g.font = "12px Roboto, system-ui, sans-serif";
      g.textAlign = "center";
      for (let s = Math.ceil(from / step) * step; s <= to; s += step) {
        g.fillRect(x(s), top + tall, 1, 4);
        g.fillText(clock(s, true), Math.max(17, Math.min(width - 17, x(s))), height - 4);
      }
      const head = (s, color) => {
        if (s === undefined || s < from || s > to) return;
        g.fillStyle = color;
        g.fillRect(x(s) - 1, 2, 2, tall + top);
        g.beginPath();
        g.moveTo(x(s) - 6, 0);
        g.lineTo(x(s) + 6, 0);
        g.lineTo(x(s), 8);
        g.fill();
      };
      head(this._cursor, ink);
      head(this._pos, RED);
    }

    _set(from, span) {
      const size = Math.max(MIN_SPAN, Math.min(DAY, span));
      const start = Math.max(0, Math.min(DAY - size, from));
      this._view = [start, start + size];
      this._paint();
    }

    /* Acerca sin mover la hora `s` de su lugar. Sin hora: lo que se ve, lo último grabado o el centro. */
    _zoom(span, s) {
      const [from, to] = this._view;
      if (s === undefined) {
        const center = this._pos ?? this._cursor ?? (to - from >= DAY ? this._data?.recorded.at(-1)?.[1] : undefined) ?? (from + to) / 2;
        return this._set(center - span / 2, span);
      }
      const size = Math.max(MIN_SPAN, Math.min(DAY, span));
      this._set(s - ((s - from) / (to - from)) * size, size);
    }

    _time(event) {
      const box = this._bar.getBoundingClientRect();
      const [from, to] = this._view;
      return from + (Math.max(0, Math.min(box.width, event.clientX - box.left)) / box.width) * (to - from);
    }

    _wheel(event) {
      const [from, to] = this._view;
      const span = to - from;
      // Con la barra entera y alejando, la rueda sigue moviendo la página.
      if (event.deltaY > 0 && !event.deltaX && span >= DAY) return;
      event.preventDefault();
      if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) this._set(from + (event.deltaX / this._bar.clientWidth) * span, span);
      else this._zoom(span * (event.deltaY > 0 ? 1.25 : 0.8), this._time(event));
    }

    _down(event) {
      if (event.button) return;
      this._bar.setPointerCapture(event.pointerId);
      this._fingers.set(event.pointerId, event.clientX);
      this._drag = { x: event.clientX, view: [...this._view], moved: this._fingers.size > 1 };
      if (this._fingers.size === 2) {
        const [a, b] = [...this._fingers.values()];
        this._pinch = { gap: Math.max(20, Math.abs(a - b)), span: this._view[1] - this._view[0], s: this._time({ clientX: (a + b) / 2 }) };
      }
    }

    _move(event) {
      if (!this._fingers.has(event.pointerId)) return this._tell(this._time(event));
      this._fingers.set(event.pointerId, event.clientX);
      const drag = this._drag;
      if (this._fingers.size === 2) {
        const [a, b] = [...this._fingers.values()];
        this._zoom((this._pinch.span * this._pinch.gap) / Math.max(20, Math.abs(a - b)), this._pinch.s);
        return;
      }
      const moved = event.clientX - drag.x;
      if (!drag.moved && Math.abs(moved) < 8) return;
      drag.moved = true;
      const span = drag.view[1] - drag.view[0];
      if (span < DAY) this._set(drag.view[0] - (moved / this._bar.clientWidth) * span, span);
    }

    _up(event) {
      if (!this._fingers.delete(event.pointerId)) return;
      if (this._fingers.size) {
        // Queda un dedo: sigue como arrastre, no como toque.
        this._drag = { x: [...this._fingers.values()][0], view: [...this._view], moved: true };
      } else if (!this._drag.moved) this._touch(this._time(event));
    }

    _typed(event) {
      const jump = { ArrowLeft: -60, ArrowRight: 60, PageDown: -3600, PageUp: 3600 }[event.key];
      if (jump) {
        const span = this._view[1] - this._view[0];
        this._cursor = Math.max(0, Math.min(DAY, (this._cursor ?? this._pos ?? this._view[0]) + jump));
        if (this._cursor < this._view[0] || this._cursor > this._view[1]) this._set(this._cursor - span / 2, span);
        this._tell(this._cursor);
        this._draw();
      } else if (event.key === "Enter" || event.key === " ") {
        if (this._cursor !== undefined) this._touch(this._cursor);
      } else return;
      event.preventDefault();
    }

    /* El aviso más cerca de esa hora, hasta `reach` segundos. Primero los de inteligencia artificial. */
    _near(s, reach) {
      let best;
      for (const [kind, color] of Object.entries(KINDS)) {
        if (this._off.has(kind)) continue;
        for (const span of this._data?.marks[kind] || []) {
          const far = Math.max(span[0] - s, s - span[1], 0);
          const rank = (color === BLUE ? 0 : reach) + far;
          if (far <= reach && (!best || rank <= best.rank)) best = { kind, span, rank };
        }
      }
      return best;
    }

    _tell(s) {
      const t = this._t;
      const at = s ?? this._pos;
      let text = "";
      if (at !== undefined && this._data) {
        const reach = s === undefined ? 0 : (4 * (this._view[1] - this._view[0])) / (this._bar.clientWidth || 1);
        const near = this._near(at, reach);
        text = `${clock(at)} · ${near ? t[near.kind] : this._run(at, true) ? t.recorded : t.none}`;
      }
      if (this._under.textContent !== text) this._under.textContent = text;
      if (at !== undefined) this._bar.setAttribute("aria-valuenow", String(Math.round(at)));
      this._bar.setAttribute("aria-valuetext", text);
    }

    // --- Reproducción ---

    /* El tramo grabado que tiene esa hora o, si no, el que sigue. */
    _run(s, only) {
      return this._data?.recorded.find(([a, b]) => b > s && (!only || a <= s));
    }

    _touch(s) {
      if (!this._data) return;
      this._cursor = undefined;
      const scale = this._bar.clientWidth / (this._view[1] - this._view[0]);
      const near = this._near(s, 8 / scale);
      // Una marca ancha se puede recorrer: ahí vale el lugar exacto.
      if (near && (near.span[1] - near.span[0]) * scale <= 24) this._event(near.span[0]);
      else this._from(s);
    }

    _event(s) {
      this._at = s;
      this._from(s - LEAD, true);
    }

    _skip(n) {
      const s = this._pos ?? this._cursor;
      if (s !== undefined) this._from(Math.max(0, s + n));
    }

    _step(way) {
      const starts = Object.keys(KINDS)
        .filter((kind) => !this._off.has(kind))
        .flatMap((kind) => (this._data?.marks[kind] || []).map(([a]) => a))
        .sort((a, b) => a - b)
        .filter((s, i, all) => !i || s - all[i - 1] > 2);
      const { _at: at, _pos: pos } = this;
      let found;
      if (way > 0) {
        const s = Math.max(at ?? -1, pos ?? this._cursor ?? this._view[0] - 1);
        found = starts.find((start) => start > s);
      } else {
        const s = at !== undefined && pos !== undefined && pos < at + 15 ? at : pos ?? this._cursor ?? this._view[1];
        found = starts.findLast((start) => start < s);
      }
      if (found !== undefined) return this._event(found);
      this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message: this._t.no_more }, bubbles: true, composed: true }));
    }

    /* Muestra desde esa hora. Se pide un poco antes, porque el reproductor se saltea el comienzo. */
    _from(s, event) {
      if (!event) this._at = undefined;
      const run = this._run(s);
      if (!run) return this._end();
      this._tries = 0;
      return this._request(Math.max(run[0], Math.floor(Math.max(s, run[0]) - SKIPPED)), run[1]);
    }

    async _request(start, end) {
      const t = this._t;
      this._stop();
      const play = (this._play = { start, end, since: Date.now() });
      const mine = () => this._play === play;
      this._pos = Math.min(start + SKIPPED, end);
      const span = this._view[1] - this._view[0];
      if (this._pos < this._view[0] || this._pos > this._view[1]) this._set(this._pos - span / 2, span);
      this._say(t.opening(clock(this._pos)));
      this._tell();
      this._draw();
      const { entry_id, channel } = this._cam;
      const receive = (msg) => {
        if (!mine()) return;
        if (msg.url) this._show(play, msg.url);
        else if (msg.failed) this._fail(t.no_video);
        else if (msg.ended) this._ended();
      };
      // Con varios toques seguidos vale el último: cada pedido abierto ocupa al grabador unos segundos.
      await new Promise((resolve) => setTimeout(resolve, 350));
      if (!mine()) return;
      try {
        const stop = await this._hass.connection.subscribeMessage(
          receive,
          { type: "dahua_alarm/timeline_play", entry_id, channel, day: this._day, start, end },
          { resubscribe: false }
        );
        // Mientras tanto pudieron tocar otra hora.
        if (mine()) play.stop = stop;
        else stop().catch(() => {});
      } catch {
        if (mine()) this._fail(t.no_link);
      }
    }

    async _show(play, url) {
      await loadPlayer();
      if (this._play !== play) return;
      const player = this._make();
      Object.assign(player, { hass: this._hass, url, autoPlay: true, playsInline: true, controls: true, muted: false });
      this._player = player;
      this._screen.append(player);
    }

    _make() {
      return document.createElement("ha-hls-player");
    }

    _stop() {
      const play = this._play;
      this._play = undefined;
      play?.stop?.().catch(() => {});
      clearTimeout(this._pausing);
      this._pausing = undefined;
      this._player?.remove();
      this._player = undefined;
    }

    _fail(text) {
      const s = this._pos;
      this._stop();
      this._say(text, this._t.retry, () => this._from(s, this._at !== undefined));
    }

    /* Corta, pero recuerda dónde iba. */
    _halt() {
      const s = this._pos;
      this._stop();
      this._say(this._t.paused(clock(s)), this._t.go_on, () => this._from(s, this._at !== undefined));
    }

    _hidden() {
      clearTimeout(this._leaving);
      if (document.hidden && this._play) {
        this._leaving = setTimeout(() => document.hidden && this._play && this._halt(), 30000);
      }
    }

    /* Cuatro veces por segundo: dónde va el video. */
    _tick() {
      const play = this._play;
      const video = this._player?.shadowRoot?.querySelector("video");
      if (!play) {
        // El día de hoy sigue creciendo.
        if (this._data && this._day === this._data.today && Date.now() - this._loaded > 300000 && !document.hidden) {
          this._loaded = Date.now();
          this._open(this._day, true);
        }
        return;
      }
      if (video && video.currentTime > 0 && video.readyState > 1) {
        if (!play.seen) {
          play.seen = true;
          this._say();
          video.addEventListener("pause", () => {
            if (this._play !== play || video.ended) return;
            clearTimeout(this._pausing);
            this._pausing = setTimeout(() => this._play === play && video.paused && this._halt(), PAUSE);
          });
        }
        const pos = Math.min(play.start + video.currentTime, play.end);
        if (pos - play.start > 60) this._tries = 0;
        const [from, to] = this._view;
        // La vista acompaña solo si ya venía mostrando por dónde va.
        const follow = this._pos <= to && pos > to && !this._fingers.size;
        this._pos = pos;
        if (follow) this._set(pos - (to - from) * 0.1, to - from);
        else if (!this._fingers.size && !this._bar.matches(":hover")) this._tell();
        this._draw();
      } else if (!play.seen && Date.now() - play.since > SLOW) this._fail(this._t.slow);
    }

    /* Se acabó el video: sigue con el próximo tramo o, si se cortó antes, desde donde iba. */
    async _ended() {
      const { end } = this._play;
      const s = this._pos;
      this._stop();
      if (s < end - 20) {
        this._tries = (this._tries || 0) + 1;
        if (this._tries > 2) return this._fail(this._t.no_video);
        return this._request(Math.floor(s), end);
      }
      const next = this._data.recorded.find(([a]) => a >= end);
      if (next) return this._request(next[0], next[1]);
      return this._end(end);
    }

    /* No hay más en este día: sigue con el otro, o con lo que se grabó mientras tanto. */
    async _end(s = DAY) {
      const day = this._day;
      if (day < this._data.today) {
        if (!(await this._open(addDays(day, 1)))) return;
        const run = this._data.recorded[0];
        if (run) this._request(run[0], run[1]);
        return;
      }
      if (!(await this._open(day, true))) return;
      if (this._play) return;
      const run = s < DAY && this._run(s);
      if (run && run[1] - Math.max(s, run[0]) > 30) this._request(Math.max(s, run[0]), run[1]);
      else this._say(this._t.last);
    }
  }

  // Este archivo puede correr antes que Home Assistant, que al arrancar cambia el registro de
  // elementos: lo anotado antes se pierde. Se espera a que exista la pantalla principal.
  customElements.whenDefined("home-assistant").then(() => {
    if (!window.customElements.get("dahua-timeline-card")) window.customElements.define("dahua-timeline-card", DahuaTimelineCard);
  });
  const t = textsFor();
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "dahua-timeline-card", name: t.name, description: t.about, preview: false });
})();
