"""Render gates: verify that a generated surface renders, not that it reads well.

L-047 is the reason this module exists. The agent console shipped with six
black rectangles on a dark ground, because every fill in its diagram was written
as `fill="var(--card)"`, an SVG presentation attribute, and the CSS custom
properties specification substitutes `var()` only inside CSS declarations. Four
gates passed that file. The writing scan reads prose. The accent check counts
occurrences. Neither one asks whether a colour arrives.

The generalisation is the point, and it is not about SVG:

    A gate that checks the text of an artifact is not checking the artifact.
    Verify the property you care about.

L-049 is the reason this module was rewritten. The first version of these gates
made the same mistake it was written to prevent, three times over. The offline
gate matched the string `href` and flagged every source citation on the method
page as an outbound request, which made the doctrine self-contradictory: cite
your sources, and never link to them. The doctrine gate refused any verdict
that was not PASS, so an advisory REVIEW blocked the build and printed an empty
list of blocking reasons. And the hot accent gate counted the characters
`var(--hot)` in the stylesheet rather than the elements that render hot, so it
reported three when the truth was seven. A counter reports the thing it is
named after (L-023), and these did not.

Every gate below is a predicate over a finished page, returns a list of concrete
offenders rather than a boolean, and blocks the write when that list is not
empty. A gate that warns and lets the build proceed is a gate that gets ignored
on the day it matters, so `run_gates` is written to be used as a precondition
and never as a report.

Import it. Do not copy it. A gate pasted into a second generator is a gate that
drifts, and the drift is invisible until the surface it guards is already wrong.
That is not hypothetical: `build_console.py` imported these gates and passed,
while `build_site.py` and `build_method_page.py` kept their own single prose
scan and shipped seven hot elements and a `file://` link to the author's home
directory onto a public page (L-048).

    from qesis_agents.render_gate import run_gates
    report = run_gates(page, tokens_css=TOKENS.read_text(), register="general")
    if not report["passed"]:
        print(report["summary"]); return 1

Registered as an asset. Extended only by adding a named gate to GATES, never by
loosening one, because a rule relaxed to make a build pass has stopped being a
rule. The three corrections above are not relaxations: each gate now refuses
strictly more of what it was named to refuse, and the citation case it used to
flag is covered by `external_links` instead of going unchecked.

Author:    R. Batista Silva
Custodian: ARCHITECT
Authority: D-047, D-048, D-049, L-047, L-048, L-049
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Any, Callable, Dict, List

try:  # The doctrine scanner is optional so this module stays importable alone.
    from . import style as _style
except Exception:  # pragma: no cover
    _style = None

EM_DASH = "\u2014"

# Properties that accept paint or typography and are commonly written as SVG
# presentation attributes. A token in any of them is discarded by the browser.
PAINT_ATTRS = (
    "fill", "stroke", "stop-color", "flood-color", "lighting-color", "color",
    "font-family", "font-size", "font-weight", "letter-spacing", "opacity",
    "fill-opacity", "stroke-opacity", "stroke-width",
)

# Attributes that make the browser fetch something, keyed by the element that
# carries them. `href` appears here only for elements that load a subresource.
# On `<a>` and `<area>` an href is navigation the reader chooses, not a request
# the page makes, which is the distinction the first version of this gate lost.
FETCHING: Dict[str, tuple] = {
    "link": ("href",),
    "script": ("src",),
    "img": ("src", "srcset"),
    "image": ("href", "xlink:href"),
    "use": ("href", "xlink:href"),
    "iframe": ("src",),
    "frame": ("src",),
    "embed": ("src",),
    "object": ("data",),
    "audio": ("src",),
    "video": ("src", "poster"),
    "source": ("src", "srcset"),
    "track": ("src",),
    "input": ("src", "formaction"),
    "button": ("formaction",),
    "form": ("action",),
    "feimage": ("href", "xlink:href"),
}

# Ways a script reaches the network. Present in a generated offline surface,
# every one of them is a dependency the page did not declare.
NETWORK_CALLS = (
    r"\bfetch\s*\(", r"\bXMLHttpRequest\b", r"\bnavigator\.sendBeacon\b",
    r"\bnew\s+WebSocket\b", r"\bnew\s+EventSource\b", r"\bimport\s*\(",
    r"\bnew\s+Image\s*\(", r"\bnavigator\.geolocation\b",
)

# An absolute path out of somebody's home directory is a dead link for every
# reader and a disclosure of the author's filesystem. Both are defects on a
# published artifact, and neither is caught by looking for `http`.
LOCAL_PATHS = (
    r"file:///?[A-Za-z]:[\\/][^\"'\s]*", r"file://[^\"'\s]*",
    r"[A-Za-z]:\\\\?Users\\\\?[^\"'\s<]+", r"/Users/[^\"'\s<]+",
    r"/home/[^\"'\s<]+",
)

_VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
})


# -- Reading the page -------------------------------------------------------
def _body(page: str) -> str:
    return page[page.index("<body>"):] if "<body>" in page else page


def _blocks(page: str, tag: str) -> List[str]:
    return re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}>", page, re.S | re.I)


def _prose(page: str) -> str:
    """The text a reader actually reads, with code removed and strings kept.

    A prose rule applied to code produces nonsense. The doctrine scanner read
    `z < -700 ? 0 : 1` as a rhetorical question and refused the method page for
    it. Stripping scripts wholesale would be the opposite error, because the
    method page builds visible sentences inside JavaScript template strings and
    those are prose by the time anyone reads them. So the script is reduced to
    its string literals: exactly the text that reaches the reader, and none of
    the operators that never do.
    """
    text = _body(page)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    for block in _blocks(text, "style"):
        text = text.replace(block, " ")
    for block in _blocks(text, "script"):
        literals = re.findall(r"'([^'\\\n]*(?:\\.[^'\\\n]*)*)'"
                              r'|"([^"\\\n]*(?:\\.[^"\\\n]*)*)"'
                              r"|`([^`\\]*(?:\\.[^`\\]*)*)`", block)
        text = text.replace(block, " " + " ".join(
            next((g for g in triple if g), "") for triple in literals) + " ")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"[ \t]+", " ", text)


class _Collector(HTMLParser):
    """A flat element list with ancestry, enough to answer 'does this selector
    match anything on the page'. Standard library only, because a render gate
    that needs a third-party parser is a gate that stops running."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: List[dict] = []
        self.nodes: List[dict] = []

    def _push(self, tag: str, attrs: list, closed: bool) -> None:
        d = {k.lower(): (v or "") for k, v in attrs}
        node = {
            "tag": tag.lower(),
            "id": d.get("id", ""),
            "classes": set(d.get("class", "").split()),
            "style": d.get("style", ""),
            "anc": list(self.stack),
        }
        self.nodes.append(node)
        if not closed and tag.lower() not in _VOID:
            self.stack.append(node)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self._push(tag, attrs, False)

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self._push(tag, attrs, True)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                return


