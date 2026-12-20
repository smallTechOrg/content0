"""The content agent: gather context → plan angles → draft → editorial review → validate & save.

Every step is recorded on the run row so the UI can show live progress, and so a run can be
inspected afterwards (what context was used, what the plan was, token usage).
"""
import asyncio
import time

from app import db, graphics, llm, sources
from app.platforms import PLATFORMS, validate

_tasks: set[asyncio.Task] = set()

STEPS = [
    ("context", "Gathering context", "Knowledge base, sources, past approved posts"),
    ("plan", "Planning angles", "Key message, audience insight, one angle per post"),
    ("draft", "Drafting posts", "Writing every post in the brand voice"),
    ("review", "Editorial review", "Scoring voice fit, fact-checking, revising weak drafts"),
    ("save", "Final checks", "Platform limits and formatting, saving drafts"),
    ("graphics", "Designing graphics", "A branded image for each post"),
]


class RunTracker:
    def __init__(self, run_id: int):
        self.run_id = run_id
        self.steps = [{"key": k, "label": label, "hint": hint, "status": "pending", "detail": ""}
                      for k, label, hint in STEPS]
        self.usage = llm.Usage()
        self._t: dict[str, float] = {}
        self.flush()

    def flush(self, **extra):
        db.update_run(self.run_id, steps=self.steps, usage=self.usage.as_dict(), **extra)

    def _step(self, key):
        return next(s for s in self.steps if s["key"] == key)

    def start(self, key):
        s = self._step(key)
        s["status"] = "running"
        self._t[key] = time.monotonic()
        self.flush()

    def done(self, key, detail=""):
        s = self._step(key)
        s["status"], s["detail"] = "done", detail
        s["seconds"] = round(time.monotonic() - self._t.get(key, time.monotonic()), 1)
        self.flush()

    def skip(self, key, detail=""):
        s = self._step(key)
        s["status"], s["detail"] = "skipped", detail
        self.flush()

    def fail(self, message):
        for s in self.steps:
            if s["status"] == "running":
                s["status"], s["detail"] = "error", message
        self.flush(status="error", error=message)


# ---------------------------------------------------------------- prompt building
def brand_block(brand: dict) -> str:
    parts = [f"BRAND: {brand['name']}"]
    for key, label in (("voice", "VOICE & STYLE GUIDE"), ("audience", "TARGET AUDIENCE"),
                       ("dos", "ALWAYS DO"), ("donts", "NEVER DO"), ("examples", "EXAMPLE POSTS IN OUR VOICE")):
        if (brand.get(key) or "").strip():
            parts.append(f"{label}:\n{brand[key].strip()}")
    if len(parts) == 1:
        parts.append("VOICE & STYLE GUIDE: (none provided — use a clear, warm, professional voice)")
    return "\n\n".join(parts)


def facts_block(ctx: dict) -> str:
    out = []
    for i, k in enumerate(ctx["knowledge"], 1):
        out.append(f"[K{i}] (from \"{k['title']}\")\n{k['text']}")
    for i, s in enumerate(ctx["sources"], 1):
        out.append(f"[S{i}] {s['title']} — {s['url']}\n{s['text']}")
    return "\n\n".join(out) if out else "(no knowledge base entries or sources — do not state specific facts, numbers, customers or features)"


def examples_block(ctx: dict) -> str:
    lines = []
    if ctx["examples"]:
        lines.append("POSTS OUR TEAM APPROVED BEFORE (match this taste and quality, do not copy):")
        for e in ctx["examples"]:
            lines.append(f"--- ({PLATFORMS.get(e['platform'], {}).get('label', e['platform'])})\n{e['text']}")
    if ctx["recent_hooks"]:
        lines.append("HOOKS WE ALREADY USED (do not repeat these openings or angles):\n" +
                     "\n".join(f"- {h}" for h in ctx["recent_hooks"]))
    return "\n\n".join(lines)


