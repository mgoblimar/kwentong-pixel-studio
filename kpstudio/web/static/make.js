// Art tab, Make and New batch: what each choice shows, the live prompt, examples, reference images and the rows of a batch.
(() => {
  const $ = (id) => document.getElementById(id), KEEP = "kpstudio:batch";
  const make = () => $("make");
  const field = (name) => make().querySelector(`[name="${name}"]`);
  const chosen = (name) => make().querySelector(`[name="${name}"]:checked`);
  const choose = (name, value) => { const el = make().querySelector(`[name="${name}"][value="${CSS.escape(value)}"]`); if (el) el.checked = true; return !!el; };
  const create = (tag, props = {}, ...inside) => { const el = Object.assign(document.createElement(tag), props); el.append(...inside); return el; };
  let rows = [], turn = 0, wait = 0, finding = 0, typing = 0, own = { from: true, to: true };

  function values() {
    const out = {};
    make().querySelectorAll("[name]:not(:disabled)").forEach((el) => {
      if (["rows", "series", "from", "to"].includes(el.name)) return;
      if (el.type === "radio" || el.type === "checkbox") { if (el.checked) out[el.name] = el.type === "radio" ? el.value : "on"; }
      else out[el.name] = el.value;
    });
    return out;
  }
  const show = (id, on) => { $(id).hidden = !on; $(id).querySelectorAll("[name]").forEach((el) => (el.disabled = !on)); };

  function paint() {
    const kind = chosen("kind")?.value, model = chosen("model"), raw = field("raw_prompt").checked;
    make().querySelectorAll("[data-for]").forEach((el) => (el.hidden = el.dataset.for !== kind));
    show("parts", !raw);
    show("whole", raw);
    show("other", chosen("size")?.value === "other");
    show("strength", !!model && "strength" in model.dataset);
    show("lock", kind === "background");
    show("match", !!model && "refs" in model.dataset);            // disabled too, so a hidden step sends nothing
    clearTimeout(wait);
    wait = setTimeout(preview, 120);
  }
  async function preview() {
    if (!make()) return;
    const mine = ++turn, ask = values();
    if ("batch" in make().dataset) ask.queued = rows.reduce((n, r) => n + (+r.count || 1), 0);
    let got;
    try {
      got = await (await fetch("/art/preview?" + new URLSearchParams(ask))).json();
    } catch {
      got = { prompt: "", problem: "The studio did not answer.", estimate: "" };
    }
    if (mine !== turn || !make()) return;
    $("sent").textContent = got.prompt;
    $("problem").textContent = got.problem;
    $("estimate").textContent = got.estimate;
  }

  function fill(e) {
    choose("kind", e.kind);
    choose("model", e.model);
    if (!choose("size", e.size)) { choose("size", "other"); field("grid").value = e.size; }
    field("raw_prompt").checked = !e.subject;
    for (const name of ["subject", "details", "setting", "prompt"]) field(name).value = e[name];
    if (e.lock_scene !== null) field("lock_scene").checked = e.lock_scene;
    paint();
  }

  // ---------- reference images
  const files = {};                                                // name -> where its picture is, for what the search has shown
  const picked = () => $("refs").value.split("|").filter(Boolean);
  const card = (name, props) => {
    const img = create("img", { className: "pixel", alt: "", src: files[name] || "/art/picture?name=" + encodeURIComponent(name) });
    img.addEventListener("load", () => {
      const zoom = Math.max(1, Math.floor(Math.min(96 / img.naturalWidth, 72 / img.naturalHeight)));
      img.width = img.naturalWidth * zoom; img.height = img.naturalHeight * zoom;
    });
    const button = create("button", { type: "button", ...props }, create("span", { className: "checker" }, img), create("span", { textContent: name.split("/").pop().replace(".png", "") }));
    button.title = name;
    return button;
  };
  function paintPicked() {
    $("picked").replaceChildren(...picked().map((name) => { const b = card(name, {}); b.dataset.drop = name; b.setAttribute("aria-label", "Remove " + name); return b; }));
    const full = picked().length >= +$("refs").dataset.most;
    $("picker").querySelectorAll("button").forEach((b) => { b.setAttribute("aria-pressed", picked().includes(b.dataset.pick)); b.disabled = full && !picked().includes(b.dataset.pick); });
  }
  async function find() {
    const mine = ++finding;
    let found = [];
    try {
      found = await (await fetch("/art/pictures?q=" + encodeURIComponent($("ref-search").value))).json();
    } catch { /* the preview says that the studio did not answer */ }
    if (mine !== finding || !make()) return;
    for (const f of found) if (f.file.startsWith("assets/") && !f.file.includes("#")) files[f.name] = "/assets/file/" + f.file.slice(7).split("/").map(encodeURIComponent).join("/");
    $("picker").replaceChildren(...found.map((f) => { const b = card(f.name, {}); b.dataset.pick = f.name; return b; }));
    if (!found.length) $("picker").textContent = "Nothing found. Try another word.";
    paintPicked();
  }
  function pick(name) {
    const now = picked();
    $("refs").value = (now.includes(name) ? now.filter((n) => n !== name) : [...now, name]).join("|");
    paintPicked();
    paint();
  }

  // ---------- a new batch: the rows stay in this browser tab until the file is saved
  function paintRows() {
    $("rows").value = JSON.stringify(rows);
    sessionStorage.setItem(KEEP, $("rows").value);
    $("no-rows").hidden = rows.length > 0;
    $("row-list").replaceChildren(...rows.map((r, i) => {
      const text = r.raw_prompt ? r.prompt : [r.subject, r.details, r.setting].filter(Boolean).join(", ");
      const drop = create("button", { type: "button", textContent: "Remove" });
      drop.dataset.row = i;
      drop.setAttribute("aria-label", `Remove ${r.name}`);
      return create("li", {}, create("div", { className: "row" }, create("span", {}, create("b", { textContent: `${r.short} ${r.name}` }), ` ×${r.count || 1}: ${text}`), drop));
    }));
    const parts = rows.map((r) => parseInt(r.short, 10)).filter((n) => !isNaN(n)), pad = (n) => String(n).padStart(2, "0");
    if (own.from) field("from").value = parts.length ? pad(Math.min(...parts)) : "";
    if (own.to) field("to").value = parts.length ? pad(Math.max(...parts)) : "";
    paintFile();
  }
  const paintFile = () => { const n = (name) => (field(name).value || "?").padStart(2, "0"); $("batch-file").textContent = `shorts/${field("series").value}/art-${n("from")}-${n("to")}.toml`; };
  async function addRow() {
    const row = values(), say = (text) => { $("row-problem").textContent = text; };
    if (!row.short) return say("Choose a short.");
    if (!/[a-z0-9]/i.test(row.name)) return say("Give it a name.");
    if (rows.some((r) => r.short === row.short && r.name.toLowerCase() === row.name.toLowerCase())) return say("That short already has a row with this name.");
    let got;
    try {
      got = await (await fetch("/art/preview?" + new URLSearchParams(row))).json();
    } catch {
      return say("The studio did not answer.");
    }
    if (got.problem) return say(got.problem);
    say("");
    if (!rows.length) field("series").value = field("short").selectedOptions[0].dataset.series;
    rows.push(row);
    for (const name of ["subject", "details", "setting", "prompt", "name", "seed"]) field(name).value = "";
    paintRows();
    paint();
  }

  document.addEventListener("input", (e) => {
    if (!make()?.contains(e.target)) return;
    if (e.target.id === "ref-search") { clearTimeout(typing); typing = setTimeout(find, 150); return; }
    if (e.target.name in own) own[e.target.name] = false;
    if (["from", "to", "series"].includes(e.target.name)) return paintFile();
    if (e.target.name === "kind") choose("size", e.target.dataset.size);
    if (e.target.name === "raw_prompt" && e.target.checked) field("prompt").value = $("sent").textContent || field("prompt").value;
    paint();
  });
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || !make()?.contains(b)) return;
    if (b.dataset.example) fill(JSON.parse(b.dataset.example));
    else if (b.dataset.pick || b.dataset.drop) pick(b.dataset.pick || b.dataset.drop);
    else if (b.id === "add-row") addRow();
    else if (b.dataset.row) { rows.splice(+b.dataset.row, 1); paintRows(); paint(); }
  });

  function start() {
    const q = new URLSearchParams(location.search);
    if (q.has("saved")) {
      sessionStorage.removeItem(KEEP);
      q.delete("saved");
      history.replaceState(history.state, "", location.pathname + "?" + q);
    }
    if (!make()) return;
    own = { from: true, to: true };
    if ("batch" in make().dataset) {
      try { rows = JSON.parse(sessionStorage.getItem(KEEP)) || []; } catch { rows = []; }
      for (const name of ["from", "to"]) if (field(name).value) own[name] = false;       // typed before a refresh
      paintRows();
    }
    paint();
    paintPicked();
    find();
  }
  document.addEventListener("kp:loaded", start);
  start();
})();
