"""Retrieval for the QESIS+ ecosystem.

Hybrid by construction: a BM25 lexical index that always works on this
machine, plus dense vectors from a local Ollama embedding model when one is
reachable, fused with reciprocal rank fusion. Neither half is decorative.
Lexical retrieval carries the exact-token queries this corpus is full of
(ISO3 codes, asset ids like QES-A0042, decision ids like D-017, axis codes),
which is precisely where pure embedding search degrades. Dense retrieval
carries the paraphrase cases where the operator asks for "which countries
depend on foreign clouds" and the corpus says "Foreign Platform Exposure".

Three properties the acceptance battery demanded:

1. **Provenance travels with the chunk.** Every hit carries asset id, origin,
   licence, hash and retrieval date. A hit that cannot say where it came from
   is returned with `license: UNRECORDED` rather than silently cleaned up,
   because the missing licence is itself a finding (T-SEN-01).
2. **Retrieval is auditable.** `explain=True` returns the matched terms and
   both component ranks, so a claim can be traced back to why it surfaced.
3. **Degradation is announced, never hidden.** If Ollama is down the result
   says `mode: lexical` instead of pretending to be hybrid.
"""
from __future__ import annotations

import json
import math
import re
import uuid
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import config
from .corpus import Document, collect
from .store import QesisStore, utcnow

TOKEN = re.compile(r"[a-z0-9][a-z0-9\-_.]*", re.IGNORECASE)
STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "is", "are", "was", "were",
    "for", "on", "with", "as", "by", "at", "from", "that", "this", "it", "be",
    "has", "have", "had", "not", "but", "its", "their", "which", "we", "you",
}
K1, B = 1.5, 0.75
RRF_K = 60

# ── Domain ontology ────────────────────────────────────────────────────────
# The strategy document asked for RAG grounded in an OWL/RDF ontology so that
# agents retrieve on relationships rather than on surface text. With Ollama
# down there are no vectors to lean on, and the first probe run showed the
# cost precisely: "how do we decide a country cannot be ranked" returned the
# AI policy and the monetization playbook, missing the BIG coverage gate that
# answers it. The sovereign, zero-dependency form of semantic grounding is a
# declared concept map: the operator's words are expanded into the corpus's
# own vocabulary before the query is scored. It is a hand-built ontology
# rather than a learned one, which makes it auditable and wrong in ways you
# can see.
ONTOLOGY: Dict[str, List[str]] = {
    # axes and their everyday phrasings
    "cloud": ["fpe", "odi", "crd", "hyperscaler", "hyperscale", "foreign", "platform", "provider"],
    "foreign": ["fpe", "sovereignty", "dependency", "exposure"],
    "provider": ["odi", "operator", "hyperscaler", "concentration"],
    "water": ["wse", "aqueduct", "stress", "scarcity"],
    "cable": ["cse", "submarine", "landing", "emodnet", "telegeography", "corridor"],
    "electricity": ["ese", "grid", "carbon", "saidi", "ember", "entsoe", "energy"],
    "power": ["ese", "grid", "electricity", "energy"],
    "earths": ["ree", "rare", "mineral", "supply"],
    "mineral": ["ree", "rare", "earths"],
    # governance concepts
    "rank": ["big", "coverage", "gate", "0.75", "dorm", "epis", "impute"],
    "ranked": ["big", "coverage", "gate", "epis", "impute"],
    "caveat": ["uncertainty", "coverage", "gap", "vintage", "single-sourced"],
    "uncertainty": ["coverage", "gap", "confidence", "n"],
    "gap": ["epis", "big", "coverage", "opacity", "missing"],
    "licence": ["license", "cc-by-nc", "institutional", "commercial", "republish"],
    "license": ["licence", "cc-by-nc", "institutional", "commercial", "republish"],
    "provenance": ["lineage", "sha256", "asset", "register", "origin", "hash"],
    "audit": ["compliance", "log", "chain", "art", "traceability", "42001"],
    "approve": ["hitl", "oversight", "art", "human"],
    "oversight": ["hitl", "art", "human", "approval"],
    "publish": ["herald", "gate", "sentinel", "sanitized", "changelog"],
    "style": ["writing", "doctrine", "banned", "register", "voice"],
    "token": ["entsoe", "api", "credential", "d-006", "registration"],
    "stale": ["refresh", "cadence", "schedule", "due", "staleness"],
    "risk": ["register", "r-0", "severity", "mitigation"],
    "decision": ["d-0", "decision_log", "append-only"],
    "lesson": ["l-0", "ledger", "rule"],
    "agent": ["scout", "sentinel", "analyst", "architect", "herald", "counsel"],
    # Generated surfaces and the controls over them. Added 2026-07-30 after a
    # probe showed the cost of their absence: "why did a passing gate still let a
    # broken page ship" returned the data resilience runbook first and the render
    # contract fourth, so an agent reasoning from the top hit would have answered
    # from the wrong document. The corpus calls these things surfaces, gates and
    # accents; an operator asks about pages, checks and colours (L-049).
    "render": ["gate", "surface", "generated", "contract", "l-047", "l-049"],
    "surface": ["render", "generated", "site", "console", "method", "gate", "page"],
    "page": ["surface", "render", "generated", "site", "html"],
    "colour": ["token", "tokens.css", "hot", "accent", "var", "design", "palette"],
    "color": ["token", "tokens.css", "hot", "accent", "var", "design", "palette"],
    "accent": ["hot", "design", "token", "colour", "one", "decorative"],
    "css": ["token", "stylesheet", "var", "declaration", "presentation", "attribute"],
    "svg": ["diagram", "presentation", "attribute", "fill", "stroke", "parse"],
    "offline": ["outbound", "request", "vendor", "cdn", "subresource", "sovereign"],
    "check": ["gate", "verify", "assert", "control", "refuse"],
    "gate": ["render", "verify", "refuse", "offender", "precondition", "control"],
    "test": ["fixture", "acceptance", "coverage", "assert", "gate"],
    "fixture": ["test", "gate", "coverage", "known-bad", "regression"],
    "drift": ["hash", "register", "mismatch", "rehash", "integrity", "sha256"],
    "broken": ["defect", "refuse", "violation", "offender", "gate"],
}