def campaign_block(c: dict) -> str:
    parts = [f"BRIEF:\n{c['brief']}"]
    if c.get("goal"):
        parts.append(f"GOAL: {c['goal']}")
    if c.get("audience"):
        parts.append(f"AUDIENCE FOR THIS CAMPAIGN: {c['audience']}")
    return "\n\n".join(parts)


SYSTEM = ("You are a senior social media strategist and copywriter working in-house for the brand described below. "
          "You write like the brand, not like an AI: no clichés such as 'In today's fast-paced world', "
          "'game-changer', 'unlock', 'elevate', 'delve', no em-dash overuse, no generic filler. "
          "You only state facts that appear in the provided knowledge [K#] or sources [S#]; you never invent "
          "numbers, customers, quotes, dates or features. You always reply with valid JSON only.")


def system_msg(brand: dict) -> dict:
    return {"role": "system", "content": SYSTEM + "\n\n" + brand_block(brand)}


def slots_for(campaign: dict) -> list[str]:
    return [p for p in campaign["platforms"] for _ in range(int(campaign.get("variants") or 1))]


# ---------------------------------------------------------------- steps
async def gather_context(brand: dict, campaign: dict) -> tuple[dict, str]:
    query = " ".join([campaign["brief"], campaign.get("goal", ""), campaign.get("audience", "")])
    knowledge = db.search_chunks(brand["id"], query, k=6)
    fallback = False
    if not knowledge:
        knowledge = db.brand_kb_overview(brand["id"])
        fallback = bool(knowledge)
    srcs, warnings = await sources.fetch_sources(campaign.get("urls") or [])
    ctx = {
        "knowledge": knowledge,
        "sources": srcs,
        "source_warnings": warnings,
        "examples": db.style_examples(brand["id"]),
        "recent_hooks": db.recent_hooks(brand["id"]),
    }
    docs = len({k["doc_id"] for k in knowledge})
    bits = [f"{len(knowledge)} knowledge snippet{'s' * (len(knowledge) != 1)} from {docs} doc{'s' * (docs != 1)}"
            + (" (no direct match — using doc overviews)" if fallback else "")]
    if campaign.get("urls"):
        bits.append(f"{len(srcs)}/{len(campaign['urls'])} source URLs read")
    bits.append(f"{len(ctx['examples'])} approved example{'s' * (len(ctx['examples']) != 1)}")
    return ctx, " · ".join(bits)


async def plan(brand, campaign, ctx, usage) -> dict:
    slots = slots_for(campaign)
    slot_lines = "\n".join(f"{i}. {PLATFORMS[p]['label']}" for i, p in enumerate(slots))
    user = f"""{campaign_block(campaign)}

KNOWLEDGE & SOURCES:
{facts_block(ctx)}

{examples_block(ctx)}

Plan a set of {len(slots)} social posts, one per slot:
{slot_lines}

Each slot needs a DIFFERENT angle (e.g. customer pain, behind-the-scenes story, contrarian take, proof/result,
how-to tip, question to the audience, announcement). Pick angles that fit the platform and the goal.

Return JSON:
{{"key_message": "the single idea every post reinforces",
  "audience_insight": "what this audience cares about, in one sentence",
  "assumptions": ["things you had to assume because the brief didn't say"],
  "gaps": ["facts that would make these posts stronger but are missing from the knowledge base"],
  "slots": [{{"slot": 0, "angle": "short label", "hook_idea": "the opening idea", "proof": "which [K#]/[S#] facts to use, or 'none'"}}]}}"""
    result = await llm.chat_json([system_msg(brand), {"role": "user", "content": user}], usage, 0.7)
    if not isinstance(result, dict) or not isinstance(result.get("slots"), list):
        raise llm.LLMError("The planner returned an unexpected structure")
    by_slot = {int(s.get("slot", i)): s for i, s in enumerate(result["slots"]) if isinstance(s, dict)}
    result["slots"] = [{**by_slot.get(i, {"angle": "general", "hook_idea": "", "proof": "none"}),
                        "slot": i, "platform": p} for i, p in enumerate(slots)]
    return result


