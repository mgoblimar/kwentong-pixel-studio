// Action buttons: POST to the server, show the report, then reload so new media appear.
(function () {
  const box = document.querySelector("[data-action-base]");
  if (!box) return;
  const out = box.querySelector(".output");
  const key = "kpstudio:" + location.pathname;

  function show(text, ok) {
    out.hidden = false;
    out.textContent = text;
    out.classList.toggle("bad", !ok);
  }

  const saved = sessionStorage.getItem(key);
  if (saved) {
    sessionStorage.removeItem(key);
    const { text, ok } = JSON.parse(saved);
    show(text, ok);
  }

  box.querySelectorAll("button[data-action]").forEach((button) => {
    button.addEventListener("click", async () => {
      const name = button.dataset.action;
      if (button.dataset.confirm && !confirm(button.dataset.confirm)) return;
      const form = new FormData();
      box.querySelectorAll(".actions input[name], .actions select[name]").forEach((el) => {
        if (el.type !== "checkbox" || el.checked) form.append(el.name, el.type === "checkbox" ? "on" : el.value);
      });
      const buttons = box.querySelectorAll("button[data-action]");
      buttons.forEach((b) => (b.disabled = true));
      const started = Date.now();
      show(name + " running…", true);
      const tick = setInterval(() => show(name + " running… " + Math.round((Date.now() - started) / 1000) + "s", true), 1000);
      try {
        const res = await fetch(box.dataset.actionBase + "/" + name, { method: "POST", body: form });
        const data = res.headers.get("content-type")?.includes("json") ? await res.json() : { ok: false, text: await res.text() };
        clearInterval(tick);
        if (res.status === 409) {
          show(data.text, false);
        } else {
          sessionStorage.setItem(key, JSON.stringify(data));
          location.reload();
          return;
        }
      } catch (err) {
        clearInterval(tick);
        show("error: " + err, false);
      }
      buttons.forEach((b) => (b.disabled = false));
    });
  });
})();
