// The owner's saved views of the board: {name, query} in this browser. Listed in the Views menu on Shorts and on the Settings page.
(() => {
  const KEY = "kpstudio:views";
  function read() {
    try {
      const found = JSON.parse(localStorage.getItem(KEY));
      return Array.isArray(found) ? found.filter((v) => typeof v?.name === "string" && typeof v?.query === "string") : [];
    } catch {
      return [];
    }
  }
  function write(views) {
    localStorage.setItem(KEY, JSON.stringify(views));
    paint();
  }
  function item(view) {
    const li = document.createElement("li"), a = document.createElement("a"), remove = document.createElement("button");
    a.href = "/" + (view.query ? "?" + view.query : "");
    a.textContent = view.name;
    if (document.getElementById("views")) a.dataset.soft = "";      // only the board can swap to it without a page load
    remove.type = "button";
    remove.textContent = "Delete";
    remove.setAttribute("aria-label", "Delete view " + view.name);
    remove.onclick = () => {
      if (!confirm(`Delete the view "${view.name}"?`)) return;
      const box = remove.closest("details, section");
      write(read().filter((v) => v.name !== view.name));
      box?.querySelector("summary, a")?.focus();
    };
    li.append(a, remove);
    return li;
  }
  function paint() {
    const views = read();
    document.querySelectorAll("[data-saved-views]").forEach((list) => {
      list.replaceChildren(...views.map(item));
      list.hidden = !views.length;
    });
    document.querySelectorAll("[data-no-views]").forEach((el) => (el.hidden = !!views.length));
  }
  function save() {
    const name = prompt("Name this view:")?.trim();
    if (!name) return;
    const views = read(), at = views.findIndex((v) => v.name === name);
    if (at >= 0 && !confirm(`Replace the view "${name}"?`)) return;
    views.splice(at >= 0 ? at : views.length, at >= 0 ? 1 : 0, { name, query: location.search.slice(1) });
    write(views);
    kp.result("View saved", name, "good", { brief: true });
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(location.href);
      kp.result("Link copied", "", "good", { brief: true });
    } catch {
      kp.result("Could not copy", location.href, "bad");
    }
  }
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-save-view]")) save();
    if (e.target.closest("[data-copy-link]")) copy();
  });
  addEventListener("storage", (e) => e.key === KEY && paint());      // saved in another tab
  document.addEventListener("kp:loaded", paint);
  paint();
})();