# Small batches keep every reply far below the model's output limit; they run in parallel (bounded).
DRAFT_BATCH = 3
REVIEW_BATCH = 3
PARALLEL = 3


def _batches(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]


async def _gather_limited(coros):
    sem = asyncio.Semaphore(PARALLEL)

    async def run(c):
        async with sem:
            return await c
    return await asyncio.gather(*(run(c) for c in coros), return_exceptions=True)


async def _with_split_retry(fn, items, label):
    """Run fn on a batch; if it fails, retry each item on its own. Returns (results, failed_items)."""
    try:
        return await fn(items), []
    except llm.LLMError:
        if len(items) == 1:
            return [], items
    results, failed = [], []
    outs = await _gather_limited([fn([it]) for it in items])
    for it, out in zip(items, outs):
        if isinstance(out, Exception):
            if not isinstance(out, llm.LLMError):
                raise out
            failed.append(it)
        else:
            results.extend(out)
    return results, failed


async def _draft_batch(brand, campaign, ctx, the_plan, slots, usage) -> list[dict]:
    used = sorted({s["platform"] for s in slots})
    rules = "\n".join(f"- {PLATFORMS[p]['label']}: {PLATFORMS[p]['rules']}" for p in used)
    plan_lines = "\n".join(
        f"{s['slot']}. [{PLATFORMS[s['platform']]['label']}] angle: {s.get('angle')} | hook: {s.get('hook_idea')} | proof: {s.get('proof')}"
        for s in slots)
    user = f"""{campaign_block(campaign)}

KEY MESSAGE: {the_plan.get('key_message', '')}
AUDIENCE INSIGHT: {the_plan.get('audience_insight', '')}

KNOWLEDGE & SOURCES:
{facts_block(ctx)}

{examples_block(ctx)}

PLATFORM RULES:
{rules}

Write the final post for every slot in this plan:
{plan_lines}

Write in the brand voice. Use only facts from [K#]/[S#]. Do not include the [K#] markers in the post text.
Return JSON: {{"posts": [{{"slot": {slots[0]['slot']}, "text": "the complete post exactly as it should be published", "why": "one sentence: why this works for the audience"}}]}}"""
    result = await llm.chat_json([system_msg(brand), {"role": "user", "content": user}], usage, 0.85,
                                 label=f"drafting post(s) {', '.join(str(s['slot'] + 1) for s in slots)}")
    posts = result.get("posts") if isinstance(result, dict) else result
    if not isinstance(posts, list):
        raise llm.LLMError("The writer returned an unexpected structure")
    out = []
    for i, s in enumerate(slots):
        match = next((p for p in posts if isinstance(p, dict) and str(p.get("slot")) == str(s["slot"])), None)
        if match is None and i < len(posts) and isinstance(posts[i], dict):
            match = posts[i]
        if match and isinstance(match.get("text"), str) and match["text"].strip():
            out.append({"slot": s["slot"], "platform": s["platform"], "angle": s.get("angle", ""),
                        "text": match["text"].strip(), "why": match.get("why", "")})
    if len(out) < len(slots):
        raise llm.LLMError("The writer skipped some posts")
    return out


async def draft(brand, campaign, ctx, the_plan, usage) -> tuple[list[dict], int]:
    """Returns (drafts, number of slots that could not be written)."""
    async def one(batch):
        return await _with_split_retry(lambda items: _draft_batch(brand, campaign, ctx, the_plan, items, usage),
                                       batch, "draft")
    outs = await _gather_limited([one(b) for b in _batches(the_plan["slots"], DRAFT_BATCH)])
    drafts, missing = [], 0
    for out in outs:
        if isinstance(out, Exception):
            raise out
        drafts.extend(out[0])
        missing += len(out[1])
    if not drafts:
        raise llm.LLMError("The writer couldn't produce any posts — try again, or ask for fewer posts at once")
    return sorted(drafts, key=lambda d: d["slot"]), missing


def _score(v):
    try:
        return max(1, min(10, int(v)))
    except (TypeError, ValueError):
        return None


