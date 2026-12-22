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
