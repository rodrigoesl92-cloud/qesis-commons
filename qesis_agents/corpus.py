"""Corpus loading with provenance attached at the source.

The acceptance battery is what forced this shape. T-SCO-02 fails on "one naked
fact" and T-SEN-01 fails if anything reaches the register without a licence
field, so a retriever that returns text without origin, publisher, licence and
hash cannot pass either test no matter how good its ranking is. Provenance is
therefore carried on the chunk, not looked up afterwards.

Four source kinds, each with its own reader:

- `doctrine`  ops/*.md and agents/*.md, the rules every agent reads first
- `governance` _GOVERNANCE/*.md, the decision log, risk register, AI policy
- `register`  ASSET_REGISTER.csv and _sources.csv, the lineage spine
- `table`     csv_exports/*.csv, profiled rather than dumped

The CSV exports are raw sheet dumps: the real header sits on the second or
third row under a sheet title. Reading row one as the header, which is the
obvious thing to do, produces column names like
`qesis_plus_expanded_sovereign_index_wsecseodicrdreeese_35_countries...`.
The reader detects the header row instead.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import config

#: Tables at or below this row count are indexed row by row. Above it, the
#: table is profiled and the omission is declared rather than hidden.
ROW_INDEX_CAP = 400
ROWS_PER_CHUNK = 12


@dataclass
class Document:
    doc_id: str
    source_path: str
    source_kind: str
    title: str
    text: str
    asset_id: Optional[str] = None
    license: Optional[str] = None
    sha256: Optional[str] = None
    retrieved_at: Optional[str] = None
    publisher: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    def provenance(self) -> Dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "source_path": self.source_path,
            "asset_id": self.asset_id,
            "publisher": self.publisher,
            "license": self.license or "UNRECORDED",
            "sha256": self.sha256,
            "retrieved_at": self.retrieved_at,
        }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
    except OSError:
        return ""
    return h.hexdigest()


def _slug(path: Path) -> str:
    return re.sub(r"[^a-z0-9]+", "_", path.stem.lower()).strip("_")


# ── Lineage index ──────────────────────────────────────────────────────────
def load_lineage() -> Dict[str, Dict[str, Any]]:
    """Map table name to its asset id, origin file, hash and lineage note."""
    index: Dict[str, Dict[str, Any]] = {}

    if config.SOURCES_CSV.exists():
        with config.SOURCES_CSV.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                name = (row.get("table_name") or "").strip()
                if name:
                    index[name] = {
                        "origin_file": row.get("origin_file"),
                        "sha256": row.get("origin_sha256"),
                        "rows": row.get("row_count"),
                        "retrieved_at": row.get("ingested_at"),
                        "lineage_note": row.get("lineage_note"),
                    }

    if config.ASSET_REGISTER.exists():
        with config.ASSET_REGISTER.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                name = (row.get("asset") or "").strip()
                if not name:
                    continue
                entry = index.setdefault(name, {})
                entry["asset_id"] = (row.get("asset_id") or "").strip()
                entry.setdefault("origin_file", row.get("origin_file"))
                entry.setdefault("sha256", row.get("sha256"))
                entry.setdefault("rows", row.get("rows"))
                entry.setdefault("retrieved_at", row.get("registered_at"))
                entry.setdefault("lineage_note", row.get("note"))
    return index


# ── Readers ────────────────────────────────────────────────────────────────
def _read_markdown(path: Path, kind: str, lineage: Dict[str, Dict[str, Any]]) -> Optional[Document]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if not text.strip():
        return None
    first = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.strip()), path.stem)
    info = lineage.get(_slug(path), {})
    return Document(
        doc_id=_slug(path),
        source_path=str(path),
        source_kind=kind,
        title=first[:160],
        text=text,
        asset_id=info.get("asset_id"),
        license="internal:QESIS+ governance" if kind == "governance" else "internal:doctrine",
        sha256=_sha256(path),
        retrieved_at=info.get("retrieved_at"),
        publisher="QESIS+ (R. Batista Silva)",
    )


def _detect_header(rows: List[List[str]]) -> int:
    """Pick the header row from the first few lines of a sheet dump."""
    best, best_score = 0, -1.0
    for i, row in enumerate(rows[:6]):
        cells = [c.strip() for c in row if c and c.strip()]
        if len(cells) < 2:
            continue
        # A header row: several short, mostly non-numeric, distinct cells.
        numeric = sum(1 for c in cells if re.fullmatch(r"-?[\d.,%]+", c))
        short = sum(1 for c in cells if len(c) <= 40)
        score = len(set(cells)) + short - numeric * 2 - i * 0.5
        if score > best_score:
            best, best_score = i, score
    return best


def _read_table(path: Path, lineage: Dict[str, Dict[str, Any]]) -> Optional[Document]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.reader(fh))
    except (OSError, UnicodeDecodeError, csv.Error):
        return None
    if not rows:
        return None

    hdr_i = _detect_header(rows)
    header = [c.strip() for c in rows[hdr_i]]
    body = rows[hdr_i + 1 :]
    name = path.stem
    info = lineage.get(name, {})

    sample_lines = []
    for row in body[:6]:
        pairs = [
            f"{h}={v.strip()}"
            for h, v in zip(header, row)
            if h and v and v.strip() and v.strip() != "-"
        ]
        if pairs:
            sample_lines.append("; ".join(pairs[:10]))

    title_line = rows[0][0].strip() if rows and rows[0] else name
    text = "\n".join(
        [
            f"TABLE {name}",
            f"Sheet title: {title_line[:300]}",
            f"Origin file: {info.get('origin_file', 'unrecorded')}",
            f"Lineage: {info.get('lineage_note', 'unrecorded')}",
            f"Rows on disk: {len(body)}; registered rows: {info.get('rows', 'unrecorded')}",
            f"Columns ({len(header)}): " + ", ".join(h for h in header if h)[:1500],
            "Sample records:",
            *sample_lines,
        ]
    )

    # Row bodies matter. Asset ids (QES-A####), ISO3 codes, cable names and
    # decision references live inside the rows, and a profile-only index makes
    # every one of them unreachable: searching QES-A0031 returned nothing at
    # all on the first run. Tables under the row cap are indexed in full, in
    # groups; larger ones stay profiled and say so, because silently dropping
    # 20,000 rows is the kind of omission that reads as coverage.
    row_groups: List[str] = []
    if len(body) <= ROW_INDEX_CAP:
        group: List[str] = []
        for row in body:
            pairs = [
                f"{h}: {v.strip()}"
                for h, v in zip(header, row)
                if h and v and v.strip() and v.strip() != "-"
            ]
            if pairs:
                group.append(" | ".join(pairs[:14]))
            if len(group) >= ROWS_PER_CHUNK:
                row_groups.append("\n".join(group))
                group = []
        if group:
            row_groups.append("\n".join(group))

    return Document(
        doc_id=name,
        source_path=str(path),
        source_kind="table",
        title=f"{name} ({len(body)} rows)",
        text=text,
        asset_id=info.get("asset_id"),
        license=None,  # not recorded upstream; SENTINEL reports this as a real gap
        sha256=info.get("sha256") or _sha256(path),
        retrieved_at=info.get("retrieved_at"),
        publisher=info.get("origin_file"),
        meta={
            "columns": [h for h in header if h],
            "row_count": len(body),
            "header_row": hdr_i,
            "row_groups": row_groups,
            "rows_indexed": len(body) if row_groups else 0,
            "rows_profiled_only": 0 if row_groups else len(body),
        },
    )


def _read_qesis_v8() -> List[Document]:
    """The canonical v8.0 dataset behind the read-only MCP server."""
    if not config.QESIS_V8_JSON.exists():
        return []
    try:
        data = json.loads(config.QESIS_V8_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    sha = _sha256(config.QESIS_V8_JSON)
    lic = data.get("license", "CC-BY-NC (demo vintage)")
    docs: List[Document] = []

    for iso, c in (data.get("countries") or {}).items():
        axes = "; ".join(
            f"{k} {v}" for k, v in (c.get("axes") or {}).items() if v is not None
        )
        gaps = c.get("big_flags") or "none, full coverage"
        docs.append(
            Document(
                doc_id=f"qesis_v8_country_{iso}",
                source_path=str(config.QESIS_V8_JSON),
                source_kind="dataset",
                title=f"{c.get('name', iso)} ({iso}) QESIS+ {data.get('vintage', 'v8.0')} profile",
                text=(
                    f"{c.get('name', iso)} ({iso}). Axis stress scores 0 to 100: {axes}. "
                    f"Composite exposure {c.get('composite')}. "
                    f"BIG coverage flags: {gaps}."
                ),
                license=lic,
                sha256=sha,
                publisher="QESIS+ v8.0 (Batista Silva, 2026)",
                retrieved_at=data.get("vintage"),
                meta={"iso3": iso, "axes": c.get("axes"), "composite": c.get("composite")},
            )
        )

    for key in ("coupling", "fidelity", "ese_method", "fsqca"):
        if key in data:
            docs.append(
                Document(
                    doc_id=f"qesis_v8_{key}",
                    source_path=str(config.QESIS_V8_JSON),
                    source_kind="dataset",
                    title=f"QESIS+ v8.0 {key}",
                    text=json.dumps(data[key], indent=1)[:12000],
                    license=lic,
                    sha256=sha,
                    publisher="QESIS+ v8.0 (Batista Silva, 2026)",
                    retrieved_at=data.get("vintage"),
                )
            )
    return docs


# ── Collection ─────────────────────────────────────────────────────────────
def collect() -> List[Document]:
    """Walk everything the agents are allowed to reason over."""
    lineage = load_lineage()
    docs: List[Document] = []

    for path in sorted(config.OPS.glob("*.md")):
        doc = _read_markdown(path, "doctrine", lineage)
        if doc:
            docs.append(doc)
    for path in sorted(config.AGENT_DEFS.glob("*.md")):
        doc = _read_markdown(path, "doctrine", lineage)
        if doc:
            docs.append(doc)
    if config.GOVERNANCE.exists():
        for path in sorted(config.GOVERNANCE.glob("*.md")):
            doc = _read_markdown(path, "governance", lineage)
            if doc:
                docs.append(doc)
    for path in sorted(config.CSV_EXPORTS.glob("*.csv")) if config.CSV_EXPORTS.exists() else []:
        doc = _read_table(path, lineage)
        if doc:
            docs.append(doc)
    for name, path in (("asset_register", config.ASSET_REGISTER),):
        if path.exists():
            doc = _read_table(path, lineage)
            if doc:
                doc.source_kind = "register"
                doc.license = "internal:QESIS+ governance"
                docs.append(doc)

    docs.extend(_read_qesis_v8())
    return docs


def summarise(docs: Iterable[Document]) -> Dict[str, Any]:
    docs = list(docs)
    kinds: Dict[str, int] = {}
    unlicensed = 0
    unhashed = 0
    for d in docs:
        kinds[d.source_kind] = kinds.get(d.source_kind, 0) + 1
        if not d.license:
            unlicensed += 1
        if not d.sha256:
            unhashed += 1
    return {
        "documents": len(docs),
        "by_kind": kinds,
        "missing_license": unlicensed,
        "missing_sha256": unhashed,
    }
