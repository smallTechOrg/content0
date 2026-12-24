// Comment anchors (A64): the whole post, one caption of a channel, or one slide of a visual. The picker
// encodes an anchor as one string value so a plain <select> can choose it.
import type { Asset, CommentAnchor, PostDetail } from "../../../api/types";
import { channelName } from "../shared";

export type AnchorOption = { value: string; label: string; anchor: CommentAnchor };

function slideCount(asset: Asset): number {
  return asset.renditions[0]?.slides.length ?? 1;
}

function unitWord(asset: Asset): string {
  return asset.kind === "video" ? "Scene" : asset.kind === "carousel" ? "Slide" : "Image";
}

/** The anchors a new comment can take on this post: the post, each caption, each slide of the selected visual. */
export function anchorOptions(post: PostDetail): AnchorOption[] {
  const options: AnchorOption[] = [{ value: "post", label: "The whole post", anchor: { kind: "post" } }];
  for (const channel of post.channels) {
    options.push({ value: `caption:${channel}`, label: `Caption: ${channelName(channel)}`, anchor: { kind: "caption", channel } });
  }
  const asset = post.assets.find((item) => item.selected) ?? post.assets[0];
  if (asset) {
    const count = slideCount(asset);
    for (let index = 0; index < count; index += 1) {
      const label = asset.kind === "image" ? (count === 1 ? "The image" : `Image ${index + 1}`) : `${unitWord(asset)} ${index + 1}`;
      options.push({ value: `slide:${asset.id}:${index}`, label, anchor: { kind: "slide", asset_id: asset.id, slide_index: index } });
    }
  }
  return options;
}

/** Words for where a stored comment points. */
export function anchorLabel(anchor: CommentAnchor, post: PostDetail): string {
  if (anchor.kind === "caption" && anchor.channel) return `Caption: ${channelName(anchor.channel)}`;
  if (anchor.kind === "slide") {
    const asset = post.assets.find((item) => item.id === anchor.asset_id);
    const index = (anchor.slide_index ?? 0) + 1;
    if (!asset) return `Slide ${index} of a visual no longer on the post`;
    const other = asset.selected ? "" : ` (option ${asset.option_index + 1}, not the selected one)`;
    if (asset.kind === "image") return `${slideCount(asset) === 1 ? "The image" : `Image ${index}`}${other}`;
    return `${unitWord(asset)} ${index}${other}`;
  }
  return "The whole post";
}

export function anchorKey(anchor: CommentAnchor): string {
  if (anchor.kind === "caption") return `caption:${anchor.channel ?? ""}`;
  if (anchor.kind === "slide") return `slide:${anchor.asset_id ?? ""}:${anchor.slide_index ?? 0}`;
  return "post";
}
