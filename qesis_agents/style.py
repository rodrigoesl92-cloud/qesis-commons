"""The writing doctrine, made executable.

`ops/WRITING_STYLE.md` binds HERALD, ARCHITECT, COUNSEL and the orchestrator,
and SENTINEL blocks publication on violations. A doctrine that only exists as
prose gets violated the day after it is written, which is exactly what
happened on 2026-07-28 when dashboard v3 shipped full of em dashes one day
after the em dash was banned (L-015). So the doctrine runs as code now.
"""
from __future__ import annotations

import re
import statistics
from typing import Any, Dict, List

# Single words. Matched on word boundaries, case-insensitive.
# Established terms of art that happen to contain a banned word. Each entry is
# a citable name for a thing, not a stylistic choice, and rewriting one would
# change a claim rather than tidy a sentence. Additions belong here only with a
# source; the list is short on purpose.
TECHNICAL_TERMS = [
    "robust-yet-fragile",      # Haldane 2009, after Carlson and Doyle 2002
    "robust control",
    "robust standard errors",
    # Oana and Schneider (2021), "A Robustness Test Protocol for Applied QCA",
    # Sociological Methods and Research; SetMethods rob.cases and rob.corefit
    # case types and set names, cited by name in D-133. Renaming a case type
    # would misquote the protocol.
    "robust typical",
    "robust deviant",
    "robust core",
    "robust rank",
    "robust.rank",
    "robust.intersections",
]

BANNED_WORDS = [
    "delve", "unlock", "robust", "seamless", "game-changer", "game changer",
    "tapestry", "crucial", "foster", "empower", "elevate",
]
# Words banned only in a specific sense. Flagged as REVIEW, not BLOCK, because
# "the energy landscape of Iberia" is metaphorical filler while "landscape
# ecology" is a real term, and a scanner cannot always tell.
CONTEXTUAL_WORDS = {
    "leverage": "banned as a verb; as a noun in a finance sense it is fine",
    "landscape": "banned as metaphor; a literal landscape is fine",
    "navigate": "banned as metaphor; navigating a strait is fine",
}

BANNED_PHRASES = [
    r"it'?s important to note",
    r"in today'?s fast[- ]paced world",
    r"in the ever[- ]evolving",
    r"it is worth noting that",
    r"when it comes to",
    r"at the end of the day",
    r"the world of",
]

# "not just X, but Y" and its family.
NOT_JUST_BUT = re.compile(
    r"\bnot (just|only|merely|simply)\b[^.?!]{1,80}?\bbut\b", re.IGNORECASE
)

DISCOURSE_OPENERS = ("moreover", "furthermore", "additionally", "consequently", "notably")

# The em dash, the en dash used as prose punctuation, and the double hyphen.
# A numeric range (150-300 words, 3-5 workers) is typography rather than prose
# punctuation, so an en dash between digits is not a violation.
EM_DASH = re.compile(r"(?<![0-9])[\u2014\u2013](?![0-9])|(?<=\w)\s--\s(?=\w)")

# The same character with its surrounding whitespace, so a replacement can
# supply its own spacing instead of leaving a double space behind.
SPACED_DASH = re.compile(r"[ \t]*(?:(?<![0-9])[\u2014\u2013](?![0-9])|(?<=\w)\s--\s(?=\w))[ \t]*")

#: A line that names the character as the subject of a rule keeps it, or the
#: doctrine deletes its own definition on the first repair pass.
NAMES_THE_RULE = re.compile(r"em[\s-]?dash|banned as prose|U\+2014", re.IGNORECASE)

# Rule of three: "adjective, adjective, and adjective".
RULE_OF_THREE = re.compile(
    r"\b(\w+ly|\w+ive|\w+ent|\w+ing|\w+ble|\w+ous)\s*,\s*(\w+)\s*,\s*and\s+(\w+)\b",
    re.IGNORECASE,
)


def _sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p]


def _strip_code_and_tables(text: str) -> str:
    """Data tables may hold a bare dash as a null placeholder. Code is exempt."""
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    text = re.sub(r"`[^`]*`", "", text)
    text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("|"))
    return text


#: A dated, append-only record is never rewritten. Correcting history is the
#: tampering the governance doctrine exists to prevent.
PROTECTED_RECORDS = ("LESSONS_LEDGER.md", "DECISION_LOG.md", "AGENTIC_ECOSYSTEM_REPORT")


def repair_em_dashes(text: str) -> Dict[str, Any]:
    """Replace prose em dashes with permitted punctuation, exemptions honoured.

    Two exemptions, both learned the hard way. A bare dash inside a data table
    is a null-value placeholder and must survive; the first pass at this
    converted one into a stray comma and produced a malformed table row. And a
    line that names the character as the subject of a rule keeps it, or the
    doctrine deletes its own definition.
    """
    out_lines: List[str] = []
    replaced = 0
    for line in (text or "").splitlines():
        is_table = line.lstrip().startswith("|")
        if is_table or NAMES_THE_RULE.search(line) or not EM_DASH.search(line):
            out_lines.append(line)
            continue

        def _sub(m: "re.Match") -> str:
            left = line[: m.start()].rstrip()
            # A short capitalised fragment on the left reads as a label and
            # takes a colon. Anything longer is a parenthetical and takes a
            # comma. The surrounding whitespace is consumed by the pattern, so
            # the replacement carries its own single trailing space.
            if len(left) <= 44 and left[:1].isupper() and "," not in left:
                return ": "
            return ", "

        replaced += len(SPACED_DASH.findall(line))
        new = SPACED_DASH.sub(_sub, line)
        out_lines.append(new)

    result = "\n".join(out_lines)
    if text.endswith("\n"):
        result += "\n"
    return {"text": result, "replaced": replaced}


