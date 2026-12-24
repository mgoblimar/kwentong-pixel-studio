// Write tab: the new-idea form and the note editor. The editor keeps a copy of unsaved text
// in this browser (a tablet may drop a tab in the background) and warns before leaving.
(() => {
  const $ = (id) => document.getElementById(id);
  const store = (key) => "kpstudio:draft:" + key;
  let dirty = false;

  function setup() {
    const series = $("idea-series");
    if (series) {
      const numbers = JSON.parse(series.dataset.numbers || "{}");
      const paint = () => {
        $("new-series-field").hidden = series.value !== "new";
        $("idea-number").placeholder = numbers[series.value] || "01";
      };
      series.addEventListener("change", paint);
      paint();
    }
    const box = $("note-body");
    if (!box) return;
    dirty = false;
    const key = store(box.dataset.draftKey);
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (saved && saved.text === box.value) localStorage.removeItem(key);
    else if (saved) {
      $("restore").hidden = false;
      $("restore").textContent = saved.version === box.dataset.version ? "Restore unsaved text" : "Restore unsaved text (from an older copy)";
      $("restore").onclick = () => {
        box.value = saved.text;
        $("restore").hidden = true;
        changed();
      };
    }
    function changed() {
      dirty = true;
      $("dirty").textContent = "Unsaved changes";
      localStorage.setItem(key, JSON.stringify({ version: box.dataset.version, text: box.value }));
    }
    box.addEventListener("input", changed);
  }

  addEventListener("beforeunload", (e) => {
    if (dirty) e.preventDefault();
  });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s" && $("note-body")) {
      e.preventDefault();
      document.querySelector('button[data-action="save"]')?.click();
    }
  });
  document.addEventListener("kp:loaded", setup);
  setup();
})();
