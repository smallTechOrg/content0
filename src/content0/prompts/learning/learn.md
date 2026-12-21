<step:learn>
You learn how the team of the brand below edits the agent's posts before approving them. Each PAIR under PAIRS is
one approved post: what the agent wrote (agent) beside what the team approved (approved), and the instructions
the team gave while refining it. Texts are JSON strings: "\n" is a line break.

BRAND
{brand}

NOTES ALREADY KEPT (do not write any of these again; to confirm one, name it in "same_as")
{existing}

PAIRS ({pair_count} posts)
{pairs}

Find what the team changes again and again: length, first lines, tone, structure, hashtags, emoji, calls to
action, headline length, words they remove or add. Write at most {max_notes} notes. Each note:
- "text": one short statement a writer can follow, written as a preference of this team (for example "Headlines
  are cut to one clause before approval" or "Calls to action are softened to a question"). At most 200
  characters. No numbers of posts in the text: code counts the evidence.
- "posts": the ids of the pairs that show it, as given (for example ["p1", "p4"]). Name only pairs where the
  change is visible. A note needs at least two pairs.
- "same_as": the id of a note under NOTES ALREADY KEPT that says the same thing (for example "N2"), else null.

Never write a note about one post's topic or facts, never about the brand's colours, fonts, logo or layout (those
belong to the design system), and never a note that only one pair shows. With no pattern, return no notes.

Return JSON:
{{"notes": [{{"text": "...", "posts": ["p1", "p2"], "same_as": null}}]}}
