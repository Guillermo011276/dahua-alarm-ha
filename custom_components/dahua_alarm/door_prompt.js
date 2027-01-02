/* Dahua All-in-One: door phone pop-up.
 * Copyright Guillermo Scarantino. Apache License 2.0. */
(() => {
  if (window.dahuaDoorPrompt) return;
  window.dahuaDoorPrompt = true;

  const TEXTS = {
    es: {
      ringing: "Están tocando",
      talking: "En llamada",
      answer: "Atender",
      listen: "Escuchar",
      hangup: "Cortar",
      open: "Abrir puerta",
      mute: "Silenciar",
      unmute: "Prender micrófono",
      close: "Cerrar solo en este dispositivo",
      opened: "Puerta abierta.",
      connecting: "Conectando…",
      live: "Te están escuchando.",
      muted: "Tu micrófono está apagado.",
      no_open: "Tu usuario puede atender, pero no abrir la puerta.",
      no_https: "Ves y escuchás, pero sin hablar: el navegador solo habilita el micrófono con conexión segura (https).",
      no_mic: "Ves y escuchás, pero sin hablar: el navegador no tiene permiso para usar el micrófono.",
      no_talk: "Ves y escuchás, pero sin hablar: en Home Assistant falta prender el audio en los dos sentidos (Ajustes, Sistema, Laboratorio).",
      no_link: "No se pudo abrir el audio. Podés probar de nuevo.",
      door_not_allowed: "Tu usuario no tiene permiso para abrir esta puerta.",
      door_call_over: "Esa llamada ya terminó o la atendió otra persona.",
      no_order: "El portero no contestó. Probá de nuevo.",
      lost: "Se perdió la conexión con el portero.",
      also: (name) => `También están tocando en ${name}.`,
      tap: "Tocá acá para verlo",
      test: "Prueba: no está conectada al portero.",
      allow_why: "Este dispositivo avisa cuando tocan el portero. Para enterarte también con esta ventana minimizada, falta tu permiso.",
      allow: "Permitir avisos",
      later: "Ahora no",
      program: "Programa para avisar siempre",
      program_why: "Esta PC puede avisar aunque el navegador esté cerrado. Bajá el programa, abrilo y después tocá Conectar.",
      program_get: "Bajar el programa",
      program_pair: "Conectar",
      program_asked: "Si ya lo abriste, el programa te pide confirmar. Si no aparece nada, abrilo y tocá Conectar otra vez.",
    },
    en: {
      ringing: "Someone is at the door",
      talking: "On a call",
      answer: "Answer",
      listen: "Listen",
      hangup: "Hang up",
      open: "Open door",
      mute: "Mute",
      unmute: "Unmute",
      close: "Close on this device only",
      opened: "Door open.",
      connecting: "Connecting…",
      live: "They can hear you.",
      muted: "Your microphone is off.",
      no_open: "Your user can answer, but not open the door.",
      no_https: "You can see and listen, but not talk: the browser only allows the microphone on a secure connection (https).",
      no_mic: "You can see and listen, but not talk: the browser is not allowed to use the microphone.",
      no_talk: "You can see and listen, but not talk: turn on two-way audio in Home Assistant (Settings, System, Labs).",
      no_link: "The audio could not be opened. You can try again.",
      door_not_allowed: "Your user is not allowed to open this door.",
      door_call_over: "That call is over or someone else answered it.",
      no_order: "The door phone did not reply. Try again.",
      lost: "The connection to the door phone was lost.",
      also: (name) => `Someone is also at ${name}.`,
      tap: "Tap here to see it",
      test: "Test: it is not connected to the door phone.",
      allow_why: "This device alerts you when someone rings the door phone. To get it with this window minimised too, it needs your permission.",
      allow: "Allow notifications",
      later: "Not now",
      program: "Program to always alert",
      program_why: "This PC can alert you even with the browser closed. Download the program, open it and then press Connect.",
      program_get: "Download the program",
      program_pair: "Connect",
      program_asked: "If you already opened it, the program asks you to confirm. If nothing shows up, open it and press Connect again.",
    },
  };
  const hass = () => document.querySelector("home-assistant")?.hass;
  const texts = () =>
    String(hass()?.language || navigator.language).startsWith("es") ? TEXTS.es : TEXTS.en;

  const ICONS = {
    call: "M6.6 10.8a15 15 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1 11.4 11.4 0 0 0 .57 3.6 1 1 0 0 1-.25 1z",
    end: "M12 9a16 16 0 0 0-4.6.7v3.1a1 1 0 0 1-.56.9 11 11 0 0 0-2.66 1.85 1 1 0 0 1-1.4 0L.3 13.08a1 1 0 0 1 0-1.41 17 17 0 0 1 23.4 0 1 1 0 0 1 0 1.41l-2.48 2.48a1 1 0 0 1-1.4 0 11 11 0 0 0-2.66-1.85 1 1 0 0 1-.56-.9V9.7A16 16 0 0 0 12 9",
    door: "M12 17a2 2 0 1 0 0-4 2 2 0 0 0 0 4m6-9h-1V6A5 5 0 0 0 7.1 5H9a3 3 0 0 1 6 1v2H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10a2 2 0 0 0-2-2",
    mic: "M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3m5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11z",
    ear: "M3 9v6h4l5 5V4L7 9zm13.5 3A4.5 4.5 0 0 0 14 7.97v8.05A4.5 4.5 0 0 0 16.5 12M14 3.23v2.06a7 7 0 0 1 0 13.42v2.06a9 9 0 0 0 0-17.54",
  };

  const CSS = `
    :host { --ink: var(--primary-text-color, #212121); --dim: var(--secondary-text-color, #5f6368);
      --key: color-mix(in srgb, var(--ink) 10%, transparent); --ok: #2e7d32; --bad: #c62828; --open: #1565c0;
      --amber: var(--warning-color, #c65a00); --focus: var(--primary-color, #1a73e8); }
    * { box-sizing: border-box; min-width: 0; }
    [hidden] { display: none !important; }
    dialog, .bar { border: 0; background: var(--card-background-color, #fff); color: var(--ink); box-shadow: 0 12px 48px #0009;
      font: 16px/1.4 var(--ha-font-family-body, Roboto, system-ui, sans-serif); }
    dialog { padding: 0; margin: auto; border-radius: 24px; overflow: auto; width: min(480px, 94vw); max-height: 96dvh; }
    dialog:focus, h2:focus { outline: 0; }
    dialog::backdrop { background: #000a; }
    button { font: inherit; color: inherit; cursor: pointer; border: 0; min-height: 44px; border-radius: 12px; background: var(--key); }
    button:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
    button:disabled { opacity: .45; cursor: default; }
    .head { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 12px 8px 12px 20px; }
    h2 { margin: 0; font-size: 22px; line-height: 1.2; font-weight: 500; overflow-wrap: anywhere; }
    .state { font-size: 15px; font-weight: 500; color: color-mix(in srgb, var(--c) 75%, var(--ink)); }
    .ring .state::before { content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 9px;
      background: var(--c); margin-inline-end: 7px; animation: blink 1s infinite; }
    @keyframes blink { 50% { opacity: .2; } }
    .close { width: 44px; flex: none; background: none; font-size: 22px; }
    .pic { position: relative; background: #111; aspect-ratio: 16 / 9; max-height: 58dvh; width: 100%; }
    .pic img, .pic video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
    .clock { position: absolute; inset: auto 10px 10px auto; margin: 0; background: #000b; color: #fff; border-radius: 8px;
      padding: 2px 10px; font-size: 14px; font-variant-numeric: tabular-nums; }
    .msg { margin: 0; padding: 12px 20px 0; font-size: 15px; min-height: 33px; overflow-wrap: anywhere; }
    .acts { display: flex; gap: 10px; padding: 14px 16px 18px; }
    .acts button { flex: 1; min-height: 76px; border-radius: 18px; display: grid; place-items: center; align-content: center;
      gap: 4px; font-weight: 500; line-height: 1.15; padding: 6px 4px; color: #fff; background: var(--c); }
    .acts svg { width: 28px; height: 28px; fill: currentColor; }
    .acts .mute { color: var(--ink); background: var(--key); }
    .bar { position: fixed; z-index: 9; inset: auto 16px 16px; margin: auto; width: fit-content; max-width: min(620px, calc(100vw - 32px));
      border-radius: 16px; padding: 14px 16px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    .bar p { margin: 0; flex: 1 1 100%; }
    .bar button, .bar .button { padding: 0 16px; }
    .bar .button { display: grid; place-items: center; min-height: 44px; border-radius: 12px; text-decoration: none; }
    .bar .go { background: var(--focus); color: var(--text-primary-color, #fff); }
    @media (max-height: 560px) { .pic { max-height: 44dvh; } .acts button { min-height: 52px; } .acts svg { display: none; } }
    @media (prefers-reduced-motion: reduce) { * { animation: none !important; } }`;

  /* Nombres y mensajes entran siempre como texto, nunca como HTML. */
  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
    node.append(...children);
    return node;
  };
  const icon = (name) => {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const path = document.createElementNS(ns, "path");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    path.setAttribute("d", ICONS[name]);
    svg.append(path);
    return svg;
  };
  const mount = (node) => {
    const host = el("div");
    host.attachShadow({ mode: "open" }).append(el("style", {}, CSS), node);
    document.body.append(host);
    return host;
  };

  const memory = {
    get(key) {
      try { return localStorage.getItem(key); } catch { return null; }
    },
    set(key, value) {
      try { localStorage.setItem(key, value); } catch { /* sin almacenamiento: dura lo que la página */ }
    },
  };
  const deviceId = () => {
    let id = memory.get("dahuaDoorDevice");
    if (!/^[\w-]{16,64}$/.test(id || "")) {
      id = [...crypto.getRandomValues(new Uint8Array(16))].map((n) => n.toString(16).padStart(2, "0")).join("");
      memory.set("dahuaDoorDevice", id);
    }
    return id;
  };
  const deviceLabel = () => {
    const ua = navigator.userAgent;
    const find = (pairs) => pairs.find(([pattern]) => pattern.test(ua))?.[1];
    const system = find([[/iPhone/, "iPhone"], [/iPad/, "iPad"], [/Android/, "Android"], [/Windows/, "Windows"],
      [/Mac OS/, "Mac"], [/CrOS/, "ChromeOS"], [/Linux/, "Linux"]]);
    const program = find([[/Home ?Assistant/, "App"], [/Edg/, "Edge"], [/OPR/, "Opera"], [/Firefox|FxiOS/, "Firefox"],
      [/Chrome|CriOS/, "Chrome"], [/Safari/, "Safari"]]);
    return [program || "Web", system].filter(Boolean).join(" · ");
  };

  let conn;
  let state = { calls: [] };
  let win; // ventana abierta
  let bar;
  let offline = false; // sin conexión con Home Assistant
  const only = window.dahuaDoorWindow; // página suelta que abre el programa de Windows, sin Home Assistant alrededor
  const PROGRAM = "https://github.com/Guillermo011276/dahua-alarm-ha/releases/latest/download/PorteroHA.exe";

  const send = (entry_id, action) =>
    conn.sendMessagePromise({ type: "dahua_alarm/door_action", key: state.key, entry_id, action });

  /* Video y audio de una cámara, por el camino normal de Home Assistant. */
  class Link {
    constructor(camera, { voice, onplay, onfail }) {
      Object.assign(this, { camera, voice, onplay, onfail, waiting: [] });
      this.video = el("video", { playsinline: "" });
      this.video.autoplay = true;
      this.video.muted = true;
      this.open().catch((err) => this.fail(err));
    }

    async open() {
      const settings = await conn.sendMessagePromise({ type: "camera/webrtc/get_client_config", entity_id: this.camera });
      if (this.closed) return;
      const pc = (this.pc = new RTCPeerConnection(settings.configuration));
      if (settings.dataChannel) pc.createDataChannel(settings.dataChannel);
      const stream = new MediaStream();
      this.video.srcObject = stream;
      pc.ontrack = ({ track, receiver }) => {
        // Sin colchón: en una conversación importa más la demora que algún corte.
        if ("jitterBufferTarget" in receiver) receiver.jitterBufferTarget = 0;
        stream.addTrack(track);
      };
      pc.onicecandidate = ({ candidate }) => {
        if (!candidate?.candidate) return;
        if (this.session) this.tell(candidate);
        else this.waiting.push(candidate);
      };
      pc.onconnectionstatechange = () => {
        if (pc.connectionState === "connected") this.linked?.();
        else if (pc.connectionState === "failed") this.fail(new Error("failed"));
      };
      this.video.addEventListener("playing", () => !this.closed && this.onplay?.(), { once: true });
      if (this.voice) pc.addTransceiver(this.voice, { direction: "sendrecv" });
      else pc.addTransceiver("audio", { direction: "recvonly" });
      pc.addTransceiver("video", { direction: "recvonly" });
      await pc.setLocalDescription(await pc.createOffer());
      if (this.closed) return;
      const stop = await conn.subscribeMessage(
        (msg) => this.receive(msg).catch((err) => this.fail(err)),
        { type: "camera/webrtc/offer", entity_id: this.camera, offer: pc.localDescription.sdp },
        { resubscribe: false }
      );
      if (this.closed) stop().catch(() => {});
      else this.stop = stop;
    }

    async receive(msg) {
      if (this.closed) return;
      if (msg.type === "session") {
        this.session = msg.session_id;
        this.waiting.splice(0).forEach((candidate) => this.tell(candidate));
      } else if (msg.type === "answer") {
        await this.pc.setRemoteDescription({ type: "answer", sdp: msg.answer });
      } else if (msg.type === "candidate") {
        await this.pc.addIceCandidate(msg.candidate);
      } else if (msg.type === "error") {
        throw new Error(msg.message);
      }
    }

    tell(candidate) {
      conn.sendMessagePromise({
        type: "camera/webrtc/candidate", entity_id: this.camera, session_id: this.session, candidate: candidate.toJSON(),
      }).catch(() => {});
    }

    fail(err) {
      if (this.closed) return;
      console.warn("Dahua door phone:", err?.message || err);
      this.close();
      this.onfail?.();
    }

    close() {
      this.closed = true;
      this.stop?.().catch(() => {});
      this.pc?.close();
      this.video.srcObject = null;
      this.video.remove();
    }
  }

  /* Timbre propio, sin archivos. El navegador solo lo deja sonar si ya se usó la página. */
  class Chime {
    constructor() {
      try {
        this.audio = new AudioContext();
        this.timer = setInterval(() => this.play(), 3000);
        this.audio.resume().catch(() => {});
        this.play();
      } catch { /* sin sonido */ }
    }

    play() {
      if (this.audio?.state !== "running") return;
      [[784, 0], [622, 0.45]].forEach(([tone, after]) => {
        const at = this.audio.currentTime + after;
        const note = this.audio.createOscillator();
        const level = this.audio.createGain();
        note.frequency.value = tone;
        level.gain.setValueAtTime(0.0001, at);
        level.gain.exponentialRampToValueAtTime(0.3, at + 0.02);
        level.gain.exponentialRampToValueAtTime(0.0001, at + 0.9);
        note.connect(level).connect(this.audio.destination);
        note.start(at);
        note.stop(at + 1);
      });
    }

    stop() {
      clearInterval(this.timer);
      this.audio?.close().catch(() => {});
      this.audio = undefined;
    }
  }

  const secure = () => Boolean(window.isSecureContext && navigator.mediaDevices?.getUserMedia);

  class CallWindow {
    constructor(call) {
      const t = texts();
      this.t = t;
      this.stage = "ringing"; // ringing, joining (se tocó Atender), talking
      this.since = Date.now() - (call.age || 0) * 1000;
      this.title = el("h2", { tabindex: "-1" });
      this.state = el("span", { class: "state", role: "status" });
      this.x = el("button", { class: "close", type: "button", "aria-label": t.close, title: t.close, onclick: () => this.hide() }, "✕");
      this.photo = el("img", { alt: "" });
      this.photo.addEventListener("error", () => (this.photo.hidden = true));
      this.photo.addEventListener("load", () => (this.photo.hidden = false));
      this.clock = el("p", { class: "clock" });
      this.pic = el("div", { class: "pic" }, this.photo, this.clock);
      this.msg = el("p", { class: "msg", role: "status" });
      const act = (kind, color, action) => el("button", { type: "button", class: kind, style: `--c:var(${color})`, onclick: action });
      this.take = act("take", "--ok", () => this.answer());
      this.mic = act("mute", "--key", () => this.mute());
      this.end = act("end", "--bad", () => this.hangup());
      this.door = act("door", "--open", () => this.open());
      this.dialog = el("dialog", {},
        el("div", { class: "head" }, el("div", {}, this.title, this.state), this.x),
        this.pic, this.msg, el("div", { class: "acts" }, this.take, this.mic, this.end, this.door));
      // Escape o Atrás: lo mismo que la ✕. En plena llamada no hace nada, para no cortarla sin querer.
      this.dialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        if (this.stage === "ringing") this.hide();
      });
      // Chrome puede cerrar igual ante un segundo Atrás: se vuelve a mostrar si la llamada sigue.
      this.dialog.addEventListener("close", () => !this.gone && this.dialog.showModal());
      this.host = mount(this.dialog);
      this.timer = setInterval(() => this.tick(), 500);
      this.guard();
      this.woke = () => document.visibilityState === "visible" && this.guard();
      document.addEventListener("visibilitychange", this.woke);
      this.update(call);
      this.dialog.showModal();
      this.title.focus(); // un Enter de más no atiende ni corta
      // En la página suelta, o con esta oculta y el programa en escucha, avisa el programa.
      if (!only && !(state.program && document.hidden)) {
        if (state.sound !== false) this.chime = new Chime();
        this.notify();
      }
      this.snap();
      if (call.camera && !call.test) {
        this.view = new Link(call.camera, {
          onplay: () => (this.photo.hidden = true),
          onfail: () => { this.photo.hidden = false; this.snap(); },
        });
        this.pic.insertBefore(this.view.video, this.clock);
      }
    }

    /* Los botones esperan un segundo, por si la ventana aparece justo debajo del mouse. */
    guard() {
      this.ready = Date.now() + 1000;
      setTimeout(() => this.draw(), 1010);
      if (this.call) this.draw();
    }

    update(call) {
      this.call = call;
      if (call.state === "ringing" && this.stage === "talking") this.dropTalk(); // atendió otro y volvieron a tocar
      this.draw();
    }

    say(text, seconds) {
      clearTimeout(this.quiet);
      this.note = text;
      if (seconds) this.quiet = setTimeout(() => { this.note = ""; this.draw(); }, seconds * 1000);
      this.draw();
    }

    draw() {
      if (this.gone) return;
      const { t, call } = this;
      const ringing = this.stage === "ringing";
      const wait = this.busy || Date.now() < this.ready;
      const label = (node, name, text) => node.replaceChildren(icon(name), text);
      const deaf = call.test ? "" : !secure() ? t.no_https : !call.talk ? t.no_talk : "";
      this.dialog.classList.toggle("ring", ringing);
      this.dialog.style.setProperty("--c", ringing ? "var(--amber)" : "var(--ok)");
      this.dialog.setAttribute("aria-label", call.name);
      this.title.textContent = call.name;
      this.state.textContent = ringing ? t.ringing : t.talking;
      this.x.hidden = !ringing;
      this.take.hidden = !ringing;
      label(this.take, deaf ? "ear" : "call", deaf ? t.listen : t.answer);
      this.mic.hidden = ringing || !this.voice;
      label(this.mic, "mic", this.silent ? t.unmute : t.mute);
      label(this.end, "end", t.hangup);
      this.door.hidden = !state.can_open;
      label(this.door, "door", t.open);
      [this.take, this.end, this.door].forEach((node) => (node.disabled = wait));
      const other = state.calls.find((item) => item.id !== call.id);
      const usual = this.stage === "joining" ? t.connecting
        : this.stage === "talking" ? (this.voice ? (this.silent ? t.muted : t.live) : this.deaf)
        : !state.can_open ? t.no_open : "";
      this.msg.textContent = [this.note || (call.test && ringing ? t.test : usual), other && t.also(other.name)].filter(Boolean).join(" ");
      this.tick();
    }

    tick() {
      const seconds = Math.max(0, Math.floor((Date.now() - this.since) / 1000));
      this.clock.textContent = [Math.floor(seconds / 60), seconds % 60].map((n) => String(n).padStart(2, "0")).join(":");
      if (!(seconds % 2) && seconds !== this.snapped && !this.photo.hidden) {
        this.snapped = seconds;
        this.snap();
      }
    }

    /* Foto mientras el video arranca, y en su lugar si no arranca. */
    snap() {
      const url = this.call.picture;
      if (url) this.photo.src = `${url}${url.includes("?") ? "&" : "?"}t=${Date.now()}`;
    }

    notify() {
      if (document.hasFocus() && !document.hidden) return;
      if (!("Notification" in window) || Notification.permission !== "granted") return;
      try {
        this.notice = new Notification(this.call.name, {
          body: `${this.t.ringing}. ${this.t.tap}`, tag: `dahua-door-${this.call.entry_id}`, renotify: true,
          requireInteraction: true, icon: "/dahua_alarm/door_icon.png",
        });
        this.notice.onclick = () => {
          window.focus();
          this.notice?.close();
        };
      } catch { /* Chrome en Android no deja mostrarlos desde la página */ }
    }

    calm() {
      this.chime?.stop();
      this.chime = undefined;
      this.notice?.close();
      this.notice = undefined;
    }

    async act(action) {
      if (!this.call.test) await send(this.call.entry_id, action);
    }

    async answer() {
      if (this.busy) return;
      const { t } = this;
      this.busy = true;
      this.calm();
      this.stage = "joining";
      this.note = "";
      this.draw();
      try {
        await this.act("answer");
      } catch (err) {
        if (this.gone) return;
        this.busy = false;
        this.stage = "ringing";
        this.say(t[err?.translation_key] || t.no_order, 6);
        return;
      }
      this.claimed = true;
      if (this.gone) return;
      const turn = (this.turn = (this.turn || 0) + 1);
      const over = () => this.gone || this.stage !== "joining" || this.turn !== turn;
      // Si nadie contesta el permiso del micrófono, la llamada vuelve a quedar libre para los demás.
      this.limit = setTimeout(() => this.broken(), 20000);
      this.since = Date.now();
      this.deaf = !secure() ? t.no_https : !this.call.talk && !this.call.test ? t.no_talk : "";
      if (!this.deaf) {
        try {
          const mic = await navigator.mediaDevices.getUserMedia({
            audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
          });
          if (over()) return mic.getTracks().forEach((track) => track.stop());
          this.voice = mic.getAudioTracks()[0];
        } catch {
          this.deaf = t.no_mic;
        }
      }
      if (over()) return;
      clearTimeout(this.limit);
      const joined = () => {
        if (over()) return;
        clearTimeout(this.limit);
        this.stage = "talking";
        this.busy = false;
        this.draw();
        this.act("connected").catch(() => {});
      };
      if (this.call.test) return joined();
      const talk = new Link(this.voice ? this.call.talk : this.call.camera, {
        voice: this.voice,
        onplay: () => {
          this.photo.hidden = true;
          this.view?.close();
          this.view = undefined;
        },
        onfail: () => this.broken(),
      });
      talk.linked = joined;
      talk.video.muted = false;
      this.talk = talk;
      this.limit = setTimeout(() => talk.fail(new Error("timeout")), 15000);
      this.pic.insertBefore(talk.video, this.clock);
    }

    dropTalk() {
      clearTimeout(this.limit);
      this.talk?.close();
      this.talk = undefined;
      this.voice?.stop();
      this.voice = undefined;
      this.silent = false;
      this.busy = false;
      this.claimed = false;
      this.stage = "ringing";
      this.photo.hidden = false;
      this.snap();
    }

    /* No abrió el audio: se deja libre para otro. Si ya hablaban, terminó. */
    broken() {
      const talking = this.stage === "talking";
      if (offline) return this.close(true);
      this.dropTalk();
      this.say(talking ? this.t.lost : this.t.no_link, 8);
      this.act(talking ? "hangup" : "release").catch(() => {});
    }

    mute() {
      if (!this.voice) return;
      this.silent = !this.silent;
      this.voice.enabled = !this.silent;
      this.draw();
    }

    async hangup() {
      const { call } = this;
      this.close();
      if (!call.test) await send(call.entry_id, "hangup").catch((err) => console.warn("Dahua door phone:", err?.message));
    }

    hide() {
      const { call } = this;
      this.close();
      if (!call.test) send(call.entry_id, "hide").catch(() => {});
    }

    async open() {
      this.door.disabled = true;
      try {
        await this.act("open");
        this.say(this.t.opened, 4);
      } catch (err) {
        this.say(this.t[err?.translation_key] || this.t.no_order, 6);
      }
    }

    /* waiting: se cierra por falta de conexión y puede volver, así que la página suelta sigue abierta. */
    close(waiting) {
      if (this.gone) return;
      this.gone = true;
      closed.add(this.call.id);
      clearInterval(this.timer);
      clearTimeout(this.limit);
      clearTimeout(this.quiet);
      document.removeEventListener("visibilitychange", this.woke);
      this.calm();
      this.view?.close();
      this.talk?.close();
      this.voice?.stop();
      this.host.remove();
      if (win === this) win = undefined;
      if (only && !waiting) only.update(Boolean(win));
    }
  }

  const closed = new Set(); // llamadas cerradas acá, hasta que el servidor lo confirme

  const draw = () => {
    for (const id of closed) if (!state.calls.some((call) => call.id === id)) closed.delete(id);
    if (win && !win.call.test) {
      const call = state.calls.find((item) => item.id === win.call.id);
      if (call) win.update(call);
      else win.close();
    }
    if (!win) {
      const next = state.calls.find((call) => call.state === "ringing" && !closed.has(call.id));
      if (next) win = new CallWindow(next);
    }
    if (only) return only.update(state.calls.length || win);
    stayAwake(state.alert);
    askNotices();
  };

  /* Home Assistant corta la conexión a los 5 minutos de estar minimizado, y ahí el aviso no llega.
   * En los dispositivos autorizados no se corta. Es solo en esta página: el ajuste de la persona no cambia. */
  const stayAwake = (on) => {
    if (on && !Object.hasOwn(conn, "suspend")) {
      conn.suspend = () => {};
      conn.suspendReconnectUntil = () => {};
      conn.suspendReconnectPromise = undefined;
    } else if (!on && Object.hasOwn(conn, "suspend")) {
      delete conn.suspend;
      delete conn.suspendReconnectUntil;
    }
  };

  const askNotices = () => {
    const wanted = state.alert && window.isSecureContext && "Notification" in window &&
      Notification.permission === "default" && !memory.get("dahuaDoorNoNotices");
    const program = state.always && !state.paired && /Windows/.test(navigator.userAgent) && !skipped;
    const kind = program ? "program" : wanted ? "notices" : "";
    if (bar && bar.kind !== kind) {
      bar.remove();
      bar = undefined;
    }
    if (bar || !kind) return;
    const t = texts();
    const done = () => {
      bar?.remove();
      bar = undefined;
    };
    if (program) offerProgram(t, done);
    else {
      bar = mount(el("div", { class: "bar", role: "region", "aria-label": t.allow },
        el("p", {}, t.allow_why),
        el("button", { type: "button", class: "go", onclick: () => Notification.requestPermission().then(done, done) }, t.allow),
        el("button", { type: "button", onclick: () => { memory.set("dahuaDoorNoNotices", "1"); done(); } }, t.later)));
    }
    bar.kind = kind;
  };

  /* Con "Siempre" elegido en el panel: bajar el programa y conectarlo, sin escribir nada. */
  let skipped = false;
  const offerProgram = (t, done) => {
    const why = el("p", { role: "status" }, t.program_why);
    const pair = async () => {
      try {
        const { code } = await conn.sendMessagePromise({ type: "dahua_alarm/door_pair", key: state.key });
        const ua = navigator.userAgent;
        const browser = /Edg\//.test(ua) ? "msedge" : /Firefox/.test(ua) ? "firefox" : "chrome";
        el("a", { href: `portero-ha://pair?${new URLSearchParams({ url: location.origin, code, browser })}` }).click();
        why.textContent = t.program_asked;
      } catch (err) {
        why.textContent = err?.message || t.no_order;
      }
    };
    bar = mount(el("div", { class: "bar", role: "region", "aria-label": t.program }, why,
      el("a", { class: "button go", href: PROGRAM, rel: "noopener" }, t.program_get),
      el("button", { type: "button", onclick: pair }, t.program_pair),
      el("button", { type: "button", onclick: () => { skipped = true; done(); } }, t.later)));
  };

  const onMessage = (msg) => {
    state = msg;
    draw();
  };

  // Al reiniciar, Home Assistant acepta pantallas antes de cargar la integración: se insiste.
  let attempt = 0;
  const subscribe = async () => {
    const mine = ++attempt;
    for (let i = 0; i < 60 && mine === attempt; i++) {
      try {
        await conn.subscribeMessage(onMessage, { type: "dahua_alarm/door_screen", device: deviceId(), label: deviceLabel(), window: Boolean(only), visible: !document.hidden }, { resubscribe: false });
        return;
      } catch (err) {
        if (err?.code !== "unknown_command") return; // se cortó: vuelve a entrar con "ready"
        await new Promise((resolve) => setTimeout(resolve, 5000));
      }
    }
  };

  /* Para el panel de configuración: qué dispositivo es este y una prueba sin tocar el portero. */
  window.dahuaDoor = {
    device: deviceId,
    test(name) {
      if (win) return;
      win = new CallWindow({ id: `test-${Date.now()}`, test: true, entry_id: "test", name, state: "ringing", age: 0 });
      const mine = win;
      setTimeout(() => mine.stage === "ringing" && mine.close(), 30000);
    },
  };

  const start = async () => {
    while (!window.hassConnection) await new Promise((resolve) => setTimeout(resolve, 200));
    ({ conn } = await window.hassConnection);
    // Sin conexión no se sabe si siguen tocando: el aviso se calla, y vuelve si la llamada sigue.
    conn.addEventListener("disconnected", () => {
      offline = true;
      if (win && !win.claimed && !win.call.test) win.close(true);
    });
    conn.addEventListener("ready", () => {
      offline = false;
      state = { calls: [] };
      win?.close(true);
      closed.clear();
      subscribe();
    });
    document.addEventListener("visibilitychange", () => {
      if (state.key) conn.sendMessagePromise({ type: "dahua_alarm/door_visible", key: state.key, visible: !document.hidden }).catch(() => {});
    });
    subscribe();
  };
  start();
})();