async def _review_batch(brand, campaign, ctx, drafts, usage) -> list[dict]:
    listing = "\n\n".join(
        f"### Post {d['slot']} ({PLATFORMS[d['platform']]['label']}, {len(d['text'])} chars)\n{d['text']}"
        for d in drafts)
    rules = "\n".join(f"- {PLATFORMS[p]['label']}: {PLATFORMS[p]['rules']}"
                      for p in sorted({d['platform'] for d in drafts}))
    user = f"""You are now the brand's demanding editor. Review these drafts.

{campaign_block(campaign)}

KNOWLEDGE & SOURCES (the ONLY allowed facts):
{facts_block(ctx)}

PLATFORM RULES:
{rules}

DRAFTS:
{listing}

For each post:
1. draft_score 1-10 for brand-voice fit and quality of the draft (10 = we'd publish as-is).
2. list any claim (number, customer, feature, date, quote) NOT supported by the knowledge/sources.
3. If draft_score < 8, or any unsupported claim, or a platform rule is broken: write an improved version that
   fixes it (remove or soften unsupported claims, respect character limits). Otherwise revised is null.
4. final_score 1-10 for the version that will ship (your revision if you wrote one, else the draft).
5. If you revised it, list claims still unsupported IN YOUR REVISION (should be none) in final_unsupported_claims.

Return JSON: {{"reviews": [{{"slot": {drafts[0]['slot']}, "draft_score": 6, "final_score": 8,
  "notes": "one or two sentences: what was wrong and what you changed (or why it's ready)",
  "unsupported_claims": [], "revised": null, "final_unsupported_claims": []}}]}}"""
    result = await llm.chat_json([system_msg(brand), {"role": "user", "content": user}], usage, 0.3,
                                 label=f"reviewing post(s) {', '.join(str(d['slot'] + 1) for d in drafts)}")
    reviews = result.get("reviews") if isinstance(result, dict) else result
    if not isinstance(reviews, list):
        raise llm.LLMError("The editor returned an unexpected structure")
    by_slot = {str(r.get("slot")): r for r in reviews if isinstance(r, dict)}
    final = []
    for d in drafts:
        r = by_slot.get(str(d["slot"]))
        if r is None:
            raise llm.LLMError("The editor skipped some posts")
        post = dict(d)
        post["versions"] = []
        revised = r.get("revised").strip() if isinstance(r.get("revised"), str) else ""
        if revised and revised != d["text"]:
            post["versions"] = [{"text": d["text"], "note": "first draft (before editor review)"}]
            post["text"] = revised
        post["score"] = _score(r.get("final_score", r.get("score")))
        post["draft_score"] = _score(r.get("draft_score"))
        post["review"] = r.get("notes", "")
        key = "final_unsupported_claims" if revised else "unsupported_claims"
        claims = [c for c in (r.get(key) or []) if isinstance(c, str) and c.strip()]
        post["flags"] = [f"Unverified claim: {c}" for c in claims]
        post["revised_by_editor"] = bool(revised)
        final.append(post)
    return final


def _unreviewed(d: dict) -> dict:
    return {**d, "versions": [], "score": None, "draft_score": None, "revised_by_editor": False,
            "review": "", "flags": ["The editor review didn't complete for this post — read it carefully before approving"]}


async def review(brand, campaign, ctx, drafts, usage) -> list[dict]:
    """Never fails the run: posts whose review can't complete are kept as unreviewed drafts with a flag."""
    async def one(batch):
        return await _with_split_retry(lambda items: _review_batch(brand, campaign, ctx, items, usage),
                                       batch, "review")
    outs = await _gather_limited([one(b) for b in _batches(drafts, REVIEW_BATCH)])
    final = []
    for out in outs:
        if isinstance(out, Exception):
            raise out
        reviewed, failed = out
        final.extend(reviewed)
        final.extend(_unreviewed(d) for d in failed)
    return sorted(final, key=lambda p: p["slot"])


