// The Upload panel on a short's page: what the confirm box says, the live YouTube status, and sharing to TikTok.
(() => {
  const $ = (id) => document.getElementById(id);
  let video = { url: "", file: null };                      // kept across soft reloads, so it loads once

  // ---- text and answers
  const hashtags = (text) => [...new Set(text.split(/[\s,#]+/).filter(Boolean))].map((t) => "#" + t).join(" ");      // as post.py saves them
  function paint() {
    if (!$("upload")) return;
    const changed = ["post-title", "post-caption", "post-hashtags"].some((id) => {
      const tidy = id === "post-hashtags" ? hashtags : (text) => text.trim();
      return $(id) && tidy($(id).value) !== tidy($(id).defaultValue);
    });
    if ($("post-dirty")) $("post-dirty").textContent = changed ? "Not saved yet. Upload saves it first." : "";
    const sound = $("ask-sound")?.selectedOptions[0].textContent;
    const answers = [`Sound: ${sound}`, $("ask-kids")?.checked ? "Not made for kids" : "MADE FOR KIDS", `AI label: ${$("ask-ai")?.checked ? "yes" : "no"}`];
    document.querySelectorAll("button[data-asks]").forEach((b) => (b.dataset.confirm = [b.dataset.asks, ...answers].join("\n")));
  }
  document.addEventListener("input", paint);
  document.addEventListener("change", paint);

  // ---- YouTube, while an upload of this short runs
  document.addEventListener("kp:status", ({ detail }) => {
    if (!$("youtube-state") || detail.running !== "upload " + $("upload").dataset.ref) return;
    $("youtube-state").textContent = detail.stage ? "Processing" : "Uploading";
    $("youtube-state").className = "state busy";
    $("youtube-text").textContent = detail.stage || "Sending the video to YouTube";
    $("youtube-text").className = "small muted";
    $("youtube-text").hidden = false;
  });

  // ---- TikTok
  const sharedKey = () => "kpstudio:shared:" + $("upload").dataset.ref;
  const caption = () => [$("post-caption")?.value.trim(), $("card-tiktok").dataset.credit, hashtags($("post-hashtags")?.value ?? "")].filter(Boolean).join("\n\n");
  const canShare = (file) => !!navigator.canShare && navigator.canShare({ files: [file] });

  function paintShared() {
    const at = localStorage.getItem(sharedKey());            // on this device only: the app cannot see TikTok
    $("tiktok-state").textContent = at ? "Shared" : "Not sent";
    $("tiktok-state").className = at ? "state good" : "state";
    $("tiktok-state").title = at ? "Shared from this device on " + new Date(Number(at)).toLocaleString() : "";
  }
  function copyCaption() {
    const text = caption();
    if (!text || text.includes("TODO")) {
      kp.toast("Finish the caption first", "It is empty or still says TODO.", "bad");
      return null;
    }
    return (navigator.clipboard?.writeText(text) ?? Promise.reject()).then(() => true, () => false);
  }
  async function share() {
    const copying = copyCaption();                           // no waiting for the network here: Android only allows it right after the tap
    if (!copying) return;
    const copied = await copying;
    try {
      await navigator.share({ files: [video.file] });
    } catch (e) {
      if (e.name === "AbortError") return kp.toast("Not shared", "The share sheet was closed.", "", { brief: true });
      return kp.toast("Could not share", "Use Download, then add the video in TikTok yourself.", "bad");
    }
    localStorage.setItem(sharedKey(), Date.now());
    if ($("tiktok-state")) paintShared();
    kp.toast("Shared", copied ? "The caption is copied: paste it in TikTok." : "The caption could not be copied. Use Copy caption.", copied ? "good" : "bad");
  }
  async function loadVideo() {
    const url = $("card-tiktok").dataset.video, name = $("card-tiktok").dataset.name;
    if (!canShare(new File(["x"], name, { type: "video/mp4" }))) return;      // Download stays
    $("share-tiktok").hidden = false;
    if (video.url !== url) {
      try {
        const res = await fetch(url);
        if (!res.ok) throw new Error();
        video = { url, file: new File([await res.blob()], name, { type: "video/mp4" }) };
      } catch {
        if ($("share-tiktok")) $("share-tiktok").hidden = true;
        return;
      }
    }
    if ($("card-tiktok")?.dataset.video !== url) return;     // the page changed meanwhile
    if (!canShare(video.file)) return void ($("share-tiktok").hidden = true);
    $("download-video").hidden = true;
    $("share-tiktok").textContent = "Share to TikTok";
    $("share-tiktok").disabled = false;
  }

  function setup() {
    paint();
    if (!$("card-tiktok")) return;
    paintShared();
    $("share-tiktok").onclick = share;
    $("copy-caption").onclick = async () => {
      const copying = copyCaption();
      if (!copying) return;
      if (await copying) kp.toast("Copied", "", "good", { brief: true });
      else kp.toast("Could not copy", "The browser blocked the clipboard.", "bad");
    };
    loadVideo();
  }
  document.addEventListener("kp:loaded", setup);
  setup();
})();
