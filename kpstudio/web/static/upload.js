// The Upload panel on a short's page: what the confirm box says, the live status of an upload, and sharing to TikTok.
(() => {
  const $ = (id) => document.getElementById(id);
  let video = { url: "", file: null };                      // kept across soft reloads, so it loads once

  // ---- text and answers
  const hashtags = (text) => [...new Set(text.split(/[\s,#]+/).filter(Boolean))].map((t) => "#" + t).join(" ");      // as post.py saves them
  const goes = (card) => (card.id === "card-facebook" && $("fb-draft")?.checked ? card.dataset.draft : card.dataset.goes);
  function says(card) {
    const youtube = card.id === "card-youtube", yes = (id) => ($(id)?.checked ? "yes" : "no");
    const sound = $(youtube ? "ask-sound" : "fb-sound")?.selectedOptions[0].textContent;
    return [`${youtube ? "YouTube" : "Facebook"}: ${goes(card)}`, `Sound: ${sound}`,
      ...(youtube ? [$("ask-kids")?.checked ? "Not made for kids" : "MADE FOR KIDS"] : []), `AI label: ${yes(youtube ? "ask-ai" : "fb-ai")}`].join("\n");
  }
  function paint() {
    if (!$("upload-panel")) return;
    const changed = ["post-title", "post-caption", "post-hashtags"].some((id) => {
      const tidy = id === "post-hashtags" ? hashtags : (text) => text.trim();
      return $(id) && tidy($(id).value) !== tidy($(id).defaultValue);
    });
    if ($("post-dirty")) $("post-dirty").textContent = changed ? "Not saved yet. Upload saves it first." : "";
    if ($("fb-goes")) $("fb-goes").textContent = goes($("card-facebook"));
    const cards = ["youtube", "facebook"].map((name) => $("card-" + name));
    document.querySelectorAll("button[data-asks]").forEach((b) => {
      const own = b.closest("[data-goes]");                  // Upload again asks for its own card, Upload to selected for the ticked ones
      const about = own ? [own] : cards.filter((c) => c.querySelector(".platform-head input")?.checked);
      b.dataset.confirm = [b.dataset.asks, ...about.map(says)].join("\n\n");
    });
  }
  document.addEventListener("input", paint);
  document.addEventListener("change", paint);

  // ---- a card, while its upload runs
  document.addEventListener("kp:status", ({ detail }) => {
    if (!$("upload-panel") || !detail.platform || detail.running !== "upload " + $("upload-panel").dataset.ref) return;
    const state = $(detail.platform + "-state"), text = $(detail.platform + "-text");
    state.textContent = detail.stage ? "Processing" : "Uploading";
    state.className = "state busy";
    text.textContent = detail.stage || "Sending the video to " + { youtube: "YouTube", facebook: "Facebook", tiktok: "TikTok" }[detail.platform];
    text.className = "small muted";
    text.hidden = false;
    const done = $(detail.platform === "youtube" ? "facebook-state" : null);      // Facebook goes first
    if (done?.classList.contains("busy")) {
      done.className = "state";
      done.textContent = "Done, see the result";
      $("facebook-text").hidden = true;
    }
  });

  // ---- TikTok
  const caption = () => [$("post-caption")?.value.trim(), $("card-tiktok").dataset.credit, hashtags($("post-hashtags")?.value ?? "")].filter(Boolean).join("\n\n");
  const canShare = (file) => !!navigator.canShare && navigator.canShare({ files: [file] });

  async function noteShared(ref) {                           // the app cannot see TikTok, so the note keeps that it was shared
    try {
      const res = await fetch("/action/" + ref + "/tiktok-shared", { method: "POST", body: new FormData() });
      return res.ok && (await res.json()).ok;
    } catch {
      return false;
    }
  }
  function copyCaption() {
    const text = caption();
    if (!text || text.includes("TODO")) {
      kp.result("Finish the caption first", "It is empty or still says TODO.", "bad");
      return null;
    }
    return (navigator.clipboard?.writeText(text) ?? Promise.reject()).then(() => true, () => false);
  }
  async function share() {
    const ref = $("upload-panel").dataset.ref;
    const copying = copyCaption();                           // no waiting for the network here: Android only allows it right after the tap
    if (!copying) return;
    const copied = await copying;
    try {
      await navigator.share({ files: [video.file] });
    } catch (e) {
      if (e.name === "AbortError") return kp.result("Not shared", "The share sheet was closed.", "", { brief: true });
      return kp.result("Could not share", "Use Download, then add the video in TikTok yourself.", "bad");
    }
    const noted = await noteShared(ref);
    if (noted && $("upload-panel")?.dataset.ref === ref) await kp.refresh();
    kp.result("Shared", (copied ? "The caption is copied: paste it in TikTok." : "The caption could not be copied. Use Copy TikTok caption.")
      + (noted ? "" : " The note could not be updated, so the card still says Not sent."), copied && noted ? "good" : "bad");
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
    if ($("card-tiktok")?.dataset.video !== url || !$("share-tiktok")) return;      // the page changed meanwhile
    if (!canShare(video.file)) return void ($("share-tiktok").hidden = true);
    $("download-video").hidden = true;
    $("share-tiktok").textContent = "Share to TikTok";
    $("share-tiktok").disabled = false;
  }

  function setup() {
    paint();
    if (!$("share-tiktok")) return;
    $("share-tiktok").onclick = share;
    $("copy-caption").onclick = async () => {
      const copying = copyCaption();
      if (!copying) return;
      if (await copying) kp.result("Copied", "", "good", { brief: true });
      else kp.result("Could not copy", "The browser blocked the clipboard.", "bad");
    };
    loadVideo();
  }
  document.addEventListener("kp:loaded", setup);
  setup();
})();
