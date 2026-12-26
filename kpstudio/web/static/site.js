// Shared behaviour: theme, soft page loads (only <main> is swapped, so the scroll stays),
// and action buttons. Pages listen to "kp:loaded" to set themselves up after a swap.
const kp = (() => {
  const $ = (id) => document.getElementById(id);
  const main = $("main");

  const themes = ["auto", "light", "dark"];
  const paintTheme = () => ($("theme").textContent = "Theme: " + document.documentElement.dataset.theme);
  $("theme").addEventListener("click", () => {
    const next = themes[(themes.indexOf(document.documentElement.dataset.theme) + 1) % 3];
    document.documentElement.dataset.theme = next;
    localStorage.setItem("kpstudio:theme", next);
    paintTheme();
  });
  paintTheme();

  let hide = 0;
  function toast(title, text = "", tone = "", { undo = null, brief = false } = {}) {
    clearTimeout(hide);
    $("toast").hidden = false;
    $("toast").className = "toast " + tone;
    $("toast-title").textContent = title;
    $("toast-text").textContent = text;
    $("toast-undo").hidden = !undo;
    $("toast-undo").onclick = undo;
    if (brief) hide = setTimeout(() => ($("toast").hidden = true), 6000);
  }
  $("toast-close").addEventListener("click", () => ($("toast").hidden = true));

  let turn = 0;
  const openParts = () => [...main.querySelectorAll("details[id][open]")].map((d) => d.id);
  const keepers = () => [...main.querySelectorAll("[data-keep] [name]")];

  async function load(url, { push = false, replace = false, keep = false } = {}) {
    const mine = ++turn;
    let res;
    try {
      res = await fetch(url);
    } catch {
      toast("The studio is not answering", "Is `kpstudio web` still running?", "bad");
      return false;
    }
    const doc = new DOMParser().parseFromString(await res.text(), "text/html");
    if (mine !== turn) return false;                       // a newer load took over
    const fresh = doc.getElementById("main");
    if (!fresh) { location.href = url; return false; }     // not one of our pages
    const y = scrollY, open = openParts(), active = document.activeElement;
    const mark = active && main.contains(active) ? [active.id, active.dataset.key, active.selectionStart] : null;
    const typed = keep ? keepers().map((el) => [el.name, el.type === "checkbox" ? el.checked : el.value]) : [];
    main.innerHTML = fresh.innerHTML;
    document.title = doc.title;
    open.forEach((id) => $(id) && ($(id).open = true));
    typed.forEach(([name, value], i) => {
      const el = keepers()[i];
      if (el && el.name === name) el.type === "checkbox" ? (el.checked = value) : (el.value = value);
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
  let path = location.pathname;
  addEventListener("popstate", () => {
    if (location.pathname !== path) return location.reload();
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

  function finish(label, data) {
    toast(label + (data.ok ? ": done" : ": needs attention"), data.text, data.ok ? "good" : "bad");
  }
  function collect(button) {
    const form = new FormData(), box = button.closest("[data-fields]");
    box?.querySelectorAll("[name]").forEach((el) => {
      if (el.type === "file") el.files[0] && form.set(el.name, el.files[0]);
      else if (el.type !== "checkbox") form.set(el.name, el.value);
      else if (el.checked) form.set(el.name, "on");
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
    toast(label + " is running", "You can keep browsing. The result shows here.");
    let data, stage = "", over = false;
    const watch = setInterval(async () => {                 // a long action may say how far it is
      const state = await fetch("/status").then((r) => r.json()).catch(() => ({}));
      if (over || !state.stage || state.stage === stage) return;
      stage = state.stage;
      setBusy(stage, state.seconds);
      toast(stage, "You can keep browsing. The result shows here.");
    }, 2000);
    try {
      const res = await fetch(base + "/" + button.dataset.action, { method: "POST", body: form });
      data = res.headers.get("content-type")?.includes("json") ? await res.json() : { ok: false, text: await res.text() };
      if (res.status === 409) {                             // something else runs, maybe from another window
        toast("One action at a time", data.text, "bad");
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
      }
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
      toast("Copied", "", "good", { brief: true });
    } catch {
      toast("Could not copy", "The browser blocked the clipboard. Select the text and press Ctrl+C.", "bad");
    }
  });
  document.addEventListener("kp:loaded", lock);
  follow();
  return { load, refresh, toast, main, setBusy };
})();
