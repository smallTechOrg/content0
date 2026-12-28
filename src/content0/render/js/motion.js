// The renderer's motion script (Phase 3, P3-B), only in video pages: numbers count up while they arrive, and
// outside capture the video plays and loops by itself (the editor's live preview). Written by code; the page's
// content security policy allows exactly this source by its hash.
(() => {
  const root = document.documentElement;
  const NUMBER = /^(\D*?)(\d{1,3}(?:[,  ]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(.*)$/s;
  const targets = [];
  if (root.getAttribute("data-count-up") === "1") {
    for (const el of document.querySelectorAll('[data-part="value"], [data-part="stat_value"], [data-part="bar_value"]')) {
      if (el.children.length > 0) continue;
      const text = el.textContent || "";
      const match = text.match(NUMBER);
      if (!match) continue;
      const raw = match[2];
      const sep = (raw.match(/[,  ]/) || [","])[0];
      const value = parseFloat(raw.split(sep).join(""));
      if (!isFinite(value)) continue;
      targets.push({ el, text, pre: match[1], post: match[3], value, decimals: (raw.split(".")[1] || "").length, grouped: raw.includes(sep) && sep !== ".", sep });
    }
  }
  const format = (t, v) => {
    let s = v.toFixed(t.decimals);
    if (t.grouped) {
      const [whole, part] = s.split(".");
      s = whole.replace(/\B(?=(\d{3})+(?!\d))/g, t.sep) + (part ? "." + part : "");
    }
    return t.pre + s + t.post;
  };
  const tick = () => {
    for (const t of targets) {
      const a = t.el.getAnimations()[0];
      const p = a ? a.effect.getComputedTiming().progress : 1;
      const q = p === null || p === undefined ? 1 : p;
      if (q >= 1) {
        if (t.el.textContent !== t.text) t.el.textContent = t.text;
      } else {
        const eased = 1 - Math.pow(1 - q, 3);
        t.el.textContent = format(t, t.value * eased);
      }
    }
  };
  window.__c0tick = tick;
  tick();
  if (window.__c0paused) return;
  // live playback: loop the whole video, at the editor's speed (the list is kept: a finished animation that
  // fills only backwards drops out of getAnimations())
  const speed = parseFloat(root.getAttribute("data-speed") || "1") || 1;
  const all = document.getAnimations();
  for (const a of all) a.playbackRate = speed;
  let waiting = false;
  const frame = () => {
    if (!waiting && all.length && all.every((a) => a.playState === "finished")) {
      waiting = true;
      setTimeout(() => { for (const a of all) { a.currentTime = 0; a.play(); } waiting = false; }, 600 / speed);
    }
    tick();
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
})();