# ---------------------------------------------------------------- graphics
GRAPHIC_BATCH = 4


def _template_spec() -> str:
    lines = []
    for key, t in graphics.TEMPLATES.items():
        fields = ", ".join(f"{f} (≤{n} chars{', list of 2-4' if f == 'points' else ''})" for f, n in t["fields"].items())
        lines.append(f"- {key}: {t['guide']} Fields: {fields}")
    return "\n".join(lines)


def _graphic_prompt(campaign, posts, ctx, forced_template=None) -> str:
    listing = "\n\n".join(f"### Post {p['slot']} ({PLATFORMS[p['platform']]['label']})\n{p['text']}" for p in posts)
    choose = (f"Use the '{forced_template}' template for every post." if forced_template else
              "Pick the template that best fits each post. Across a campaign, vary templates when it makes sense.")
    return f"""Design the social graphic for each post below: a branded image with a few words of on-image text.

{campaign_block(campaign) if campaign else ''}

FACTS (the only allowed facts):
{facts_block(ctx)}

TEMPLATES:
{_template_spec()}

POSTS:
{listing}

{choose}
On-image text must be SHORT, punchy and readable at a glance. Derive it from the post; never add facts that aren't in
the post or the facts above. Use the stat template only when there is a real number. Use the brand voice, no hashtags,
no emojis, no quotation marks around quotes.

Return JSON: {{"graphics": [{{"slot": {posts[0]['slot']}, "template": "announcement", "fields": {{"eyebrow": "...", "headline": "..."}}}}]}}"""


def identity_of(brand: dict) -> dict:
    return {k: brand.get(k) for k in db.VISUAL_FIELDS}


def render_graphic(brand: dict, post: dict, template: str, fields: dict, size: str | None = None,
                   style: str | None = None) -> dict:
    template = template if template in graphics.TEMPLATES else "announcement"
    fields = graphics.clean_fields(template, fields)
    size = size if size in graphics.SIZES else graphics.DEFAULT_SIZE.get(post["platform"], "square")
    style = style if style in graphics.STYLES else (brand.get("graphic_style") or "bold")
    png = graphics.render(template, fields, size, style, identity_of(brand), brand["name"],
                          brand.get("logo_path") or None, brand.get("font_path") or None)
    return db.save_graphic(post["id"], brand["id"], template, size, style, fields, png)


async def _graphic_copy_batch(brand, campaign, ctx, posts, usage, forced_template=None) -> list[dict]:
    result = await llm.chat_json([system_msg(brand), {"role": "user", "content": _graphic_prompt(campaign, posts, ctx, forced_template)}],
                                 usage, 0.7, label=f"designing graphic(s) for post(s) {', '.join(str(p['slot'] + 1) for p in posts)}")
    items = result.get("graphics") if isinstance(result, dict) else result
    if not isinstance(items, list):
        raise llm.LLMError("The designer returned an unexpected structure")
    by_slot = {str(i.get("slot")): i for i in items if isinstance(i, dict)}
    out = []
    for p in posts:
        g = by_slot.get(str(p["slot"]))
        if not g or not isinstance(g.get("fields"), dict):
            raise llm.LLMError("The designer skipped some posts")
        template = forced_template or (g.get("template") if g.get("template") in graphics.TEMPLATES else "announcement")
        fields = graphics.clean_fields(template, g["fields"])
        if not any(fields.values()):
            raise llm.LLMError("The designer returned empty graphic text")
        out.append({**p, "template": template, "fields": fields})
    return out


async def design_graphics(brand, campaign, ctx, saved_posts, usage) -> tuple[int, int]:
    """Writes on-image copy (batched LLM) and renders locally. Returns (made, failed); never raises LLM errors."""
    async def one(batch):
        return await _with_split_retry(lambda items: _graphic_copy_batch(brand, campaign, ctx, items, usage), batch, "graphics")
    outs = await _gather_limited([one(b) for b in _batches(saved_posts, GRAPHIC_BATCH)])
    made = failed = 0
    for out in outs:
        if isinstance(out, Exception):
            raise out
        designed, bad = out
        failed += len(bad)
        for d in designed:
            try:
                render_graphic(brand, d, d["template"], d["fields"])
                made += 1
            except Exception:  # noqa: BLE001 — a render problem must not lose the posts
                failed += 1
    return made, failed


