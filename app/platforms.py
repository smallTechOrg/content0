"""Platform rules: used in prompts AND enforced deterministically after generation."""

PLATFORMS = {
    "linkedin": {
        "label": "LinkedIn",
        "max_chars": 3000,
        "rules": "LinkedIn post: 80-220 words. The first line is a scroll-stopping hook (it is all people see "
                 "before 'see more'). Short paragraphs of 1-2 sentences with blank lines between. End with a "
                 "question or clear call to action. 0-3 relevant hashtags on the final line. No markdown "
                 "formatting (no **bold**, no # headers).",
    },
    "x": {
        "label": "X post",
        "max_chars": 280,
        "rules": "Single X/Twitter post: HARD LIMIT 280 characters including spaces, hashtags and links. "
                 "Punchy, one idea. 0-2 hashtags. No markdown.",
    },
    "x_thread": {
        "label": "X thread",
        "max_chars": 280,  # per tweet
        "rules": "X/Twitter thread of 4-7 tweets. Separate tweets with a line containing only '---'. "
                 "Each tweet is at most 280 characters. Tweet 1 is the hook and must work on its own. "
                 "The last tweet has the call to action. Do not number tweets with '1/'. No markdown.",
    },
    "instagram": {
        "label": "Instagram caption",
        "max_chars": 2200,
        "rules": "Instagram caption: hook in the first 125 characters, 60-150 words, line breaks for "
                 "readability, 1-3 emojis max (unless the brand voice forbids them), then 5-10 hashtags on a "
                 "final line. Include a short [Visual idea: ...] line at the very end describing the image.",
    },
}


def split_thread(text: str) -> list[str]:
    parts = [p.strip() for p in text.replace("\r", "").split("\n---\n")]
    if len(parts) == 1:
        parts = [p.strip() for p in text.split("---")]
    return [p for p in parts if p]


def validate(platform: str, text: str) -> list[str]:
    """Deterministic checks. Returns human-readable flags."""
    flags = []
    spec = PLATFORMS.get(platform)
    if not spec:
        return flags
    if platform == "x_thread":
        tweets = split_thread(text)
        if len(tweets) < 2:
            flags.append("Thread has only one tweet — separate tweets with a line containing ---")
        for i, t in enumerate(tweets, 1):
            if len(t) > 280:
                flags.append(f"Tweet {i} is {len(t)} characters (X limit is 280)")
    elif len(text) > spec["max_chars"]:
        flags.append(f"{len(text)} characters — over the {spec['label']} limit of {spec['max_chars']}")
    if "**" in text or text.lstrip().startswith("#"):
        flags.append("Contains markdown formatting that won't render on social platforms")
    return flags
