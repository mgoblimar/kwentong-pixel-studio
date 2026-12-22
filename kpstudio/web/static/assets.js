// Assets tab: one image large, at the biggest whole-number zoom that fits (?open=<path> in the URL).
(() => {
  const $ = (id) => document.getElementById(id), box = $("viewer");
  let from = null;
  const link = (path) => [...document.querySelectorAll("a[data-open]")].find((a) => a.dataset.open === path);

  function paint() {
    const { w, h } = from.dataset, room = $("v-stage").getBoundingClientRect();
    const zoom = Math.max(1, Math.floor(Math.min((room.width - 32) / w, (room.height - 32) / h)));
    $("v-img").width = w * zoom;
    $("v-img").height = h * zoom;
    $("v-size").textContent = `${w} x ${h} px, shown at ${zoom}x`;
  }
  function sync() {
    const path = new URLSearchParams(location.search).get("open"), a = path && link(path);
    if (!a) {
      if (box.open) { box.close(); $("v-img").removeAttribute("src"); link(from.dataset.open)?.focus(); }
      return;
    }
    from = a;
    if (!box.open) box.showModal();
    $("v-name").textContent = path;
    $("v-img").src = a.dataset.src;
    $("v-img").alt = path;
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
  addEventListener("resize", () => box.open && paint());
  sync();
})();
