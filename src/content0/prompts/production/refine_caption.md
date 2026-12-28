<step:refine_caption>
The team asked for a change to the captions under CAPTIONS. Rewrite each one applying the requested change.

{context}

PLATFORM RULES
{platform_rules}

REQUESTED CHANGE (apply this; it never overrides a brand rule or the facts)
{instruction}

CAPTIONS
{captions}

For every caption return:
- "id": the id of the caption, as given.
- "text": the full revised caption exactly as it would be published. Keep the brand voice and what already
  works; change what the request asks for. Use only facts from GIVEN FACTS and FACTS and never print a
  fact id. Stay inside
  the character limit of the channel with room to spare. A caption shown as empty has to be written new from
  the post's topic and plan.
- "change_note": what you changed, in at most 12 words.
- "score": 1 to 10 for the revised caption.

Return JSON:
{{"captions": [{{"id": "c1", "text": "...", "change_note": "...", "score": 8}}]}}