async def suggest_graphic(post: dict, template: str | None = None, size: str | None = None, style: str | None = None):
    """New on-image copy for one post (LLM), then render."""
    brand = db.get_brand(post["brand_id"])
    campaign = db.get_campaign(post["campaign_id"]) if post.get("campaign_id") else None
    ctx = {"knowledge": db.search_chunks(brand["id"], post["text"], k=4), "sources": [], "examples": [], "recent_hooks": []}
    usage = llm.Usage()
    item = {**post, "slot": 0}
    forced = template if template in graphics.TEMPLATES else None
    designed = (await _graphic_copy_batch(brand, campaign, ctx, [item], usage, forced))[0]
    g = render_graphic(brand, post, designed["template"], designed["fields"], size, style)
    return g, usage.as_dict()


async def run_campaign(run_id: int, campaign_id: int):
    tracker = RunTracker(run_id)
    try:
        campaign = db.get_campaign(campaign_id)
        brand = db.get_brand(campaign["brand_id"])

        tracker.start("context")
        ctx, detail = await gather_context(brand, campaign)
        tracker.done("context", detail)

        tracker.start("plan")
        the_plan = await plan(brand, campaign, ctx, tracker.usage)
        the_plan["source_warnings"] = ctx["source_warnings"]
        the_plan["knowledge_used"] = [{"title": k["title"], "doc_id": k["doc_id"], "text": k["text"][:400]} for k in ctx["knowledge"]]
        the_plan["sources_used"] = [{"url": s["url"], "title": s["title"]} for s in ctx["sources"]]
        tracker.done("plan", f"{len(the_plan['slots'])} angles · key message: {the_plan.get('key_message', '')[:120]}")
        tracker.flush(plan=the_plan)

        tracker.start("draft")
        drafts, missing = await draft(brand, campaign, ctx, the_plan, tracker.usage)
        tracker.done("draft", f"{len(drafts)} posts written" + (f" · {missing} couldn't be written — use Generate more" if missing else ""))

        tracker.start("review")
        reviewed = await review(brand, campaign, ctx, drafts, tracker.usage)
        n_rev = sum(p["revised_by_editor"] for p in reviewed)
        n_skipped = sum(1 for p in reviewed if p["score"] is None and not p["review"])
        before = [p.get("draft_score") for p in reviewed if p.get("draft_score")]
        after = [p.get("score") for p in reviewed if p.get("score")]
        avg = ""
        if after:
            avg = f" · avg score {sum(after) / len(after):.1f}/10"
            if before and n_rev:
                avg += f" (drafts were {sum(before) / len(before):.1f})"
        tracker.done("review", f"{n_rev} of {len(reviewed)} revised by the editor{avg}"
                     + (f" · {n_skipped} couldn't be reviewed (flagged)" if n_skipped else ""))

        tracker.start("save")
        n_flags = 0
        saved = []
        for p in reviewed:
            flags = p["flags"] + validate(p["platform"], p["text"])
            n_flags += len(flags)
            row = db.add_post({**p, "flags": flags, "campaign_id": campaign_id, "run_id": run_id, "brand_id": brand["id"]})
            saved.append({**row, "slot": p["slot"]})
        tracker.done("save", f"{len(reviewed)} drafts saved" + (f" · {n_flags} flag{'s' * (n_flags != 1)} to check" if n_flags else " · no issues found"))

        if campaign.get("with_graphics", 1):
            tracker.start("graphics")
            made, failed = await design_graphics(brand, campaign, ctx, saved, tracker.usage)
            tracker.done("graphics", f"{made} graphic{'s' * (made != 1)} created"
                         + (f" · {failed} couldn't be made — use “Add graphic” on those posts" if failed else ""))
        else:
            tracker.skip("graphics", "Turned off for this campaign")
        tracker.flush(status="done")
    except llm.LLMError as e:
        tracker.fail(str(e))
    except Exception as e:  # noqa: BLE001 — surface anything unexpected to the user instead of hanging
        tracker.fail(f"Unexpected error: {type(e).__name__}: {e}")


