// The tabs on a short's page. The open one is in the address (#upload), so a link can open it and a soft load keeps it.
(() => {
  function show() {
    const tabs = [...document.querySelectorAll(".tab")];
    if (!tabs.length) return;
    let to = null;
    try { to = document.getElementById(decodeURIComponent(location.hash.slice(1))); } catch { /* not a name we wrote */ }
    const open = to?.closest(".tab") || tabs[0];
    tabs.forEach((tab) => (tab.hidden = tab !== open));
    document.querySelectorAll(".tabs a").forEach((a) => {
      if (a.hash === "#" + open.id) a.setAttribute("aria-current", "true");
      else a.removeAttribute("aria-current");
    });
    const strip = document.querySelector(".timeline"), now = strip?.querySelector(".now");
    if (now) strip.scrollLeft = now.offsetLeft - (strip.clientWidth - now.clientWidth) / 2;
  }
  document.addEventListener("click", (e) => {
    const a = e.target.closest(".tabs a");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();                                      // no jump, and no history entry per tab
    history.replaceState(history.state, "", a.hash);
    show();
  });
  addEventListener("hashchange", show);
  document.addEventListener("kp:loaded", show);
  show();
})();