def _dom(page: str) -> List[dict]:
    parser = _Collector()
    try:
        parser.feed(_body(page))
    except Exception:  # pragma: no cover - malformed input still gets a verdict
        pass
    return parser.nodes


def _compound_matches(node: dict, compound: str) -> bool:
    compound = re.sub(r"::?[\w-]+(\([^)]*\))?", "", compound).strip()
    if not compound or compound == "*":
        return True
    tag = re.match(r"^[\w-]+", compound)
    if tag and node["tag"] != tag.group(0).lower():
        return False
    # An id selector matched every element before this line existed, because
    # `#solution` carries no tag and no class and the class test on an empty set
    # is vacuously true. A gate whose matcher matches everything is worse than
    # no gate: it reports a number that cannot be wrong.
    if any(i != node["id"] for i in re.findall(r"#([\w-]+)", compound)):
        return False
    return set(re.findall(r"\.([\w-]+)", compound)) <= node["classes"]


def _selector_matches(node: dict, selector: str) -> bool:
    parts = [p for p in re.split(r"\s*[>\s]\s*", selector.strip()) if p]
    if not parts or not _compound_matches(node, parts[-1]):
        return False
    ancestors = list(node["anc"])
    for compound in reversed(parts[:-1]):
        while ancestors and not _compound_matches(ancestors[-1], compound):
            ancestors.pop()
        if not ancestors:
            return False
        ancestors.pop()
    return True