def start_run(campaign_id: int) -> int:
    run_id = db.create_run(campaign_id)
    task = asyncio.create_task(run_campaign(run_id, campaign_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return run_id


# ---------------------------------------------------------------- refine one post
QUICK_INSTRUCTIONS = {
    "shorter": "Make it noticeably shorter and tighter without losing the core message.",
    "punchier": "Make it punchier: stronger hook, more energy, cut weak words.",
    "proof": "Add concrete proof (a number, result, or customer example) — ONLY from the knowledge/sources; if none exist, make the claim more specific without inventing facts.",
    "cta": "Add or strengthen a clear call to action at the end.",
    "less_salesy": "Make it less salesy and more helpful/human; lead with value, not the product.",
    "story": "Rewrite it as a short, concrete story with a beginning, tension and payoff.",
}


async def refine_post(post: dict, instruction: str) -> tuple[dict, dict]:
    brand = db.get_brand(post["brand_id"])
    campaign = db.get_campaign(post["campaign_id"]) if post.get("campaign_id") else None
    instruction = QUICK_INSTRUCTIONS.get(instruction, instruction)
    ctx = {"knowledge": db.search_chunks(brand["id"], post["text"] + " " + instruction, k=5), "sources": [],
           "examples": db.style_examples(brand["id"], post["platform"], 3), "recent_hooks": []}
    spec = PLATFORMS[post["platform"]]
    usage = llm.Usage()
    user = f"""{campaign_block(campaign) if campaign else ''}

KNOWLEDGE (the ONLY allowed facts):
{facts_block(ctx)}

{examples_block(ctx)}

PLATFORM RULES — {spec['label']}: {spec['rules']}

CURRENT POST:
{post['text']}

REQUESTED CHANGE: {instruction}

Rewrite the post applying the requested change, keeping the brand voice and platform rules. Return JSON:
{{"text": "the full revised post", "change_note": "what you changed in under 12 words", "score": 1-10}}"""
    result = await llm.chat_json([system_msg(brand), {"role": "user", "content": user}], usage, 0.7)
    if not isinstance(result, dict) or not (result.get("text") or "").strip():
        raise llm.LLMError("The model returned no revised text")
    text = result["text"].strip()
    note = (result.get("change_note") or instruction)[:120]
    score = _score(result.get("score"))
    updated = db.update_post(post["id"], text=text, note=f"before: {note}", score=score,
                             flags=validate(post["platform"], text), review=f"Revised: {note}")
    return updated, usage.as_dict()


async def suggest_briefs(brand: dict) -> tuple[list[dict], dict]:
    """Proactive ideas based on the knowledge base and what we've already posted."""
    ctx = {"knowledge": db.brand_kb_overview(brand["id"], 5), "sources": [], "examples": [],
           "recent_hooks": db.recent_hooks(brand["id"], 20)}
    usage = llm.Usage()
    user = f"""KNOWLEDGE:
{facts_block(ctx)}

{examples_block(ctx)}

Suggest 5 specific, timely social media campaign briefs for this brand that use the knowledge above and
avoid angles we already used. Return JSON: {{"ideas": [{{"name": "short campaign name", "brief": "2-3 sentence brief",
"goal": "one of: Awareness, Engagement, Lead generation, Product launch, Thought leadership, Hiring", "why": "why now / why it will work"}}]}}"""
    result = await llm.chat_json([system_msg(brand), {"role": "user", "content": user}], usage, 0.9)
    ideas = result.get("ideas") if isinstance(result, dict) else result
    return [i for i in (ideas or []) if isinstance(i, dict) and i.get("brief")][:5], usage.as_dict()
