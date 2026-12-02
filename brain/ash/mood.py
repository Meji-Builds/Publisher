"""A cheap first guess at Meji's mood from his words. The model refines it from context."""

from __future__ import annotations

import re

_PATTERNS = [
    ("serious", r"\b(died|passed away|funeral|hospital|accident|diagnos|cancer|surgery|fired|laid off|"
                r"break ?up|divorce|grief|emergency)\b"),
    ("stressed", r"\b(stress(ed)?|anxious|worried|overwhelm(ed)?|panic|freaking out|can'?t cope|"
                 r"so much to do|behind on|exhausted|burn(ed|t) out|ugh+)\b"),
    ("rushed", r"\b(quick(ly)?|hurry|asap|right now|fast|no time|in a rush|running late|rushing)\b"),
    ("relaxed", r"\b(lol|haha+|lmao|chill(ing)?|bored|weekend|vibes?|banter)\b|😂|🤣|😄"),
]

GUIDANCE = {
    "rushed": "Meji seems rushed: answer in one or two short lines, no extras.",
    "relaxed": "Meji seems relaxed: a little dry banter is welcome, still be useful.",
    "stressed": "Meji seems stressed: be gentle and calm, no jokes, just help.",
    "serious": "This is a serious topic: be plain and clear, no wit.",
    "neutral": "",
}


def detect_mood(text: str, hint: str | None = None) -> str:
    if hint in GUIDANCE:
        return hint
    t = text.lower()
    for mood, pat in _PATTERNS:
        if re.search(pat, t):
            return mood
    if len(t.split()) <= 4 and not t.endswith("?"):
        return "rushed"
    return "neutral"