def _hot_selectors(css: str) -> List[str]:
    """Selectors whose declaration block paints with the hot accent.

    Comments come out first. A `/* ... */` above a rule is captured by the
    selector pattern, and any comma inside it splits into fragments that match
    nothing, so a documented rule became an invisible one. The gate found zero
    hot elements on a page that had exactly one, which is the failure direction
    that lets a real violation through.
    """
    css = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    out: List[str] = []
    for sel, block in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if "var(--hot)" in block:
            out.extend(s.strip() for s in sel.split(",") if s.strip())
    return out


# -- Individual gates -------------------------------------------------------
def gate_em_dash(page: str, **_: Any) -> List[str]:
    """L-015. The em dash is banned in prose, including on pages about the ban."""
    prose = _prose(page)
    if EM_DASH not in prose:
        return []
    idx = prose.index(EM_DASH)
    return [f"em dash in prose: {prose[max(0, idx - 40):idx + 40]!r}"]


def gate_presentation_attributes(page: str, **_: Any) -> List[str]:
    """L-047. A token in a presentation attribute is discarded and paints black.

    This is the defect that shipped. `var()` is substituted only inside CSS
    declarations, so `fill="var(--card)"` is dropped and `fill` falls back to
    its initial value, which is black. Paint SVG from the stylesheet by class.
    """
    pattern = re.compile(
        r"\s(" + "|".join(PAINT_ATTRS) + r')\s*=\s*"[^"]*var\(--[^"]*"'
    )
    return sorted({m.group(0).strip() for m in pattern.finditer(page)})


#: <link> rel values that declare rather than fetch. A canonical link is
#: metadata about the document, never a subresource request.
DECLARATIVE_LINK_RELS = frozenset({
    "canonical", "alternate", "author", "license", "prev", "next",
    "bookmark", "nofollow", "noopener", "noreferrer",
})


def gate_offline(page: str, **_: Any) -> List[str]:
    """The surface opens with no assistant, no plugin, no account and no vendor.

    An outbound request turns a local file into a dependency and a disclosure.
    Fonts, analytics and script CDNs are all the same failure wearing different
    names, so the check is on the request rather than on the intent.

    A request is something the page issues when it opens. A hyperlink is not:
    `<a href="https://www.wri.org/...">` is a citation, it fetches nothing, and
    a doctrine that requires sourced data cannot also forbid naming the source.
    Anchors are checked by `external_links` instead. What is checked here is
    every attribute that actually loads a subresource, every off-origin url()
    and @import in the stylesheet, and every way a script reaches the network.
    """
    out: List[str] = []
    for m in re.finditer(r"<\s*([a-zA-Z][\w:-]*)\b([^>]*)>", page, re.S):
        tag, attrs = m.group(1).lower(), m.group(2)
        # A <link> whose rel is declarative states a fact about the document and
        # loads nothing: canonical names the preferred address, alternate names a
        # sibling representation. Refusing them would make the doctrine forbid
        # the consolidation D-051 requires, which is the same false positive the
        # anchor exemption above was written for.
        if tag == "link":
            rels = " ".join(re.findall(r'\brel\s*=\s*"([^"]*)"', attrs, re.I)).lower()
            if rels and not (set(rels.split()) - DECLARATIVE_LINK_RELS):
                continue
        for attr in FETCHING.get(tag, ()):
            for val in re.findall(rf'\b{re.escape(attr)}\s*=\s*"([^"]*)"',
                                  attrs, re.I):
                if re.match(r"\s*(?:https?:)?//|\s*[a-zA-Z][\w+.-]*:", val) \
                        and not val.lstrip().lower().startswith(("data:", "#")):
                    out.append(f"<{tag} {attr}=\"{val[:80]}\">")
    for block in _blocks(page, "style"):
        for m in re.finditer(r"@import\s+[^;]+|url\(\s*['\"]?([^)'\"]+)", block):
            ref = m.group(1) or m.group(0)
            if re.search(r"(?:https?:)?//", ref):
                out.append(f"stylesheet fetches {ref[:80]}")
    for block in _blocks(page, "script"):
        for pattern in NETWORK_CALLS:
            for m in re.finditer(pattern, block):
                out.append(f"script reaches the network: {m.group(0)}")
    return sorted(set(out))


