# AI-native design

## Capabilities
1. Campaign generation: brief → N on-brand posts across platforms.
2. Refine: rewrite one post by quick action or free-text instruction.
3. Ideas: proactive campaign briefs from the knowledge base, avoiding angles already used.

## Pattern composition (support/patterns/agentic-ai.md)
- **Retrieval (deterministic):** FTS5/BM25 over the brand's knowledge chunks for the brief (fallback: doc overviews),
  plus fetched source URLs, plus few-shot **approved posts** (learning from the team) and **recent hooks** (to avoid repeats).
- **Plan → execute:** a planner call fixes the key message, audience insight, assumptions, knowledge gaps and one distinct angle per slot.
  Drafting and review run in **batches of 3 posts** in parallel (max 3 concurrent): never one call per post, and never one reply so large it hits the output-token cap.
- **Critic / reflection:** an editor call scores each draft, lists claims not backed by [K#]/[S#], and rewrites weak or unsupported drafts.
  The first draft is kept as a version and the final score reflects the shipped text.
- **Deterministic guardrails:** platform validators (X 280 per tweet, thread structure, markdown leakage, max length) flag issues after generation and after every edit.
- **Grounding rule:** the system prompt forbids inventing numbers, customers, quotes, dates or features. Unsupported claims surface as flags.

## Graphics (Phase 3)
- **Designer step** (after save, optional per campaign): batched LLM calls (4 posts per call) pick a template per post
  and write short on-image text derived from the post. A stat card is used only with a real number, and no new facts may be added.
- Rendering is deterministic and local (Pillow): contrast-checked colors, auto-fitting text with an ellipsis fallback, logo and footer.
- Failures never fail the run. Posts without a graphic get an "Add graphic" button. Manual edits re-render with no LLM call.

## Observability
Each run stores its step timeline (status, detail, seconds), plan, knowledge used and token usage. The UI polls and renders this live.
A global token counter is shown in the header.

## Failure handling
- Malformed JSON gets one repair retry. A truncated reply (finish_reason=length) is not repaired: the batch is split into single posts and retried.
- Review failures never fail the run: the affected posts are kept, flagged as unreviewed.
- Raw failed replies are logged to `data/llm_failures.log`.
- Gateway 401, 429 and timeouts get human-readable messages.
- Server restarts mark orphaned runs as failed.
- Source fetch failures become warnings and are never fatal.

## Deferred
Embeddings retrieval, multi-round critique loops, image generation, direct publishing and scheduling.