def scan(text: str, register: str = "general", min_words_for_headers: int = 600) -> Dict[str, Any]:
    """Return PASS / REVIEW / BLOCK with every hit located.

    BLOCK is reserved for the hard rules: banned words, em dashes, the
    "not just X, but Y" construction, and the canned phrases. Everything
    softer comes back as REVIEW so a human decides.
    """
    prose = _strip_code_and_tables(text or "")
    words = re.findall(r"\b[\w'-]+\b", prose)
    word_count = len(words)
    sentences = _sentences(prose)

    blocking: List[Dict[str, Any]] = []
    advisory: List[Dict[str, Any]] = []

    def locate(match_text: str) -> int:
        idx = prose.lower().find(match_text.lower())
        return prose[:idx].count("\n") + 1 if idx >= 0 else 0

    def is_quoted(text: str, start: int, end: int) -> bool:
        """A banned term named inside quotation marks is being cited, not used.

        Without this the doctrine file trips on its own banned list and the
        acceptance battery trips on the failure conditions it describes, which
        turns the gate into noise and then into something switched off.
        """
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        line_end = len(text) if line_end == -1 else line_end
        before = text[line_start:start]
        after = text[end:line_end]
        for opener, closer in (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’")):
            if before.count(opener) % 2 == 1 and closer in after:
                return True
        return False

    def in_technical_term(text: str, start: int, end: int) -> bool:
        """True when the hit sits inside an established term of art.

        `robust` is banned because it is filler. `robust-yet-fragile` is
        Haldane's name for a topology, and the ban firing inside it asked a
        dated audit to misquote its own ruling to satisfy a substring match.
        A gate that refuses something the doctrine elsewhere requires is
        measuring the wrong property (L-051), so the term is matched as a term
        rather than the word being matched as a string.
        """
        for term in TECHNICAL_TERMS:
            for t in re.finditer(re.escape(term), text, re.IGNORECASE):
                if t.start() <= start and end <= t.end():
                    return True
        return False

    for word in BANNED_WORDS:
        for m in re.finditer(rf"\b{re.escape(word)}\b", prose, re.IGNORECASE):
            if is_quoted(prose, m.start(), m.end()):
                continue
            if in_technical_term(prose, m.start(), m.end()):
                continue
            blocking.append(
                {"rule": "banned_word", "hit": m.group(0), "line": locate(m.group(0))}
            )

    for word, note in CONTEXTUAL_WORDS.items():
        for m in re.finditer(rf"\b{re.escape(word)}\w*\b", prose, re.IGNORECASE):
            advisory.append(
                {"rule": "contextual_word", "hit": m.group(0), "note": note, "line": locate(m.group(0))}
            )

    for pattern in BANNED_PHRASES:
        for m in re.finditer(pattern, prose, re.IGNORECASE):
            if is_quoted(prose, m.start(), m.end()):
                continue
            blocking.append({"rule": "banned_phrase", "hit": m.group(0), "line": locate(m.group(0))})

    for m in NOT_JUST_BUT.finditer(prose):
        if is_quoted(prose, m.start(), m.end()):
            continue
        blocking.append(
            {"rule": "not_just_but", "hit": m.group(0)[:60], "line": locate(m.group(0)[:20])}
        )

    for line_no, line in enumerate(prose.splitlines(), 1):
        if NAMES_THE_RULE.search(line):
            continue
        for m in EM_DASH.finditer(line):
            blocking.append({"rule": "em_dash", "hit": m.group(0), "line": line_no})

    for m in RULE_OF_THREE.finditer(prose):
        advisory.append({"rule": "rule_of_three", "hit": m.group(0)[:60]})

    for para in prose.split("\n\n"):
        first = para.strip().split(" ", 1)[0].strip(",.:;").lower()
        if first in DISCOURSE_OPENERS:
            advisory.append({"rule": "discourse_opener", "hit": first})

    for s in sentences:
        if s.strip().endswith("?") and len(s.split()) < 12:
            advisory.append({"rule": "rhetorical_question", "hit": s.strip()[:60]})

    if word_count < min_words_for_headers and re.search(r"^#{1,6}\s", prose, re.MULTILINE):
        advisory.append(
            {"rule": "headers_in_short_text", "hit": f"{word_count} words carry headers"}
        )

    bold = len(re.findall(r"\*\*[^*]+\*\*", prose))
    if word_count and bold > word_count / 60:
        advisory.append({"rule": "over_bolding", "hit": f"{bold} bold spans in {word_count} words"})

    # Rhythm: the doctrine asks for a long sentence that builds and a short one
    # that lands. Uniform lengths are the tell.
    lengths = [len(s.split()) for s in sentences]
    if len(lengths) >= 5:
        spread = statistics.pstdev(lengths)
        if spread < 4.0:
            advisory.append(
                {"rule": "flat_rhythm", "hit": f"sentence-length stdev {spread:.1f}, target above 4"}
            )

    if register == "linkedin" and not (150 <= word_count <= 300):
        advisory.append(
            {"rule": "register_length", "hit": f"{word_count} words, LinkedIn register wants 150 to 300"}
        )
    if register == "social" and len(sentences) > 1:
        advisory.append({"rule": "register_length", "hit": f"{len(sentences)} sentences, social wants one"})

    verdict = "BLOCK" if blocking else ("REVIEW" if advisory else "PASS")
    return {
        "verdict": verdict,
        "word_count": word_count,
        "sentence_count": len(sentences),
        "blocking": blocking,
        "advisory": advisory,
        "doctrine": "ops/WRITING_STYLE.md v1.0, enforced by SENTINEL",
    }
