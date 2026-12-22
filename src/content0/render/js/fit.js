/* In-page text fitting. For every text layer: the largest size between its start and its minimum at which
   the wrapped text keeps to its line limit and its box, shrinking by a factor of 0.92. Never an ellipsis:
   text that cannot fit at the minimum is marked data-overflow="1" and reported. */
(function () {
  "use strict";
  var SHRINK = 0.92;
  var FLOOR = 0.5;
  var COMFORT = 0.8;

  function num(el, name) { return parseFloat(el.getAttribute(name)) || 0; }

  function lineCount(el) {
    var range = document.createRange();
    range.selectNodeContents(el);
    var rects = range.getClientRects();
    var mids = [];
    for (var i = 0; i < rects.length; i++) {
      var r = rects[i];
      if (r.width < 0.5 || r.height < 0.5) { continue; }
      var mid = r.top + r.height / 2;
      var seen = false;
      for (var j = 0; j < mids.length; j++) {
        if (Math.abs(mids[j] - mid) < r.height * 0.5) { seen = true; break; }
      }
      if (!seen) { mids.push(mid); }
    }
    return mids.length;
  }

  function inkRect(el) {
    var range = document.createRange();
    range.selectNodeContents(el);
    var rects = range.getClientRects();
    var top = Infinity, bottom = -Infinity;
    for (var i = 0; i < rects.length; i++) {
      if (rects[i].width < 0.5 || rects[i].height < 0.5) { continue; }
      top = Math.min(top, rects[i].top);
      bottom = Math.max(bottom, rects[i].bottom);
    }
    return top === Infinity ? null : { top: top, bottom: bottom };
  }

  /* A line height below the font's ascent plus descent lets the glyphs (the content area that collect.js
     measures) stick out of the line box. At the top or bottom of the slide, with nothing between the text and
     the edge, that crosses the safe margin: pad the text layer by exactly the overhang. */
  function keepInkInside(slide) {
    var cs = getComputedStyle(slide);
    var frame = slide.getBoundingClientRect();
    var top = frame.top + (parseFloat(cs.paddingTop) || 0);
    var bottom = frame.bottom - (parseFloat(cs.paddingBottom) || 0);
    var layers = slide.querySelectorAll("[data-layer][data-role]");
    for (var i = 0; i < layers.length; i++) {
      var el = layers[i];
      if (el.closest(".visual")) { continue; }
      var ink = inkRect(el);
      if (!ink) { continue; }
      var above = top - ink.top, below = ink.bottom - bottom;
      if (above > 0.01) { el.style.paddingTop = (Math.ceil(above * 100) / 100) + "px"; }
      if (below > 0.01) { el.style.paddingBottom = (Math.ceil(below * 100) / 100) + "px"; }
    }
  }

  function textFits(el) {
    return lineCount(el) <= (num(el, "data-max-lines") || 99) && el.scrollWidth <= el.clientWidth + 1;
  }

  function setSize(el, px) { el.style.fontSize = (Math.round(px * 100) / 100) + "px"; }

  function fitSingle(el, extra) {
    var start = num(el, "data-fit-start");
    var min = Math.min(num(el, "data-fit-min"), start);
    var size = start;
    setSize(el, size);
    while (!(textFits(el) && (!extra || extra())) && size > min + 0.01) {
      size = Math.max(min, size * SHRINK);
      setSize(el, size);
    }
    if (!textFits(el)) { el.setAttribute("data-overflow", "1"); }
  }

  function fitGroup(box) {
    var inner = box.querySelector(".v");
    var texts = Array.prototype.slice.call(box.querySelectorAll("[data-fit-start]"));
    function groupFits() {
      return inner.scrollHeight <= box.clientHeight + 1 && inner.scrollWidth <= box.clientWidth + 1;
    }
    function allFit() {
      for (var i = 0; i < texts.length; i++) { if (!textFits(texts[i])) { return false; } }
      return groupFits();
    }
    var k = 1;
    var tall = false;
    for (;;) {
      box.style.setProperty("--k", String(Math.round(k * 10000) / 10000));
      for (var i = 0; i < texts.length; i++) {
        var start = num(texts[i], "data-fit-start");
        setSize(texts[i], Math.max(Math.min(num(texts[i], "data-fit-min"), start), start * k));
      }
      if (allFit()) { break; }
      tall = inner.scrollHeight > box.clientHeight + 1;     // what stood in the way at this size
      if (k * SHRINK < FLOOR) { break; }
      k *= SHRINK;
    }
    var limit = box.getBoundingClientRect();
    var spills = !groupFits();
    texts.forEach(function (el) { el.removeAttribute("data-overflow"); });
    texts.forEach(function (el) {
      var r = el.getBoundingClientRect();
      var outside = spills && (r.bottom > limit.bottom + 1 || r.right > limit.right + 1 ||
                               r.top < limit.top - 1 || r.left < limit.left - 1);
      if (!textFits(el) || outside) { el.setAttribute("data-overflow", "1"); }
    });
    return { k: k, ok: !spills && !box.querySelector("[data-overflow]"), tall: tall };
  }

  function fitSlide(slide) {
    var body = slide.querySelector(".body");
    var maxHeadline = num(slide, "data-headline-max");
    function bodyFits() { return !body || body.scrollHeight <= body.clientHeight + 1; }
    // The headline answers only for its own column: the hero visual is fitted afterwards, on its own.
    var textColumn = slide.querySelector(".col-text");
    function columnFits() { return !textColumn || !body || textColumn.scrollHeight <= body.clientHeight + 1; }
    var singles = slide.querySelectorAll("[data-fit-start]");
    for (var i = 0; i < singles.length; i++) {
      var el = singles[i];
      if (el.closest(".visual")) { continue; }
      if (el.getAttribute("data-layer") === "headline") {
        (function (head) {
          fitSingle(head, function () {
            return (!maxHeadline || head.getBoundingClientRect().height <= maxHeadline + 0.5) && columnFits();
          });
        })(el);
      } else {
        fitSingle(el, null);
      }
    }
    keepInkInside(slide);
    // The headline gives way to a crowded hero visual: while the visual would have to shrink below
    // COMFORT (or does not fit at all), the headline steps down towards its minimum, as long as that
    // actually gives the visual more room.
    var groups = slide.querySelectorAll(".visual");
    var headline = slide.querySelector('[data-layer="headline"][data-fit-start]');
    for (var g = 0; g < groups.length; g++) {
      var result = fitGroup(groups[g]);
      while (headline && result.tall && (result.k < COMFORT || !result.ok)) {
        var size = parseFloat(headline.style.fontSize) || 0;
        var min = Math.min(num(headline, "data-fit-min"), num(headline, "data-fit-start"));
        if (size <= min + 0.01) { break; }
        var before = groups[g].clientHeight;
        setSize(headline, Math.max(min, size * SHRINK));
        if (groups[g].clientHeight <= before) { setSize(headline, size); break; }
        result = fitGroup(groups[g]);
      }
    }
    if (!bodyFits()) {
      var late = slide.querySelectorAll(".body [data-fit-start]");
      var edge = body.getBoundingClientRect();
      for (var n = 0; n < late.length; n++) {
        var rect = late[n].getBoundingClientRect();
        if (rect.bottom > edge.bottom + 1 || rect.right > edge.right + 1) {
          late[n].setAttribute("data-overflow", "1");
        }
      }
    }
  }

  function run() {
    var motion = document.getElementById("motion");
    if (motion && motion.sheet) { motion.sheet.disabled = true; }
    try {
      var slides = document.querySelectorAll(".slide");
      for (var i = 0; i < slides.length; i++) { fitSlide(slides[i]); }
    } finally {
      if (motion && motion.sheet) { motion.sheet.disabled = false; }
      document.documentElement.setAttribute("data-ready", "1");
    }
  }

  function start() {
    var fonts = document.fonts;
    if (!fonts || !fonts.ready) { run(); return; }
    var wanted = [];
    fonts.forEach(function (face) { wanted.push(face.load().catch(function () { return null; })); });
    Promise.all(wanted).then(function () { return fonts.ready; }).then(run, run);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