def gate_external_links(page: str, **_: Any) -> List[str]:
    """An external citation is welcome. An external citation that hands the
    reader's context to the destination is not.

    This gate exists because `offline` used to own anchors and refused them
    outright. Sources must be nameable, so the rule is not "no external links"
    but "an external link opens safely": a new tab gets `rel="noopener"`, or
    the destination can reach back through `window.opener`.
    """
    out: List[str] = []
    for m in re.finditer(r"<a\b([^>]*)>", page, re.I | re.S):
        attrs = m.group(1)
        href = re.search(r'\bhref\s*=\s*"([^"]*)"', attrs, re.I)
        if not href or not re.match(r"\s*(?:https?:)?//", href.group(1)):
            continue
        target = re.search(r'\btarget\s*=\s*"([^"]*)"', attrs, re.I)
        rel = re.search(r'\brel\s*=\s*"([^"]*)"', attrs, re.I)
        if target and target.group(1).lower() == "_blank":
            if not rel or "noopener" not in rel.group(1).lower():
                out.append(f'target="_blank" without rel="noopener": '
                           f"{href.group(1)[:70]}")
    return sorted(set(out))


def gate_no_local_paths(page: str, **_: Any) -> List[str]:
    """A published surface carries no path out of the author's home directory.

    `file:///C:/Users/<author>/.../<thesis folder>/...` shipped in
    the navigation bar of the public index. It is dead for every reader who is
    not the author, and it publishes the shape of his filesystem. The offline
    gate missed it because it looked for `//` after an optional `http:`, and
    `file:` is neither.
    """
    out: List[str] = []
    for pattern in LOCAL_PATHS:
        for m in re.finditer(pattern, page):
            out.append(f"local path published: {m.group(0)[:90]}")
    return sorted(set(out))


def gate_hot_accent(page: str, tokens_css: str = "", **_: Any) -> List[str]:
    """DESIGN_SYSTEM section 2. One hot accent per view, never decorative.

    "The hot accent is reserved for the single most important value on any
    screen. If two things on a screen are hot, neither is."

    So the number to check is how many elements render hot, which is not how
    many times the characters `var(--hot)` appear. A stylesheet that declares
    `.bar--hot{background:var(--hot)}` has spent nothing until an element
    carries the class, and one rule can paint forty rows. The old count said
    three for a page that renders seven.

    Resolved properly: collect the selectors whose declarations paint hot, from
    the page's own style blocks and from the token file, then count the elements
    that those selectors actually match, plus any element painting hot from its
    own style attribute. A script that injects the accent at runtime cannot be
    counted from the source and is reported rather than passed over, because an
    accent spent where the gate cannot see it is the L-047 shape again.
    """
    css = " ".join(_blocks(page, "style")) + " " + (tokens_css or "")
    selectors = _hot_selectors(css)
    nodes = _dom(page)

    hot: List[dict] = []
    for node in nodes:
        if "var(--hot)" in node["style"] or any(
                _selector_matches(node, sel) for sel in selectors):
            hot.append(node)

    out: List[str] = []
    for block in _blocks(page, "script"):
        if "var(--hot)" in block:
            out.append("hot accent painted from script, so it cannot be "
                       "counted statically; paint it from the stylesheet")
            break

    if len(hot) != 1:
        described = ", ".join(
            f"<{n['tag']}{'.' + '.'.join(sorted(n['classes'])) if n['classes'] else ''}>"
            for n in hot[:6]) or "none"
        out.append(f"{len(hot)} elements render hot, expected 1: {described}")
    return out


