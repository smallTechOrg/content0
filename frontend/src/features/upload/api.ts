// Upload a post made elsewhere (P4-U): POST /api/posts/upload and POST /api/posts/{id}/upload, both multipart.
import { api } from "../../api/client";
import type { Channel, PostDetail } from "../../api/types";

export const UPLOAD_ACCEPT = "image/png,image/jpeg,image/webp,application/pdf,video/mp4";
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];
const MB = 1024 * 1024;
const MAX_IMAGE = 20 * MB;
const MAX_PDF = 50 * MB;
const MAX_MP4 = 200 * MB;
const MAX_SLIDES = 10;

export type UploadFields = {
  brandId: string;
  files: File[];
  caption: string;
  channels?: Channel[];
  title?: string;
  /** ISO date-time with a zone. */
  publishAt?: string;
  slotId?: string;
};

function kindOf(file: File): "image" | "pdf" | "mp4" | "other" {
  const name = file.name.toLowerCase();
  if (IMAGE_TYPES.includes(file.type) || /\.(png|jpe?g|webp)$/.test(name)) return "image";
  if (file.type === "application/pdf" || name.endsWith(".pdf")) return "pdf";
  if (file.type === "video/mp4" || name.endsWith(".mp4")) return "mp4";
  return "other";
}

/** What the chosen files make, in plain words, or the problem with them. */
export function describeFiles(files: File[]): { label: string | null; problem: string | null } {
  if (files.length === 0) return { label: null, problem: null };
  const kinds = files.map(kindOf);
  if (kinds.includes("other")) return { label: null, problem: "Only PNG, JPEG or WebP images, one PDF or one MP4 video can be uploaded." };
  const big = files.find((file) => {
    const kind = kindOf(file);
    return file.size > (kind === "image" ? MAX_IMAGE : kind === "pdf" ? MAX_PDF : MAX_MP4);
  });
  if (big) return { label: null, problem: `${big.name} is too big. Images up to 20 MB, a PDF up to 50 MB, a video up to 200 MB.` };
  if (kinds.every((kind) => kind === "image")) {
    if (files.length > MAX_SLIDES) return { label: null, problem: `A carousel has at most ${MAX_SLIDES} slides. Remove ${files.length - MAX_SLIDES}.` };
    return { label: files.length === 1 ? "One image" : `Carousel of ${files.length} slides`, problem: null };
  }
  if (files.length > 1) return { label: null, problem: "Upload one PDF or one video on its own, or only images." };
  return { label: kinds[0] === "pdf" ? "PDF document" : "Video", problem: null };
}

export function uploadPost(fields: UploadFields): Promise<PostDetail> {
  const form = new FormData();
  form.append("brand_id", fields.brandId);
  form.append("caption", fields.caption);
  if (fields.channels && fields.channels.length > 0) form.append("channels", fields.channels.join(","));
  if (fields.title) form.append("title", fields.title);
  if (fields.publishAt) form.append("publish_at", fields.publishAt);
  if (fields.slotId) form.append("slot_id", fields.slotId);
  for (const file of fields.files) form.append("files", file, file.name);
  return api.upload<PostDetail>("/posts/upload", form);
}

export function attachFiles(postId: string, files: File[], replace: boolean): Promise<PostDetail> {
  const form = new FormData();
  form.append("replace", replace ? "true" : "false");
  for (const file of files) form.append("files", file, file.name);
  return api.upload<PostDetail>(`/posts/${encodeURIComponent(postId)}/upload`, form);
}
