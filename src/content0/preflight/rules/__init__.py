"""One module per rule family: canvas, fonts, colours, copy, anatomy, data. (Slice P1-D.)"""

from __future__ import annotations

from collections.abc import Callable

from content0.preflight.common import Check, Outcome
from content0.preflight.rules import anatomy, canvas, colours, copy, data, fonts

Rule = Callable[[Check], Outcome]

# rule -> (label shown to people, the check)
RULES: dict[str, tuple[str, Rule]] = {
    "canvas_size": ("Canvas size", canvas.canvas_size),
    "safe_margin": ("Safe margin", canvas.safe_margin),
    "fonts": ("Fonts", fonts.fonts),
    "logo": ("Logo", anatomy.logo),
    "color_mode": ("Colour mode", colours.color_mode),
    "approved_colors": ("Approved colours", colours.approved_colors),
    "contrast": ("Contrast", colours.contrast),
    "numbers_match": ("Numbers match the copy", copy.numbers_match),
    "source_footer": ("Source footer", copy.source_footer),
    "question_marks": ("No question marks", copy.question_marks),
    "max_words": ("Word limit", copy.max_words),
    "anatomy": ("Anatomy", anatomy.anatomy),
    "headline": ("Headline", copy.headline),
    "text_fits": ("Text fits", fonts.text_fits),
    "mark_share": ("Data-mark colours", colours.mark_share),
    "effects": ("Effects", canvas.effects),
    "text_case": ("Text case", fonts.text_case),
    "label_not_tagline": ("Series label is not the tagline", copy.label_not_tagline),
    "visual_allowed": ("Allowed visual", data.visual_allowed),
    "render_clean": ("Clean render", canvas.render_clean),
    "motion": ("Motion", data.motion),
}

__all__ = ["RULES", "Rule"]