def gate_svg_wellformed(page: str, **_: Any) -> List[str]:
    """A diagram that does not parse does not render, and nothing else notices."""
    out: List[str] = []
    for i, block in enumerate(re.findall(r"<svg\b.*?</svg>", page, re.S)):
        try:
            ET.fromstring(block)
        except ET.ParseError as exc:
            out.append(f"svg {i} does not parse: {exc}")
    return out


def gate_sized_chart_wrappers(page: str, **_: Any) -> List[str]:
    """L-014. A canvas has no intrinsic size and overflows at some viewport.

    Every canvas sits inside an element carrying an explicit height. The check
    is structural rather than visual, because the overflow appears only at the
    widths nobody tested.
    """
    canvases = re.findall(r"<canvas\b[^>]*>", page)
    wrappers = len(re.findall(r'class="[^"]*chart__canvas', page))
    if len(canvases) > wrappers:
        return [f"{len(canvases)} canvas elements, {wrappers} sized wrappers"]
    return []


def gate_no_null_render(page: str, **_: Any) -> List[str]:
    """A missing value is labelled, never rendered as the word for missing.

    D-007 says a gap is a finding. `None`, `nan` and `undefined` leaking into a
    cell are the opposite: they read as data and carry no meaning at all.
    """
    body = _body(page)
    hits = re.findall(r">\s*(None|nan|NaN|undefined|null)\s*<", body)
    return sorted({f"literal {h} rendered into a cell" for h in hits})


def gate_stamped(page: str, **_: Any) -> List[str]:
    """A number without a reading time implies a freshness it cannot support."""
    if re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", page):
        return []
    return ["no UTC reading time anywhere on the page"]


def gate_doctrine(page: str, register: str = "general", **_: Any) -> List[str]:
    """The writing doctrine, run on the artifact rather than on its author.

    Only BLOCK blocks. `style.scan` reserves BLOCK for the hard rules and
    returns REVIEW when a human should look, and the previous version of this
    gate refused the build on REVIEW while printing `blocking`, which on a
    REVIEW is empty. A surface was therefore rejected with the reason
    `doctrine REVIEW: []`, which names no offender and cannot be fixed. A gate
    that fails with no reason is a gate somebody switches off. Advisory hits
    are carried out through `run_gates` under `advisories` instead of being
    escalated into a refusal or dropped on the floor.
    """
    if _style is None:
        return ["style module unavailable, doctrine scan did not run"]
    verdict = _style.scan(_prose(page), register=register)
    if verdict.get("verdict") != "BLOCK":
        return []
    return [f"{h.get('rule')}: {h.get('hit')!r} line {h.get('line')}"
            for h in verdict.get("blocking", [])] or ["doctrine BLOCK"]


def doctrine_advisories(page: str, register: str = "general") -> List[str]:
    """Advisory doctrine hits. Reported by `run_gates`, never blocking."""
    if _style is None:
        return []
    verdict = _style.scan(_prose(page), register=register)
    return [f"{h.get('rule')}: {h.get('hit')!r}"
            for h in verdict.get("advisory", [])]



JSON_LD_RE = re.compile(
    r"""<script[^>]+type=["']application/ld\+json["'][^>]*>(.*?)</script>""",
    re.IGNORECASE | re.DOTALL)

#: Types a public surface may declare. Anything else is either a mistake or an
#: attempt to claim a shape the page does not have.
JSON_LD_TYPES = {"Dataset", "ScholarlyArticle", "WebSite", "WebPage", "Organization"}


