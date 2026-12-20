/* The DOM report: what the page really shows, measured. Returns plain data for every slide. */
(function () {
  "use strict";

  function hex(value) {
    var m = /rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)/.exec(value || "");
    if (!m) { return null; }
    if (m[4] !== undefined && parseFloat(m[4]) === 0) { return null; }
    function h(v) { var s = Math.round(parseFloat(v)).toString(16).toUpperCase(); return s.length < 2 ? "0" + s : s; }
    return "#" + h(m[1]) + h(m[2]) + h(m[3]);
  }

  function firstFamily(value) {
    var first = (value || "").split(",")[0].trim();
    return first.replace(/^["']|["']$/g, "").replace(/\\(.)/g, "$1");
  }

  function relBox(rect, origin) {
    function r(v) { return Math.round(v * 100) / 100; }
    return { x: r(rect.left - origin.left), y: r(rect.top - origin.top), w: r(rect.width), h: r(rect.height) };
  }

  function textMetrics(el) {
    var range = document.createRange();
    range.selectNodeContents(el);
    var rects = range.getClientRects();
    var left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity, mids = [];
    for (var i = 0; i < rects.length; i++) {
      var r = rects[i];
      if (r.width < 0.5 || r.height < 0.5) { continue; }
      left = Math.min(left, r.left); top = Math.min(top, r.top);
      right = Math.max(right, r.right); bottom = Math.max(bottom, r.bottom);
      var mid = r.top + r.height / 2, seen = false;
      for (var j = 0; j < mids.length; j++) { if (Math.abs(mids[j] - mid) < r.height * 0.5) { seen = true; break; } }
      if (!seen) { mids.push(mid); }
    }
    if (!mids.length) { var b = el.getBoundingClientRect(); return { rect: b, lines: 0 }; }
    return { rect: { left: left, top: top, width: right - left, height: bottom - top, right: right, bottom: bottom },
             lines: mids.length };
  }

  function fontLoaded(family, weight, style) {
    var ok = false;
    document.fonts.forEach(function (face) {
      if (ok || face.status !== "loaded") { return; }
      if (firstFamily(face.family) !== family) { return; }
      if ((face.style || "normal") !== style) { return; }
      var range = String(face.weight || "400").split(/\s+/).map(function (w) {
        return w === "normal" ? 400 : (w === "bold" ? 700 : parseFloat(w));
      });
      var low = range[0], high = range.length > 1 ? range[1] : range[0];
      if (low === high || (weight >= low && weight <= high)) { ok = true; }
    });
    return ok;
  }

  function collectSlide(slide, effects) {
    var origin = slide.getBoundingClientRect();
    var scene = parseInt(slide.getAttribute("data-scene"), 10) || 0;
    var width = origin.width, height = origin.height;
    var out = { scene: scene, background: hex(getComputedStyle(slide).backgroundColor), texts: [], shapes: [],
                images: [] };

    slide.querySelectorAll("[data-layer][data-role]").forEach(function (el) {
      var cs = getComputedStyle(el);
      var size = parseFloat(cs.fontSize) || 0;
      var family = firstFamily(cs.fontFamily);
      var weight = parseInt(cs.fontWeight, 10) || 400;
      var m = textMetrics(el);
      var box = relBox(m.rect, origin);
      var maxLines = parseInt(el.getAttribute("data-max-lines"), 10) || 99;
      var outside = box.x < -0.5 || box.y < -0.5 || box.x + box.w > width + 0.5 || box.y + box.h > height + 0.5;
      var runs = [];
      el.querySelectorAll(".hl").forEach(function (span) {
        runs.push({ text: span.textContent, color: hex(getComputedStyle(span).color) });
      });
      var spacing = parseFloat(cs.letterSpacing);
      out.texts.push({
        part: el.getAttribute("data-layer"), text_role: el.getAttribute("data-role"), text: el.textContent,
        scene: scene, font_family: family, font_weight: weight,
        font_loaded: fontLoaded(family, weight, cs.fontStyle === "italic" ? "italic" : "normal"),
        font_size_px: Math.round(size * 100) / 100,
        letter_spacing_em: size && !isNaN(spacing) ? Math.round(spacing / size * 10000) / 10000 : 0,
        text_transform: cs.textTransform || "none", color: hex(cs.color), highlight_runs: runs, box: box,
        lines: m.lines,
        overflow: el.getAttribute("data-overflow") === "1" || m.lines > maxLines ||
                  el.scrollWidth > el.clientWidth + 1 || outside
      });
    });

    slide.querySelectorAll("[data-shape]").forEach(function (el) {
      var cs = getComputedStyle(el);
      var sides = ["Top", "Right", "Bottom", "Left"], strokeWidth = 0, stroke = null;
      sides.forEach(function (side) {
        var w = parseFloat(cs["border" + side + "Width"]) || 0;
        if (w > strokeWidth && cs["border" + side + "Style"] !== "none") {
          strokeWidth = w; stroke = hex(cs["border" + side + "Color"]);
        }
      });
      out.shapes.push({
        part: el.getAttribute("data-shape"), role: el.getAttribute("data-color-role") || "",
        fill: hex(cs.backgroundColor), stroke: stroke, stroke_width: Math.round(strokeWidth * 100) / 100,
        radius: parseFloat(cs.borderTopLeftRadius) || 0, box: relBox(el.getBoundingClientRect(), origin),
        scene: scene
      });
    });

    slide.querySelectorAll("img[data-file-id]").forEach(function (el) {
      out.images.push({
        part: el.getAttribute("data-layer") || "logo", file_id: el.getAttribute("data-file-id"),
        box: relBox(el.getBoundingClientRect(), origin),
        natural_ratio: el.naturalHeight ? Math.round(el.naturalWidth / el.naturalHeight * 10000) / 10000 : 0,
        scene: scene
      });
    });

    var all = slide.querySelectorAll("*");
    function scan(el) {
      var cs = getComputedStyle(el);
      var image = cs.backgroundImage || "none";
      if (image.indexOf("gradient") !== -1) { effects.gradient = true; }
      if (image.indexOf("url(") !== -1) { effects.photo = true; }
      if ((cs.boxShadow && cs.boxShadow !== "none") || (cs.textShadow && cs.textShadow !== "none") ||
          (cs.filter && cs.filter.indexOf("shadow") !== -1)) { effects.shadow = true; }
      if ((cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) ||
          parseFloat(cs.webkitTextStrokeWidth) > 0) { effects.outline = true; }
      var tag = el.tagName.toLowerCase();
      if ((tag === "img" && !el.hasAttribute("data-file-id")) || tag === "picture" || tag === "video" ||
          tag === "canvas") { effects.photo = true; }
    }
    scan(slide);
    for (var i = 0; i < all.length; i++) { scan(all[i]); }
    return out;
  }

  var effects = {};
  var slides = [];
  document.querySelectorAll(".slide").forEach(function (slide) { slides.push(collectSlide(slide, effects)); });
  return { slides: slides, effects: Object.keys(effects).sort() };
})()
