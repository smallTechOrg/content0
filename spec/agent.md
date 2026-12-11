# AI-native design

## Capability
Generate on-brand social posts from brand voice + company facts + brief + optional web sources.

## Pattern composition (from support/patterns/agentic-ai.md)
1. **Retrieval / context assembly (deterministic)** — fetch source URLs, strip HTML, trim; assemble
   brand voice, company facts, brief, sources into a single grounded context.
2. **Single structured generation call** — one call returns JSON:
   `{posts:[{platform, text, hashtags, angle, why}], voice_check:{score 1-10, notes}, followups:[...]}`.
   One batched call per generation — never a call per post.
3. **Self-check in-band** — the model rates its own adherence to the brand voice and flags
   claims not supported by the company facts (`unsupported_claims`), surfaced in the UI.
4. **Proactive follow-ups** — 3 suggested next briefs.

## Guardrails
- Platform limits: X posts ≤ 280 chars (validated server-side; over-length flagged).
- Malformed JSON → one repair retry; then error surfaced to user.
- Source fetch failures listed as warnings, generation continues.

## Observability
Per-generation token usage + latency returned and shown; all generations stored in history.

## Deferred
Iterate-until-right loops, multi-agent critique, scheduled generation, blog/newsletter formats.