def gate_json_ld(page: str, vintage: str = "", **_: Any) -> List[str]:
    """D-051. A generated surface carries structured data, and it is honest.

    Three refusals. Absent, because a page that wants to be cited and says
    nothing machine-readable about itself has left the citation to chance.
    Malformed, because invalid JSON-LD is worse than none: it is silently
    discarded by every consumer while looking present to its author.
    Wrong vintage, because a block naming a version the page does not carry is
    a claim about data that is not there, and it is exactly the drift that
    hand-pasted markup produces.
    """
    blocks = JSON_LD_RE.findall(page)
    if not blocks:
        return ["no application/ld+json block: the page describes itself to no one"]

    offenders: List[str] = []
    seen_types: List[str] = []
    for i, raw in enumerate(blocks):
        text = raw.replace(r"<\/", "</").strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            offenders.append(
                f"block {i + 1} is malformed and will be discarded silently: {exc.msg}"
                f" at line {exc.lineno}")
            continue

        for node in (data if isinstance(data, list) else [data]):
            if not isinstance(node, dict):
                offenders.append(f"block {i + 1} is not an object")
                continue
            t = node.get("@type", "")
            seen_types.append(t)
            if t not in JSON_LD_TYPES:
                offenders.append(f"block {i + 1} declares unsupported @type {t!r}")
            if not node.get("@context"):
                offenders.append(f"block {i + 1} has no @context")
            if not node.get("url"):
                offenders.append(f"block {i + 1} has no url, so nothing resolves to it")

            declared = str(node.get("version") or "")
            if vintage and declared and declared != vintage:
                offenders.append(
                    f"block {i + 1} names vintage {declared!r} while the page is built "
                    f"from {vintage!r}")
            if vintage and not declared and t in ("Dataset", "ScholarlyArticle"):
                offenders.append(f"block {i + 1} declares no version")

            creator = node.get("creator") or node.get("author") or {}
            if t in ("Dataset", "ScholarlyArticle"):
                ident = creator.get("identifier", "") if isinstance(creator, dict) else ""
                if "orcid.org" not in str(ident):
                    offenders.append(
                        f"block {i + 1} names a creator without a resolving identifier")

    return offenders


GATES: Dict[str, Callable[..., List[str]]] = {
    "em_dash": gate_em_dash,
    "presentation_attributes": gate_presentation_attributes,
    "offline": gate_offline,
    "external_links": gate_external_links,
    "no_local_paths": gate_no_local_paths,
    "hot_accent": gate_hot_accent,
    "svg_wellformed": gate_svg_wellformed,
    "sized_chart_wrappers": gate_sized_chart_wrappers,
    "no_null_render": gate_no_null_render,
    "stamped": gate_stamped,
    "doctrine": gate_doctrine,
    "json_ld": gate_json_ld,
}

# The checklist any new generated surface answers before it is written. It is
# published here rather than in prose so the document and the code cannot drift.
SURFACE_CHECKLIST = [
    "Does every colour arrive, or is it written where var() cannot resolve?",
    "Does the page open offline, with no assistant, plugin, account or vendor?",
    "Does every external citation open without handing over the reader's context?",
    "Does the page publish any path out of the author's own filesystem?",
    "Is exactly one element hot, and is it the thing the page exists to show?",
    "Does every SVG parse?",
    "Does every canvas sit in a wrapper with an explicit height?",
    "Is every missing value labelled rather than rendered as None?",
    "Does every number carry the time it was read?",
    "Is every prose number computed from the rows the table beside it renders?",
    "Does the writing doctrine pass on the artifact, including artifacts about the doctrine?",
]


def run_gates(page: str, tokens_css: str = "", register: str = "general",
              skip: tuple = ()) -> Dict[str, Any]:
    """Run every gate. Returns a report; the caller blocks on `passed` being False.

    `skip` exists for surfaces that genuinely cannot satisfy a gate, and every
    skip is expected to be named in the calling code with a reason. Skipping
    silently is how a gate stops existing.
    """
    results: Dict[str, List[str]] = {}
    for name, fn in GATES.items():
        if name in skip:
            continue
        results[name] = fn(page, tokens_css=tokens_css, register=register)

    failed = {k: v for k, v in results.items() if v}
    lines = []
    for name, offenders in failed.items():
        lines.append(f"BLOCKED by {name}: " + "; ".join(offenders[:4]))
    return {
        "passed": not failed,
        "gates_run": sorted(results),
        "gates_skipped": sorted(skip),
        "failed": failed,
        "advisories": doctrine_advisories(page, register=register),
        "summary": "\n".join(lines) or "all gates passed",
    }
