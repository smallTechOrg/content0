// Query keys of the review screens (queue, comments, notifications). Kept inside the review features so the
// shared `app/query.ts` stays untouched; the post page's review panel and the review page share them.

export const reviewKeys = {
  queueAll: ["review", "queue"] as const,
  queue: (filters: Record<string, unknown>) => ["review", "queue", filters] as const,
  comments: (postId: string) => ["review", "comments", postId] as const,
  notificationsAll: ["notifications"] as const,
  notifications: (unreadOnly: boolean) => ["notifications", "list", unreadOnly] as const,
  unreadCount: ["notifications", "unread-count"] as const,
};

/** Bounds of the review API (spec/api.md › Review). */
export const COMMENT_MAX = 2000;
export const REQUEST_CHANGES_MIN = 3;
