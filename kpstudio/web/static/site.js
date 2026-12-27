// Shared behaviour: the status bar, soft page loads (only <main> is swapped, so the scroll stays),
// and action buttons. Pages listen to "kp:loaded" to set themselves up after a swap.
const kp = (() => {
  const $ = (id) => document.getElementById(id);
  const main = $("main");
  // on a phone the header's tabs scroll sideways: start where the open one is seen
  const nav = document.querySelector(".top nav"), here = nav.querySelector("[aria-current]");
  if (here) nav.scrollLeft += here.getBoundingClientRect().left - nav.getBoundingClientRect().left - (nav.clientWidth - here.offsetWidth) / 2;

  // The last result: its title in the status bar, the full text above it on a click. A brief one gives way to the one before.
  let shown = null, before = null, hide = 0;
  function paintResult(r) {
    shown = r;
    $("last").textContent = r?.title || "No result yet";
    $("last").className = "last " + (r?.tone || "");
    $("last").disabled = !r;
    $("result").className = "result " + (r?.tone || "");
    $("result-title").textContent = r?.title || "";
    $("result-text").textContent = r?.text || "";
    $("result-undo").hidden = !r?.undo;
    $("result-undo").onclick = r?.undo || null;
    if (!r) openResult(false);
  }
  function openResult(open) {
    $("result").hidden = !open;
    $("last").setAttribute("aria-expanded", open);
  }
  function result(title, text = "", tone = "", { undo = null, brief = false } = {}) {
    clearTimeout(hide);
    if (!brief) before = null;
    else if (shown && !shown.brief) before = shown;
    paintResult({ title, text, tone, undo, brief });
    $("said").textContent = title;
    if (brief) hide = setTimeout(closeBrief, 6000);
  }
  function closeBrief() {
    if ($("result").hidden && shown?.brief) paintResult(before);     // while it is open, someone reads it
  }
  function closeResult() {
    const inside = $("result").contains(document.activeElement);
    openResult(false);
    closeBrief();
    if (inside) ($("last").disabled ? main : $("last")).focus({ preventScroll: true });
  }
  $("last").addEventListener("click", () => ($("result").hidden ? openResult(true) : closeResult()));
  $("result-close").addEventListener("click", closeResult);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("result").hidden && !document.querySelector("dialog[open]")) closeResult();
  });

  let turn = 0, path = location.pathname;                  // path: whose content main holds
  const openParts = () => [...main.querySelectorAll("details[id][open]")].map((d) => d.id);
  const ticks = (el) => el.type === "checkbox" || el.type === "radio";
  const keepers = () => [...main.querySelectorAll("[data-keep] [name]")];

  async function load(url, { push = false, replace = false, keep = false } = {}) {
    const mine = ++turn;
    let res;
    try {
      res = await fetch(url);
    } catch {
      result("The studio is not answering", "Is `kpstudio web` still running?", "bad");
      return false;
    }
    const doc = new DOMParser().parseFromString(await res.text(), "text/html");
    if (mine !== turn) return false;                       // a newer load took over
    const fresh = doc.getElementById("main");
    if (!fresh) { location.href = url; return false; }     // not one of our pages
    const y = scrollY, open = openParts(), active = document.activeElement;
    const mark = active && main.contains(active) ? [active.id, active.dataset.key, active.selectionStart] : null;
    const typed = keep ? keepers().map((el) => [el.name, ticks(el) ? el.checked : el.value]) : [];
    main.innerHTML = fresh.innerHTML;
    document.title = doc.title;
    if (doc.getElementById("waiting")) $("waiting").replaceWith(doc.getElementById("waiting"));     // the header's count
    path = new URL(url, location.href).pathname;
    open.forEach((id) => $(id) && ($(id).open = true));
    typed.forEach(([name, value], i) => {
      const el = keepers()[i];
      if (el && el.name === name) ticks(el) ? (el.checked = value) : (el.value = value);
    });
    if (push) history.pushState(null, "", url);
    if (replace) history.replaceState(null, "", url);
    if (mark) {
      const el = (mark[0] && $(mark[0])) || (mark[1] && main.querySelector(`[data-key="${CSS.escape(mark[1])}"]`));
      (el || main).focus({ preventScroll: true });
      if (el && mark[2] != null) try { el.setSelectionRange(mark[2], mark[2]); } catch { /* not a text field */ }
    }
    scrollTo(0, y);
    document.dispatchEvent(new Event("kp:loaded"));
    return true;
  }
  const refresh = () => load(location.pathname + location.search, { keep: true });

  function formUrl(form) {
    const q = new URLSearchParams([...new FormData(form)].filter(([, v]) => v));
    return form.getAttribute("action") + (q.size ? "?" + q : "");
  }
  let typing = 0;
  document.addEventListener("input", (e) => {
    const form = e.target.closest("form[data-soft]");
    if (!form || e.target.type !== "search") return;
    clearTimeout(typing);
    typing = setTimeout(() => load(formUrl(form), { replace: true }), 250);
  });
  document.addEventListener("change", (e) => {
    const form = e.target.closest("form[data-soft]");
    if (form && e.target.type !== "search") load(formUrl(form), { push: true });
  });
  document.addEventListener("submit", (e) => {
    const form = e.target.closest("form[data-soft]");
    if (!form) return;
    e.preventDefault();
    clearTimeout(typing);
    load(formUrl(form), { replace: true });
  });
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-soft]");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();
    load(a.getAttribute("href"), { push: true });
  });
  addEventListener("popstate", () => {
    if (location.pathname !== path) return location.reload();
    if (main.querySelector(".tabs")) return;               // only the #tab changed, and a load would drop typed text
    load(location.pathname + location.search);
  });

  let since = 0, clock = 0, busy = false;
  function setBusy(label, seconds = 0) {
    busy = !!label;
    clearInterval(clock);
    since = Date.now() - seconds * 1000;
    const paint = () => {
      const s = Math.round((Date.now() - since) / 1000);
      const time = s < 60 ? s + " s" : Math.floor(s / 60) + " min " + (s % 60) + " s";
      $("job").textContent = busy ? label + ", " + time : "Nothing running";
      $("job").classList.toggle("busy", busy);
    };
    paint();
    if (busy) clock = setInterval(paint, 1000);
    lock();
  }
  const lock = () => document.querySelectorAll("button[data-action]").forEach((b) => (b.disabled = busy));

  const resultOf = (label, data) => ({ title: label + (data.ok ? ": done" : ": needs attention"), text: data.text, tone: data.ok ? "good" : "bad" });
  function finish(label, data) {
    const r = resultOf(label, data);
    result(r.title, r.text, r.tone);
  }
  function collect(button) {
    const form = new FormData(), box = button.closest("[data-fields]");
    box?.querySelectorAll("[name]:not(:disabled)").forEach((el) => {
      if (el.type === "file") el.files[0] && form.set(el.name, el.files[0]);
      else if (!ticks(el)) form.set(el.name, el.value);
      else if (el.checked) form.set(el.name, el.type === "radio" ? el.value : "on");
    });
    new URLSearchParams(button.dataset.send || "").forEach((v, k) => form.set(k, v));
    return form;
  }
  async function act(button) {
    const label = button.dataset.label || button.textContent.trim();
    const form = collect(button);
    const ask = button.dataset.confirm;
    if (ask && !(button.dataset.confirmUnless && form.get(button.dataset.confirmUnless)) && !confirm(ask)) return;
    const base = button.closest("[data-action-base]").dataset.actionBase;
    setBusy(label);
    let data, stage = "", over = false;
    const watch = setInterval(async () => {                 // a long action may say how far it is
      const state = await fetch("/status").then((r) => r.json()).catch(() => ({}));
      if (over || !state.stage || state.stage === stage) return;
      stage = state.stage;
      setBusy(stage, state.seconds);
    }, 2000);
    try {
      const res = await fetch(base + "/" + button.dataset.action, { method: "POST", body: form });
      data = res.headers.get("content-type")?.includes("json") ? await res.json() : { ok: false, text: await res.text() };
      if (res.status === 409) {                             // something else runs, maybe from another window
        result("One action at a time", data.text, "bad");
        return follow();
      }
      if (data.started) return follow();                    // it runs without this page
    } catch {
      data = { ok: false, text: "The studio stopped answering. Look at the window where `kpstudio web` runs." };
    } finally {
      over = true;
      clearInterval(watch);
    }
    setBusy("");
    if (data.ok && data.url) await load(data.url, { push: data.url !== location.pathname });
    else if (data.ok || !("keepOnFail" in button.dataset)) await refresh();   // a refused save keeps what was typed
    finish(label, data);
    lock();
  }
  document.addEventListener("click", (e) => {
    const button = e.target.closest("button[data-action]");
    if (button && !busy) act(button);
  });

  // An action started before a page change or in another window: follow it to its result.
  async function follow() {
    try {
      const state = await (await fetch("/status")).json();
      document.dispatchEvent(new CustomEvent("kp:status", { detail: state }));
      if (state.running) {
        setBusy(state.stage || state.running, state.seconds);
        return setTimeout(follow, 1500);
      }
      if (busy) {
        setBusy("");
        await refresh();
        if (state.last) finish(state.last.name, state.last);
      } else if (state.last && !shown) paintResult(resultOf(state.last.name, state.last));     // from before this page opened
    } catch {
      setBusy("");
    }
  }
  document.addEventListener("click", async (e) => {
    const button = e.target.closest("button[data-copy]");
    if (!button) return;
    const text = document.getElementById(button.dataset.copy)?.textContent ?? "";
    try {
      await navigator.clipboard.writeText(text.trim());
      result("Copied", "", "good", { brief: true });
    } catch {
      result("Could not copy", "The browser blocked the clipboard. Select the text and press Ctrl+C.", "bad");
    }
  });
  document.addEventListener("kp:loaded", lock);
  follow();
  return { refresh, result, closeResult };
})();