def expand_query(tokens: List[str]) -> Tuple[List[str], Dict[str, List[str]]]:
    """Ground the query in the corpus vocabulary. Returns tokens plus the trace."""
    expanded = list(tokens)
    trace: Dict[str, List[str]] = {}
    for t in tokens:
        extra = ONTOLOGY.get(t)
        if extra:
            trace[t] = extra
            expanded.extend(extra)
    return expanded, trace


def tokenize(text: str) -> List[str]:
    out = []
    for m in TOKEN.finditer(text or ""):
        t = m.group(0).lower().strip("._-")
        if len(t) > 1 and t not in STOP:
            out.append(t)
    return out


# ── Chunking ───────────────────────────────────────────────────────────────

# ── LIC-1 ────────────────────────────────────────────────────────────────
# 273 of 719 chunks carried no licence, and every one of them was source_kind
# 'table'. Every other ingestion path set the field; this one never did,
# because Document.license is None for a CSV export and build() wrote it
# through unexamined.
#
# The licence is not guessed here. It is resolved from
# ops/LICENCE_CLASSIFICATION.json, which scripts/classify_licences.py has
# maintained since 2026-07-29 by recorded lineage, and a doc_id absent from
# that register is REFUSED rather than defaulted. Guessing open is a licence
# violation; guessing closed is a delay. The register already covers all 44
# doc_ids behind the 273 chunks, so nothing legitimate is blocked.
#
# This is the writer fix. Backfilling the rows without fixing the writer would
# have left the next `rag build --rebuild` to recreate the whole debt. (L-096.)
_LICENCE_REGISTER: Dict[str, str] | None = None


def licence_for(doc_id: str) -> str | None:
    """The licence recorded for a doc_id, or None if it was never classified."""
    global _LICENCE_REGISTER
    if _LICENCE_REGISTER is None:
        p = config.OPS / "LICENCE_CLASSIFICATION.json"
        reg: Dict[str, str] = {}
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            for rows in (data.get("tiers") or {}).values():
                for r in rows:
                    if r.get("doc_id") and r.get("licence"):
                        reg[r["doc_id"]] = r["licence"]
        _LICENCE_REGISTER = reg
    return _LICENCE_REGISTER.get(doc_id)


