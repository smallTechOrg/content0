# AI-native design

## Capabilities
1. Campaign generation: brief → N on-brand posts across platforms.
2. Refine: rewrite one post by quick action or free-text instruction.
3. Ideas: proactive campaign briefs from the knowledge base, avoiding angles already used.

## Pattern composition (support/patterns/agentic-ai.md)
- **Retrieval (deterministic):** FTS5/BM25 over the brand's knowledge chunks for the brief (fallback: doc overviews),
  plus fetched source URLs, plus few-shot **approved posts** (learning from the team) and **recent hooks** (to avoid repeats).
- **Plan → execute:** a planner call fixes the key message, audience insight, assumptions, knowledge gaps and one distinct angle per slot.
  A writer call then drafts every post in **one batched call** (never one call per post).
- **Critic / reflection:** an editor call scores each draft, lists claims not backed by [K#]/[S#], and rewrites weak or unsupported drafts.
  The first draft is kept as a version and the final score reflects the shipped text.
- **Deterministic guardrails:** platform validators (X 280 per tweet, thread structure, markdown leakage, max length) flag issues after generation and after every edit.
- **Grounding rule:** the system prompt forbids inventing numbers, customers, quotes, dates or features. Unsupported claims surface as flags.

## Observability
Each run stores its step timeline (status, detail, seconds), plan, knowledge used and token usage. The UI polls and renders this live.
A global token counter is shown in the header.

## Failure handling
- Malformed JSON gets one repair retry; after that a clear error is shown on the run.
- Gateway 401, 429 and timeouts get human-readable messages.
- Server restarts mark orphaned runs as failed.
- Source fetch failures become warnings and are never fatal.

## Deferred
Embeddings retrieval, multi-round critique loops, image generation, direct publishing and scheduling.
