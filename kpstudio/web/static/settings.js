// The Settings page: picks this device's theme. kpTheme (base.html) stores and paints it.
(() => {
  const paint = () => {
    const own = kpTheme.own(), now = document.documentElement.dataset.theme;
    document.getElementById("theme-now").textContent = `This device ${own ? "uses" : "follows the default:"} ${kpTheme.names[now]}`;
    document.getElementById("theme-follow").setAttribute("aria-pressed", !own);
    document.querySelectorAll("[data-use-theme]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.useTheme === own));
  };
  document.addEventListener("click", (e) => {
    const button = e.target.closest("[data-use-theme], #theme-follow");
    if (button) kpTheme.pick(button.dataset.useTheme || "");
  });
  document.addEventListener("kp:theme", paint);
  document.addEventListener("kp:loaded", paint);
  paint();
})();
