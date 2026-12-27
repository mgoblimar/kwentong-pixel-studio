// The To check tab that was: its links went to a #section, which a browser keeps through the redirect but never sends to the server.
(() => {
  const OLD = { previews: "watch", "to-post": "post", dances: "dance", "add-video": "dance", danced: "dance", scripts: "script", hooks: "hook", drafts: "art", checklists: "checklist" };
  const section = location.hash.slice(1);
  if (Object.hasOwn(OLD, section)) location.replace("/?reason=" + OLD[section]);
  else if (section === "batches") location.replace("/art?view=batches");
})();
// A card plays its GIF while the pointer or focus is on it; otherwise it is one still frame.
(() => {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const play = (e, on) => {
    const card = e.target.closest?.(".card"), img = card?.querySelector("img[data-gif]");
    if (!img || (e.relatedTarget && card.contains(e.relatedTarget))) return;
    img.dataset.still ||= img.src;
    img.src = on ? img.dataset.gif : img.dataset.still;
  };
  document.addEventListener("mouseover", (e) => play(e, true));
  document.addEventListener("mouseout", (e) => play(e, false));
  document.addEventListener("focusin", (e) => play(e, true));
  document.addEventListener("focusout", (e) => play(e, false));
})();
// The filter drawer, the Views menu, the keys, and the columns that scroll sideways on a narrow screen.
(() => {
  const $ = (id) => document.getElementById(id);
  const typing = (el) => el?.matches("textarea, select, input:not([type=checkbox])") || el?.isContentEditable;
  function shut(id) {
    const box = $(id), inside = box?.contains(document.activeElement);
    if (!box?.open) return false;
    box.open = false;
    if (inside) box.querySelector("summary").focus();
    return true;
  }
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-close-filters]")) {
      shut("filters");
      $("filters")?.scrollIntoView({ block: "nearest" });
    }
    if (!e.target.closest("#views") || e.target.closest("#views a")) shut("views");      // picked one, or clicked elsewhere
    const jump = e.target.closest("[data-jump]");
    if (jump) $("board").scrollTo({ left: $(jump.dataset.jump).offsetLeft });
  });
  // First in line, so an open result is still seen here: Esc closes that one before the drawer.
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || !$("filters")) return;
    if (e.key === "Escape") {
      if ($("result").hidden && !document.querySelector("dialog[open]")) shut("views") || shut("filters");
    } else if (typing(e.target)) return;
    else if (e.key === "/") {
      e.preventDefault();
      $("q").focus();
      $("q").select();
    } else if (e.key.toLowerCase() === "f") {
      e.preventDefault();
      $("filters").open = true;
      $("filters").querySelector("input").focus();
    }
  }, true);

  let left = 0;                                              // a soft load brings a new board, which starts at its first column
  document.addEventListener("scroll", (e) => { if (e.target.id === "board") left = e.target.scrollLeft; }, true);
  document.addEventListener("kp:loaded", () => { if ($("board")) $("board").scrollLeft = left; });
  if (location.hash === "#filters" && $("filters")) $("filters").open = true;
})();
