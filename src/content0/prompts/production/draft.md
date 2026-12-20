<step:draft>
Write the captions listed under CAPTIONS: the text that is published with each post on that channel.

{context}

PLATFORM RULES
{platform_rules}

CAPTIONS
{captions}

For every caption return:
- "id": the id of the caption, as given.
- "text": the complete caption exactly as it would be published on that channel. Follow the plan of its post:
  the key message, the angle and the creative direction. Open with a specific first line, not a greeting.
  Use only facts from GIVEN FACTS and FACTS, keep their figures exactly as written, and never print a fact id
  such as [K1] in the text. Stay inside the character limit of the channel with room to spare: count before
  you answer. Captions of the same post for different channels share the message but are written for each
  channel, not copied.
- "why": one sentence on why this works for the audience.

Return JSON:
{{"captions": [{{"id": "c1", "text": "...", "why": "..."}}]}}
