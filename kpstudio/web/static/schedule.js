// The Schedule tab's filters. They hide cards in the page instead of loading it again: a load reads the Sheet and drops unsaved edits.
(() => {
  const $ = (id) => document.getElementById(id);
  const KEYS = ["status", "app", "q"];
  const asked = new URLSearchParams(location.search);
  const now = Object.fromEntries(KEYS.map((k) => [k, asked.get(k) || ""]));

  const fits = (row, f) => (!f.status || row.dataset.status === f.status)
    && (!f.app || row.dataset.apps.split(" ").includes(f.app))
    && row.dataset.title.includes(f.q.trim().toLowerCase());

  function paint() {
    if (!$("queue-filters")) return;
    const rows = [...document.querySelectorAll("[data-row]")];
    rows.forEach((row) => (row.hidden = !fits(row, now)));
    document.querySelectorAll("[data-group]").forEach((group) => {
      const n = group.querySelectorAll("[data-row]:not([hidden])").length;
      group.hidden = !n;
      group.querySelector("[data-shown]").textContent = n;
    });
    document.querySelectorAll("[data-filter]").forEach((pill) => {
      const { filter, value } = pill.dataset, on = now[filter] === value;
      const n = rows.filter((row) => fits(row, { ...now, [filter]: value })).length;
      pill.setAttribute("aria-pressed", on);
      pill.querySelector("[data-count]").textContent = n;
    });
    if ($("q").value !== now.q) $("q").value = now.q;
    const shown = rows.filter((row) => !row.hidden).length, active = KEYS.some((k) => now[k]);
    document.querySelector("[data-clear]").hidden = !active;
    $("queue-none").hidden = shown > 0;
    $("queue-said").textContent = active ? `${shown} of ${rows.length} rows shown` : "";
  }

  function change(values) {
    Object.assign(now, values);
    const q = new URLSearchParams(KEYS.filter((k) => now[k]).map((k) => [k, now[k]]));
    history.replaceState(null, "", location.pathname + (q.size ? "?" + q : ""));      // so it stays after a button's reload
    paint();
  }

  document.addEventListener("click", (e) => {
    const pill = e.target.closest("[data-filter]");
    if (pill) change({ [pill.dataset.filter]: now[pill.dataset.filter] === pill.dataset.value ? "" : pill.dataset.value });
    if (e.target.closest("[data-clear]")) {
      change({ status: "", app: "", q: "" });
      $("q").focus();                                      // the button is gone now
    }
  });
  document.addEventListener("input", (e) => { if (e.target.id === "q") change({ q: e.target.value }); });
  document.addEventListener("kp:loaded", paint);
  paint();
})();