def chunk_document(doc: Document, target: int = 1100, overlap: int = 150) -> List[Dict[str, Any]]:
    """Heading-aware for prose, one chunk per table profile."""
    if doc.source_kind in {"table", "dataset", "register"}:
        chunks = [{"ordinal": 0, "heading": doc.title, "text": doc.text}]
        for i, group in enumerate(doc.meta.get("row_groups") or []):
            chunks.append(
                {
                    "ordinal": i + 1,
                    "heading": f"{doc.title} rows {i * 12 + 1}-{i * 12 + group.count(chr(10)) + 1}",
                    "text": group,
                }
            )
        return chunks

    lines = doc.text.splitlines()
    sections: List[Tuple[str, List[str]]] = []
    heading = doc.title
    buf: List[str] = []
    for line in lines:
        if re.match(r"^#{1,6}\s+\S", line):
            if buf:
                sections.append((heading, buf))
                buf = []
            heading = line.lstrip("# ").strip()
        else:
            buf.append(line)
    if buf:
        sections.append((heading, buf))

    chunks: List[Dict[str, Any]] = []
    ordinal = 0
    for head, body in sections:
        text = "\n".join(body).strip()
        if not text:
            continue
        if len(text) <= target:
            chunks.append({"ordinal": ordinal, "heading": head, "text": text})
            ordinal += 1
            continue
        start = 0
        while start < len(text):
            end = min(start + target, len(text))
            if end < len(text):
                cut = text.rfind("\n", start + target // 2, end)
                if cut == -1:
                    cut = text.rfind(". ", start + target // 2, end)
                if cut > start:
                    end = cut + 1
            chunks.append({"ordinal": ordinal, "heading": head, "text": text[start:end].strip()})
            ordinal += 1
            start = max(end - overlap, end) if end >= len(text) else end - overlap
    return [c for c in chunks if c["text"]]


# ── Dense embeddings (optional) ────────────────────────────────────────────
class Embedder:
    """Local embeddings via Ollama. Absent Ollama, this reports itself down."""

    def __init__(self, url: Optional[str] = None, model: Optional[str] = None):
        self.url = (url or config.OLLAMA_URL).rstrip("/")
        self.model = model or config.EMBED_MODEL
        self._available: Optional[bool] = None

    def available(self) -> bool:
        if self._available is not None:
            return self._available
        try:
            import requests

            r = requests.get(f"{self.url}/api/tags", timeout=2)
            tags = r.json().get("models", []) if r.ok else []
            names = {t.get("name", "").split(":")[0] for t in tags}
            self._available = r.ok and self.model.split(":")[0] in names
        except Exception:
            self._available = False
        return self._available

    def embed(self, text: str) -> Optional[List[float]]:
        if not self.available():
            return None
        try:
            import requests

            r = requests.post(
                f"{self.url}/api/embeddings",
                json={"model": self.model, "prompt": text[:8000]},
                timeout=30,
            )
            if not r.ok:
                return None
            vec = r.json().get("embedding")
            return vec if isinstance(vec, list) and vec else None
        except Exception:
            return None


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    num = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return num / (na * nb) if na > 0 and nb > 0 else 0.0


# ── Retriever ──────────────────────────────────────────────────────────────
class Retriever:
    def __init__(self, store: QesisStore, embedder: Optional[Embedder] = None):
        self.store = store
        self.embedder = embedder or Embedder()
        self._loaded = False
        self._chunks: List[Dict[str, Any]] = []
        self._tokens: List[List[str]] = []
        self._df: Counter = Counter()
        self._avg_len = 1.0

    # -- index ---------------------------------------------------------
    def build(self, embed: bool = True, rebuild: bool = True) -> Dict[str, Any]:
        docs = collect()
        table = self.store.table("rag_chunks")
        if rebuild:
            self.store.execute(f"DELETE FROM {table}")

        rows = 0
        embedded = 0
        refused: List[str] = []
        use_dense = embed and self.embedder.available()
        for doc in docs:
            # Resolve the licence before writing a single chunk of this document.
            # A document with no recorded licence does not enter the index at
            # all, rather than entering it with a null nobody notices. (LIC-1.)
            lic = doc.license or licence_for(doc.doc_id)
            if not (lic or "").strip():
                refused.append(doc.doc_id)
                continue
            for c in chunk_document(doc):
                vec = self.embedder.embed(c["text"]) if use_dense else None
                if vec:
                    embedded += 1
                self.store.insert(
                    "rag_chunks",
                    {
                        "chunk_id": str(uuid.uuid4()),
                        "doc_id": doc.doc_id,
                        "source_path": doc.source_path,
                        "source_kind": doc.source_kind,
                        "asset_id": doc.asset_id,
                        "license": lic,
                        "sha256": doc.sha256,
                        "retrieved_at": doc.retrieved_at,
                        "ordinal": c["ordinal"],
                        "heading": c["heading"],
                        "text": c["text"],
                        "token_count": len(tokenize(c["text"])),
                        "embedding": json.dumps(vec) if vec else None,
                        "embed_model": self.embedder.model if vec else None,
                        "indexed_at": utcnow(),
                    },
                )
                rows += 1
        self._loaded = False
        if refused:
            print(f"LIC-1: refused {len(refused)} unlicensed document(s), not indexed: "
                  f"{', '.join(sorted(refused)[:8])}")
            print("       classify them with scripts/classify_licences.py --apply, "
                  "or they stay out of retrieval.")
        return {
            "refused_unlicensed": sorted(refused),
            "documents": len(docs),
            "chunks": rows,
            "embedded_chunks": embedded,
            "mode": "hybrid" if embedded else "lexical",
            "embed_model": self.embedder.model if embedded else None,
            "embedder_available": self.embedder.available(),
            "note": (
                "Dense vectors present; BM25 and cosine fused with RRF."
                if embedded
                else "Ollama unreachable, so retrieval is BM25 only. Ranking still works; "
                "paraphrase recall is weaker. Bring Docker up to enable the dense half."
            ),
        }

    def _load(self) -> None:
        if self._loaded:
            return
        table = self.store.table("rag_chunks")
        self._chunks = self.store.query_all(f"SELECT * FROM {table} ORDER BY doc_id, ordinal")
        self._tokens = [tokenize(f"{c['heading']} {c['text']}") for c in self._chunks]
        self._heading_tokens = [set(tokenize(c["heading"] or "")) for c in self._chunks]
        self._df = Counter()
        for toks in self._tokens:
            self._df.update(set(toks))
        self._avg_len = (sum(len(t) for t in self._tokens) / len(self._tokens)) if self._tokens else 1.0
        self._loaded = True

    # -- search --------------------------------------------------------
    #: Weight on an ontology-expanded term relative to a term the operator typed.
    EXPANSION_WEIGHT = 0.45
    #: Chunks whose heading matches carry the answer more often than chunks
    #: that merely mention the term in passing.
    HEADING_BOOST = 1.35
    #: Doctrine and governance answer "how do we" questions; tables answer
    #: "what is the value of" questions. Neither should drown the other out.
    KIND_WEIGHT = {"doctrine": 1.25, "governance": 1.2, "register": 1.1,
                   "dataset": 1.0, "table": 0.9}

    def _bm25(
        self,
        q_tokens: List[str],
        candidates: List[int],
        weights: Optional[Dict[str, float]] = None,
    ) -> Dict[int, float]:
        n = len(self._chunks)
        weights = weights or {}
        scores: Dict[int, float] = defaultdict(float)
        for term in set(q_tokens):
            df = self._df.get(term, 0)
            if df == 0:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            w = weights.get(term, 1.0)
            for i in candidates:
                toks = self._tokens[i]
                tf = toks.count(term)
                if not tf:
                    continue
                dl = len(toks) or 1
                contrib = idf * (tf * (K1 + 1)) / (tf + K1 * (1 - B + B * dl / self._avg_len))
                if term in self._heading_tokens[i]:
                    contrib *= self.HEADING_BOOST
                scores[i] += contrib * w
        for i in list(scores):
            scores[i] *= self.KIND_WEIGHT.get(self._chunks[i]["source_kind"], 1.0)
        return scores

    def search(
        self,
        query: str,
        k: int = 8,
        kinds: Optional[Iterable[str]] = None,
        explain: bool = False,
    ) -> Dict[str, Any]:
        self._load()
        if not self._chunks:
            return {
                "query": query,
                "mode": "empty",
                "hits": [],
                "warning": "The index is empty. Run the indexer before querying.",
            }

        kinds = set(kinds) if kinds else None
        candidates = [
            i for i, c in enumerate(self._chunks) if not kinds or c["source_kind"] in kinds
        ]
        typed = tokenize(query)
        q_tokens, expansion = expand_query(typed)
        weights = {t: 1.0 for t in typed}
        for extras in expansion.values():
            for e in extras:
                weights.setdefault(e, self.EXPANSION_WEIGHT)

        lexical = self._bm25(q_tokens, candidates, weights)
        lex_ranked = sorted(lexical.items(), key=lambda kv: kv[1], reverse=True)
        best_lex = lex_ranked[0][1] if lex_ranked else 0.0

        dense_ranked: List[Tuple[int, float]] = []
        q_vec = self.embedder.embed(query) if self.embedder.available() else None
        if q_vec:
            sims = []
            for i in candidates:
                raw = self._chunks[i].get("embedding")
                if not raw:
                    continue
                try:
                    vec = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    continue
                sims.append((i, cosine(q_vec, vec)))
            dense_ranked = sorted(sims, key=lambda kv: kv[1], reverse=True)

        # Fusion. RRF is the right tool for combining two rankings whose scores
        # are not comparable, and the wrong tool for one ranking: applied to a
        # single list it discards the score entirely and returns 1/(60+rank),
        # which is why the first probe run produced 0.0164, 0.0161 and 0.0159
        # for every query it was given. So RRF runs only when both halves
        # exist; otherwise the normalised BM25 score carries through, and a
        # weak best match stays visibly weak.
        fused: Dict[int, float] = defaultdict(float)
        if dense_ranked:
            for rank, (i, _) in enumerate(lex_ranked[: k * 5]):
                fused[i] += 1.0 / (RRF_K + rank + 1)
            for rank, (i, _) in enumerate(dense_ranked[: k * 5]):
                fused[i] += 1.0 / (RRF_K + rank + 1)
        else:
            for i, s in lex_ranked[: k * 5]:
                fused[i] = s / best_lex if best_lex > 0 else 0.0

        lex_pos = {i: r for r, (i, _) in enumerate(lex_ranked)}
        dense_pos = {i: r for r, (i, _) in enumerate(dense_ranked)}
        order = sorted(fused.items(), key=lambda kv: kv[1], reverse=True)[:k]

        hits = []
        for i, score in order:
            c = self._chunks[i]
            hit = {
                "chunk_id": c["chunk_id"],
                "doc_id": c["doc_id"],
                "heading": c["heading"],
                "text": c["text"][:1400],
                "score": round(score, 6),
                "provenance": {
                    "source_path": c["source_path"],
                    "source_kind": c["source_kind"],
                    "asset_id": c["asset_id"] or "UNREGISTERED",
                    "license": c["license"] or "UNRECORDED",
                    "sha256": c["sha256"],
                    "retrieved_at": c["retrieved_at"],
                },
            }
            if explain:
                hit["explain"] = {
                    "matched_typed_terms": sorted(set(typed) & set(self._tokens[i]))[:20],
                    "matched_expanded_terms": sorted(
                        (set(q_tokens) - set(typed)) & set(self._tokens[i])
                    )[:20],
                    "bm25_rank": lex_pos.get(i),
                    "dense_rank": dense_pos.get(i),
                }
            hits.append(hit)

        # Confidence must be read on the scale the score was produced on.
        # Normalised BM25 tops out at 1.0; fused RRF tops out at 2/(K+1),
        # which is 0.0328, so the lexical thresholds reported everything as
        # low confidence the moment the dense half came online.
        max_score = (2.0 / (RRF_K + 1)) if dense_ranked else 1.0
        top = (hits[0]["score"] / max_score) if hits else 0.0
        return {
            "query": query,
            "mode": "hybrid" if dense_ranked else "lexical+ontology",
            "score_scale": "rrf" if dense_ranked else "normalised_bm25",
            "top_score_normalised": round(top, 4),
            "ontology_expansion": expansion,
            "candidates": len(candidates),
            "hits": hits,
            "confidence": (
                "none" if not hits else "low" if top < 0.35 else "moderate" if top < 0.7 else "high"
            ),
            "provenance_complete": all(
                h["provenance"]["license"] != "UNRECORDED" for h in hits
            ),
        }

    def stats(self) -> Dict[str, Any]:
        self._load()
        kinds = Counter(c["source_kind"] for c in self._chunks)
        embedded = sum(1 for c in self._chunks if c.get("embedding"))
        unlicensed = sum(1 for c in self._chunks if not c.get("license"))
        return {
            "chunks": len(self._chunks),
            "by_kind": dict(kinds),
            "embedded": embedded,
            "mode": "hybrid" if embedded else "lexical",
            "chunks_without_license": unlicensed,
            "vocabulary": len(self._df),
        }
