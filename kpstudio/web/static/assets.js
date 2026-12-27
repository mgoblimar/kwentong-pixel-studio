// Assets tab: an animation plays under the pointer, and one asset large with its tags (?open=<path> in the URL).
(() => {
  const $ = (id) => document.getElementById(id), box = $("viewer"), FPS = 6;
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const frames = (a) => (a.dataset.frames || "").split("|").filter(Boolean).map((f) => {
    const [src, w, h] = f.split(" ");
    return { src, w: +w, h: +h };
  });

  // Shows the frames one after the other until stop() is called. show(frame) paints one.
  function play(a, show) {
    const all = frames(a);
    if (all.length < 2 || calm.matches) return () => {};
    all.forEach((f) => { new Image().src = f.src; });
    let i = 0;
    const timer = setInterval(() => show(all[(i = (i + 1) % all.length)]), 1000 / FPS);
    return () => clearInterval(timer);
  }

  let over = null, rest = () => {};
  function hover(e, on) {
    const a = e.target.closest?.("a[data-frames]");
    if (!a || (e.relatedTarget && a.contains(e.relatedTarget)) || (on && a === over)) return;
    rest();
    over = on ? a : null;
    const img = a.querySelector("img"), zoom = +img.dataset.zoom;
    const show = (f) => {
      img.src = f.src;
      if (zoom) { img.width = f.w * zoom; img.height = f.h * zoom; img.style.setProperty("--narrow", f.w * img.dataset.narrow + "px"); }
    };
    const stop = on ? play(a, show) : () => {};
    rest = () => { stop(); show(frames(a)[0]); rest = () => {}; };
  }
  for (const [name, on] of [["mouseover", true], ["mouseout", false], ["focusin", true], ["focusout", false]])
    document.addEventListener(name, (e) => hover(e, on));

  let from = null, still = () => {}, shown = null;
  const link = (path) => [...document.querySelectorAll("a[data-open]")].find((a) => a.dataset.open === path);

  function paint() {
    const { w, h } = from.dataset, all = frames(from);
    $("v-stage").hidden = !w;
    if (!w) return ($("v-size").textContent = "");
    const wide = Math.max(w, ...all.map((f) => f.w)), high = Math.max(h, ...all.map((f) => f.h));
    const room = $("v-stage").getBoundingClientRect();
    const zoom = Math.max(1, Math.floor(Math.min((room.width - 32) / wide, (room.height - 32) / high)));
    const show = (f) => { $("v-img").src = f.src; $("v-img").width = f.w * zoom; $("v-img").height = f.h * zoom; };
    still();
    show({ src: from.dataset.src, w, h });
    still = play(from, show);
    $("v-size").textContent = `${w} x ${h} px, shown at ${zoom}x${all.length ? `, ${all.length} frames` : ""}`;
  }
  function sync() {
    const path = new URLSearchParams(location.search).get("open"), a = path && link(path);
    if (!a) {
      still();
      if (box.open) { box.close(); $("v-img").removeAttribute("src"); link(from.dataset.open)?.focus(); }
      shown = null;
      return;
    }
    from = a;
    if (!box.open) box.showModal();
    if (shown !== path) $("v-said").textContent = "";
    shown = path;
    $("v-name").textContent = path;
    $("v-img").alt = path;
    $("v-path").value = path;
    for (const name of ["tags", "source", "credit"]) $("v-" + name).value = a.dataset[name];
    paint();
  }
  function close() {
    if (history.state?.viewer) return history.back();
    const q = new URLSearchParams(location.search);
    q.delete("open");
    history.replaceState(null, "", location.pathname + (q.size ? "?" + q : ""));
    sync();
  }
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-open]");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();
    history.pushState({ viewer: true }, "", a.href);
    sync();
  });
  $("v-close").addEventListener("click", close);
  box.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  document.addEventListener("kp:loaded", sync);
  addEventListener("popstate", sync);                       // at once, not after the page has loaded again
  addEventListener("resize", () => box.open && paint());
  // The status bar is behind the large view, so what it says shows here too.
  new MutationObserver(() => { if (box.open) $("v-said").textContent = [$("said").textContent, $("result-text").textContent].filter(Boolean).join(". "); })
    .observe($("said"), { childList: true });
  sync();
})();
