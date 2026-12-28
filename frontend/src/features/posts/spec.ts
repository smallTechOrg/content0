// Helpers over the on-image specs: one slide for an image, the slides of a carousel, the scenes of a video.
import type { AnySpec, CarouselSpec, AssetKind, Scene, SlideSpec, VideoSpec, Visual, VisualType } from "../../api/types";

export const CAROUSEL_MIN = 3;
export const CAROUSEL_MAX = 10;
export const SCENES_MIN = 1;
export const SCENES_MAX = 5;
export const HOLD_MIN = 1500;
export const HOLD_MAX = 6000;

export function cloneSpec<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export function slidesOf(kind: AssetKind, spec: AnySpec): SlideSpec[] {
  if (kind === "carousel") return (spec as CarouselSpec).slides ?? [];
  if (kind === "video") return ((spec as VideoSpec).scenes ?? []).map((scene) => scene.slide);
  return [spec as SlideSpec];
}

/** Carousel and video specs carry a list; the kind is read from the shape when it is not known. */
export function slidesOfAny(spec: AnySpec): SlideSpec[] {
  if (Array.isArray((spec as CarouselSpec).slides)) return (spec as CarouselSpec).slides;
  if (Array.isArray((spec as VideoSpec).scenes)) return (spec as VideoSpec).scenes.map((scene) => scene.slide);
  return [spec as SlideSpec];
}

export function withSlide(kind: AssetKind, spec: AnySpec, index: number, slide: SlideSpec): AnySpec {
  if (kind === "carousel") {
    const carousel = spec as CarouselSpec;
    return { ...carousel, slides: carousel.slides.map((item, position) => (position === index ? slide : item)) };
  }
  if (kind === "video") {
    const video = spec as VideoSpec;
    return { ...video, scenes: video.scenes.map((scene, position) => (position === index ? { ...scene, slide } : scene)) };
  }
  return slide;
}

export function blankSlide(like?: SlideSpec): SlideSpec {
  return {
    series_label: like?.series_label ?? "",
    headline: "",
    highlight: [],
    visual: { type: "quote", text: "", attribution: null },
    footer: { source: like?.footer.source ?? null, basis: like?.footer.basis ?? null },
  };
}

export function addSlide(kind: AssetKind, spec: AnySpec, after: number): AnySpec {
  if (kind === "carousel") {
    const carousel = spec as CarouselSpec;
    const slides = [...carousel.slides];
    slides.splice(after + 1, 0, blankSlide(slides[after]));
    return { ...carousel, slides };
  }
  if (kind === "video") {
    const video = spec as VideoSpec;
    const scenes: Scene[] = [...video.scenes];
    scenes.splice(after + 1, 0, { slide: blankSlide(scenes[after]?.slide), hold_ms: scenes[after]?.hold_ms ?? 2500 });
    return { ...video, scenes };
  }
  return spec;
}

export function removeSlide(kind: AssetKind, spec: AnySpec, index: number): AnySpec {
  if (kind === "carousel") {
    const carousel = spec as CarouselSpec;
    return { ...carousel, slides: carousel.slides.filter((_, position) => position !== index) };
  }
  if (kind === "video") {
    const video = spec as VideoSpec;
    return { ...video, scenes: video.scenes.filter((_, position) => position !== index) };
  }
  return spec;
}

/** A fresh visual of another type, carrying over the words and numbers that have a place in it. */
export function convertVisual(type: VisualType, from: Visual): Visual {
  if (type === from.type) return from;
  const texts: { label: string; value: string }[] = [];
  if (from.type === "hero_number") texts.push({ label: from.caption, value: from.value });
  if (from.type === "stat_rows") from.rows.forEach((row) => texts.push({ label: row.caption, value: row.value }));
  if (from.type === "compare_bars" || from.type === "ranked_bars") from.bars.forEach((bar) => texts.push({ label: bar.label, value: bar.value_text }));
  if (from.type === "steps") from.steps.forEach((step) => texts.push({ label: step.title, value: "" }));
  if (from.type === "quote") texts.push({ label: from.text, value: "" });
  const first = texts[0] ?? { label: "", value: "" };
  const number = (text: string) => {
    const parsed = Number.parseFloat(text.replace(/[^0-9.-]/g, ""));
    return Number.isFinite(parsed) ? parsed : 0;
  };
  switch (type) {
    case "hero_number":
      return { type, value: first.value.slice(0, 24), caption: first.label.slice(0, 200) };
    case "stat_rows":
      return {
        type,
        rows: (texts.length ? texts : [first]).slice(0, 6).map((item) => ({ value: item.value.slice(0, 24), percent: Math.max(0, Math.min(100, number(item.value))), caption: item.label.slice(0, 160) })),
      };
    case "compare_bars": {
      const pair = [texts[0] ?? first, texts[1] ?? { label: "", value: "" }];
      return { type, bars: pair.map((item) => ({ label: item.label.slice(0, 60), value_text: item.value.slice(0, 24), value: number(item.value) })), changed_index: 1, changed_role: "highlight", moved: true, axis_label: null };
    }
    case "ranked_bars":
      return { type, bars: (texts.length ? texts : [first]).slice(0, 12).map((item) => ({ label: item.label.slice(0, 60), value_text: item.value.slice(0, 24), value: number(item.value) })), key_index: 0 };
    case "steps":
      return { type, steps: (texts.length ? texts : [first]).slice(0, 10).map((item) => ({ title: item.label.slice(0, 80), detail: null })) };
    default:
      return { type: "quote", text: first.label.slice(0, 400), attribution: null };
  }
}

/** One line of plain text that says what a visual shows (history view). */
export function visualSummary(visual: Visual | undefined): string {
  if (!visual) return "";
  switch (visual.type) {
    case "hero_number":
      return `${visual.value} ${visual.caption}`.trim();
    case "stat_rows":
      return visual.rows.map((row) => `${row.value} ${row.caption}`.trim()).join("; ");
    case "compare_bars":
    case "ranked_bars":
      return visual.bars.map((bar) => `${bar.label}: ${bar.value_text}`).join("; ");
    case "steps":
      return visual.steps.map((step, index) => `${index + 1}. ${step.title}`).join(" ");
    case "quote":
      return visual.attribution ? `"${visual.text}" (${visual.attribution})` : `"${visual.text}"`;
    default:
      return "";
  }
}
