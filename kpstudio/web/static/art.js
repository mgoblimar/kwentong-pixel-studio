// Art tab: review marks on the tiles, and the large view (?open=<run>/<image> in the URL).
(() => {
  const $ = (id) => document.getElementById(id);
  const box = $("viewer"), NAMES = { keep: "Kept", fix: "Marked fix later", reject: "Rejected", "": "Mark removed" };
  const params = () => new URLSearchParams(location.search);
  let items = [], at = -1, raw = false, zoom = 0, opened = "";     // zoom 0: fit

  const read = () => (items = JSON.parse($("items").textContent));
  const current = () => items[at];
  const tile = (id) => document.querySelector(`.tile[data-id="${CSS.escape(id)}"]`);
  const file = (it, name) => `/art/media/${encodeURIComponent(it.run)}/${encodeURIComponent(name)}`;

  function matches(mark) {
    const review = params().get("review") || "";
    return review === "" ? mark !== "reject" : review === "none" ? !mark : mark === review;
  }

  async function setMark(it, mark, quiet = false) {
    const old = it.mark, form = new FormData();
    form.set("run", it.run); form.set("image", it.image); form.set("mark", mark);
    let data;
    try {
      data = await (await fetch("/art/mark", { method: "POST", body: form })).json();
    } catch {
      data = { ok: false, text: "The studio did not answer. Is `kpstudio web` still running?" };
    }
    if (!data.ok) {
      say("Mark not saved. " + data.text, true);
      return false;
    }
    it.mark = mark;
    count(old, -1);
    count(mark, 1);
    paintTile(it);
    if (!quiet) say(`${NAMES[mark]}: ${it.label}, seed ${it.seed}`, false, () => { setMark(it, old, true); kp.closeResult(); });
    return true;
  }
  function count(mark, by) {
    const add = (key) => { const el = document.querySelector(`[data-count="${key}"]`); if (el) el.textContent = +el.textContent + by; };
    add(mark || "none");
    if (mark !== "reject") add("");
  }
  function say(text, bad = false, undo = null) {
    if (box.open) $("v-status").textContent = text;               // the status bar sits under the dialog
    else kp.result(text, "", bad ? "bad" : "good", { undo, brief: !bad });
  }
  function paintTile(it) {
    const el = tile(it.id);
    if (!el) return;
    el.className = "tile " + it.mark;
    paintMarks(el, it.mark);
    el.hidden = !matches(it.mark);
    const run = el.closest(".run");
    run.hidden = !run.querySelector(".tile:not([hidden])");
  }
  const paintMarks = (el, mark) => el.querySelectorAll("[data-mark]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.mark === mark));

  document.addEventListener("click", async (e) => {
    const button = e.target.closest(".tile [data-mark]");
    if (!button) return;
    const el = button.closest(".tile"), it = items.find((i) => i.id === el.dataset.id);
    const near = [...document.querySelectorAll(".tile:not([hidden])")], next = near[near.indexOf(el) + 1] || near[near.indexOf(el) - 1];
    if (await setMark(it, it.mark === button.dataset.mark ? "" : button.dataset.mark) && el.hidden)
      next?.querySelector(`[data-mark="${button.dataset.mark}"]`)?.focus({ preventScroll: true });
  });

  function urlFor(id) {
    const q = params();
    id ? q.set("open", id) : q.delete("open");
    return location.pathname + (q.size ? "?" + q : "");
  }
  function shape(it) {
    const [w, h] = raw ? it.rawSize : it.cleanedSize;
    const room = $("v-stage").getBoundingClientRect();
    const fit = Math.max(1, Math.floor(Math.min((room.width - 32) / w, (room.height - 32) / h)));
    return { w, h, z: zoom || fit };
  }
  function paint() {
    const it = current();
    if (!it) return;
    const { w, h, z } = shape(it), img = $("v-img"), src = file(it, raw ? it.raw : it.cleaned);
    if (img.getAttribute("src") !== src) img.src = src;
    img.width = w * z;
    img.height = h * z;
    img.alt = it.prompt;
    $("v-place").textContent = `${at + 1} of ${items.length}`;
    $("v-zoom").textContent = z + "x";
    $("v-clean").setAttribute("aria-pressed", !raw);
    $("v-raw").setAttribute("aria-pressed", raw);
    $("v-clean").disabled = !it.cleaned;
    $("v-none").hidden = !!it.cleaned;
    $("v-copy").hidden = $("v-asset").hidden = !it.cleaned;
    $("v-example").hidden = it.mark !== "keep";
    $("v-prompt").textContent = it.prompt;
    $("v-reuse").href = "/art?view=make&form=" + encodeURIComponent(it.id);
    paintMarks($("v-marks"), it.mark);
    const facts = [["Seed", it.seed], ["Style", it.style === "kwentong" ? "Kwentong style" : it.style], ["Type", it.made || it.kind],
      ["Strength", it.strength], ["Width", it.width === "own" ? "the model's own pixels" : it.width],
      ["Size", (it.cleaned ? it.cleanedSize.join(" x ") + " cleaned, " : "") + it.rawSize.join(" x ") + " raw"],
      ["Short", it.short || "not linked"], ["Date", it.day], ["Folder", it.run]];
    $("v-facts").replaceChildren(...facts.flatMap(([k, v]) => [Object.assign(document.createElement("dt"), { textContent: k }), Object.assign(document.createElement("dd"), { textContent: v })]));
    if (it.preview) {
      const dd = document.createElement("dd"), a = Object.assign(document.createElement("a"), { href: it.preview, target: "_blank", rel: "noopener", textContent: "open the upscaled PNG" });
      dd.append(a);
      $("v-facts").append(Object.assign(document.createElement("dt"), { textContent: "Preview" }), dd);
    }
  }
  function show(id) {
    at = items.findIndex((i) => i.id === id);
    if (at < 0) return hide();
    if (opened !== id) {
      const to = $("v-copy").elements, it = current();
      to.short.value = [...to.short.options].find((o) => it.short && o.dataset.slug === it.short)?.value || "";
      to.name.value = it.copyName;
      for (const id of ["v-copied", "a-said", "e-said"]) $(id).textContent = "";
      const kind = it.made || (it.kind === "scene" ? "background" : "");     // older runs do not say more, so it is asked
      $("v-example").elements.kind.value = $("v-asset").elements.kind.value = kind;
      $("v-asset").elements.name.value = it.assetName;
      assetFields();
      raw = !current().cleaned; zoom = 0; $("v-status").textContent = ""; }
    opened = id;
    if (!box.open) { box.showModal(); $("v-stage").focus(); }
    $("v-stage").scrollTo(0, 0);
    paint();
  }
  function hide() {
    if (!box.open) return;
    box.close();
    $("v-img").removeAttribute("src");                               // frees the decoded image
    tile(opened)?.querySelector(".thumb").focus();
    opened = "";
  }
  function go(step) {
    at = (at + step + items.length) % items.length;
    history.replaceState(history.state, "", urlFor(current().id));
    show(current().id);
  }
  function close() {
    if (history.state?.viewer) history.back();                       // popstate hides it
    else { history.replaceState(null, "", urlFor("")); hide(); }
  }
  async function mark(value) {
    const it = current(), next = it.mark === value ? "" : value;
    if (!(await setMark(it, next, true)) || current() !== it) return;
    if (next && items.length > 1) go(1);
    else paint();
    $("v-status").textContent = `${NAMES[next]}: seed ${it.seed}`;
  }
  const doing = {
    prev: () => go(-1), next: () => go(1), close,
    raw: () => { raw = true; zoom = 0; paint(); }, clean: () => { if (current().cleaned) { raw = false; zoom = 0; paint(); } },
    in: () => { zoom = Math.min(32, shape(current()).z + 1); paint(); }, out: () => { zoom = Math.max(1, shape(current()).z - 1); paint(); },
    fit: () => { zoom = 0; paint(); },
  };
  box.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b?.dataset.do) doing[b.dataset.do]();
    else if (b?.dataset.mark) mark(b.dataset.mark);
  });
  // The three forms of the large view: each posts the image with its fields and says how it went under its button.
  function posts(id, url, said, failed) {
    $(id).addEventListener("submit", async (e) => {
      e.preventDefault();
      const it = current(), form = new FormData(e.target), button = e.target.querySelector("button");
      form.set("image", it.id);
      button.disabled = true;
      let data;
      try {
        data = await (await fetch(url, { method: "POST", body: form })).json();
      } catch {
        data = { ok: false, text: "The studio did not answer. Is `kpstudio web` still running?" };
      }
      button.disabled = false;
      if (current() !== it) return;
      $(said).textContent = data.ok ? data.text : failed + data.text.replace(/^error: /, "");
      $(said).className = "small said " + (data.ok ? "copied" : "failed");
    });
  }
  posts("v-copy", "/art/copy", "v-copied", "Not copied. ");
  posts("v-asset", "/art/asset", "a-said", "Not copied. ");
  posts("v-example", "/art/example", "e-said", "Not saved. ");

  // Copy to assets: the category of a prop is chosen, who a character is is typed; the path below follows the format.
  let asked = 0, wait = 0;
  function assetFields() {
    const kind = $("v-asset").elements.kind.value;
    for (const [id, on] of [["a-category", kind === "prop"], ["a-who", kind === "character"]]) {
      $(id).hidden = !on;
      $(id).lastElementChild.disabled = !on;
    }
    clearTimeout(wait);
    wait = setTimeout(assetPath, 150);
  }
  async function assetPath() {
    const mine = ++asked, out = $("a-path"), form = new FormData($("v-asset"));
    let found;
    try {
      found = await (await fetch("/art/asset-path?" + new URLSearchParams(form))).json();
    } catch {
      found = { path: "", problems: ["the studio did not answer"] };
    }
    if (mine !== asked) return;
    out.textContent = [found.path, found.problems.join("; ")].filter(Boolean).join(": ");
    out.className = "small " + (found.problems.length ? "failed" : "mono");
    $("v-asset").querySelector("button").disabled = found.problems.length > 0;
  }
  $("v-asset").addEventListener("input", assetFields);

  box.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  document.addEventListener("keydown", (e) => {
    if (!box.open || e.target.closest("input, select") || e.ctrlKey || e.metaKey || e.altKey) return;
    const does = { ArrowLeft: "prev", ArrowRight: "next", "+": "in", "=": "in", "-": "out", 0: "fit" }[e.key];
    const marks = { k: "keep", f: "fix", r: "reject" }[e.key.toLowerCase()];
    if (does) { e.preventDefault(); doing[does](); }
    else if (e.repeat) return;
    else if (marks) mark(marks);
    else if (e.key.toLowerCase() === "t") doing[raw ? "clean" : "raw"]();
  });
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-open]");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();
    history.pushState({ viewer: true }, "", urlFor(a.dataset.open));
    show(a.dataset.open);
  });
  addEventListener("resize", () => box.open && paint());

  const sync = () => { const id = params().get("open"); id ? show(id) : hide(); };
  document.addEventListener("kp:loaded", () => { read(); sync(); });
  addEventListener("popstate", sync);                       // at once, not after the page has loaded again
  read();
  sync();
})();
