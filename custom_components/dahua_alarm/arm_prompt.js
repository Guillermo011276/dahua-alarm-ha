/* Dahua All-in-One: "Arm anyway?" pop-up.
 * Copyright Guillermo Scarantino. Apache License 2.0. */
(() => {
  if (window.dahuaArmPrompt) return;
  window.dahuaArmPrompt = true;

  const TEXTS = {
    es: {
      title: "La alarma no se activó",
      ask: "¿Activar igual?",
      yes: "Sí, activar",
      no: "No",
      close: "Cerrar",
      time: (s) => `Podés contestar durante ${s} s`,
      auto: (s) => `Si no contestás, se activa sola en ${s} s`,
      failed: "No se pudo activar",
    },
    en: {
      title: "The alarm was not armed",
      ask: "Arm anyway?",
      yes: "Yes, arm",
      no: "No",
      close: "Close",
      time: (s) => `You can answer for ${s} s`,
      auto: (s) => `If you do not answer, it arms by itself in ${s} s`,
      failed: "It could not be armed",
    },
  };
  const texts = () => {
    const language = document.querySelector("home-assistant")?.hass?.language || navigator.language;
    return String(language).startsWith("es") ? TEXTS.es : TEXTS.en;
  };

  const areas = new Map(); // entity_id -> { area, reasons, until, auto }
  let conn;
  let dialog;
  let timer;
  let busy = false;

  const el = (tag, style, text) => {
    const node = document.createElement(tag);
    node.style.cssText = style;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const hide = () => {
    clearInterval(timer);
    areas.clear();
    busy = false;
    dialog?.remove();
    dialog = undefined;
  };

  const button = (text, primary, action) => {
    const node = el(
      "button",
      "flex:1;min-height:64px;padding:12px;border-radius:12px;font-family:inherit;font-size:20px;font-weight:500;cursor:pointer;" +
        (primary
          ? "border:0;background:var(--error-color,#db4437);color:#fff"
          : "border:1px solid var(--divider-color,#999);background:transparent;color:inherit"),
      text
    );
    node.type = "button";
    node.addEventListener("click", action);
    return node;
  };

  const call = (service, entityIds) =>
    Promise.allSettled(
      entityIds.map((entity_id) =>
        conn.sendMessagePromise({
          type: "call_service",
          domain: "dahua_alarm",
          service,
          target: { entity_id },
        })
      )
    );

  const answer = async (yes) => {
    if (busy) return;
    const asked = new Map(areas);
    const ids = [...asked.keys()];
    if (!yes) {
      hide();
      call("cancel_arm", ids);
      return;
    }
    busy = true;
    dialog.querySelectorAll("button").forEach((node) => (node.disabled = true));
    const results = await call("confirm_arm", ids);
    const errors = results.flatMap((result, i) =>
      result.status === "rejected"
        ? [`${asked.get(ids[i]).area}: ${result.reason?.message || texts().failed}`]
        : []
    );
    // Otra área pudo ser rechazada mientras se activaban estas: se pregunta por ella.
    const later = [...areas].filter(([id, item]) => asked.get(id) !== item);
    hide();
    later.forEach(([id, item]) => areas.set(id, item));
    if (errors.length) show(errors);
    else if (areas.size) show();
  };

  const show = (errors) => {
    const t = texts();
    clearInterval(timer);
    dialog?.remove();
    dialog = el(
      "dialog",
      "box-sizing:border-box;width:min(560px,94vw);max-height:90vh;overflow:auto;margin:auto;padding:24px;border:0;border-radius:20px;" +
        "background:var(--card-background-color,#fff);color:var(--primary-text-color,#212121);" +
        "font-family:var(--ha-font-family-body,Roboto,sans-serif);box-shadow:0 8px 40px rgba(0,0,0,.5)"
    );
    dialog.setAttribute("aria-label", t.title);
    const title = el("div", "font-size:24px;font-weight:500;margin-bottom:12px;outline:0", `⚠️ ${errors ? t.failed : t.title}`);
    // El foco va al título: un Enter de más, al poner el código, no contesta el cartel.
    title.tabIndex = -1;
    dialog.append(title);
    const line = "font-size:18px;line-height:1.4;margin:6px 0;overflow-wrap:anywhere";
    const row = el("div", "display:flex;gap:12px;margin-top:20px");
    if (errors) {
      errors.forEach((text) => dialog.append(el("div", line, text)));
      row.append(
        button(t.close, false, () => {
          dialog.remove();
          dialog = undefined;
          if (areas.size) show();
        })
      );
    } else {
      for (const { area, reasons } of areas.values()) {
        const item = el("div", line);
        item.append(el("b", "", `${area}: `), (reasons || []).join(", "));
        dialog.append(item);
      }
      dialog.append(el("div", "font-size:22px;font-weight:500;margin-top:16px", t.ask));
      const left = el("div", "font-size:14px;color:var(--secondary-text-color,#727272);margin-top:4px");
      const tick = () => {
        const now = Date.now();
        const seconds = Math.ceil((Math.min(...[...areas.values()].map((item) => item.until)) - now) / 1000);
        if (seconds > 0) left.textContent = ([...areas.values()].some((item) => item.auto) ? t.auto : t.time)(seconds);
        else if (!busy) expire(now);
      };
      dialog.append(left);
      row.append(
        button(t.yes, true, () => answer(true)),
        button(t.no, false, () => answer(false))
      );
      timer = setInterval(tick, 1000);
      tick();
    }
    dialog.append(row);
    // Escape o el botón Atrás del celular cierran sin contestar: no es lo mismo que "No".
    const mine = dialog;
    mine.addEventListener("close", () => {
      if (dialog !== mine) return;
      if (errors) row.firstChild.click();
      else hide();
    });
    document.body.append(dialog);
    dialog.showModal();
    title.focus();
  };

  const drop = (ids) => {
    ids.forEach((id) => areas.delete(id));
    if (areas.size) show();
    else hide();
  };
  const expire = (now) => drop([...areas].filter(([, item]) => item.until <= now).map(([id]) => id));

  const onMessage = (msg) => {
    if (msg.action === "ask") {
      areas.set(msg.entity_id, {
        area: msg.area || msg.entity_id,
        reasons: msg.reasons,
        until: Date.now() + (msg.expires_in || 120) * 1000,
        auto: Boolean(msg.arms_unanswered),
      });
      if (!busy) show();
    } else if (msg.action === "close" && !busy && areas.has(msg.entity_id)) {
      drop([msg.entity_id]);
    }
  };

  // Al reiniciar, Home Assistant acepta pantallas antes de cargar la integración:
  // se insiste hasta que conteste.
  let attempt = 0;
  const subscribe = async () => {
    const mine = ++attempt;
    for (let i = 0; i < 60 && mine === attempt; i++) {
      try {
        await conn.subscribeMessage(onMessage, { type: "dahua_alarm/arm_prompts" }, { resubscribe: false });
        return;
      } catch (err) {
        if (err?.code !== "unknown_command") return; // se cortó: vuelve a entrar con "ready"
        await new Promise((resolve) => setTimeout(resolve, 5000));
      }
    }
  };

  const start = async () => {
    while (!window.hassConnection) await new Promise((resolve) => setTimeout(resolve, 200));
    ({ conn } = await window.hassConnection);
    conn.addEventListener("ready", () => {
      if (!busy) hide();
      subscribe();
    });
    subscribe();
  };
  start();
})();
