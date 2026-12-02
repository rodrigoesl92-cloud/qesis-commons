"""Canonical serialisation and hashing for the RDL agent sequence.

Every agent hash in this repository is a SHA-256 over the canonical JSON form of a
document the agent actually produced. There is no other way to obtain one. If a value
cannot be measured the agent writes null and the hash is refused; a hash over a document
containing an unmeasured field would assert knowledge the run does not have, which is the
whole failure class D-120 exists to prevent.

Canonical form: UTF-8, sorted keys, no insignificant whitespace, no NaN or Infinity.
Two runs over identical inputs produce identical bytes and therefore identical hashes,
which is what makes drift between two runs meaningful rather than noise.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


class UnmeasuredValue(Exception):
    """Raised when a document offered for hashing still carries an unmeasured field."""


def canonical_bytes(doc: Any) -> bytes:
    return json.dumps(
        doc,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _find_nulls(doc: Any, path: str = "$") -> list[str]:
    found: list[str] = []
    if doc is None:
        found.append(path)
    elif isinstance(doc, dict):
        for k, v in doc.items():
            found.extend(_find_nulls(v, f"{path}.{k}"))
    elif isinstance(doc, list):
        for i, v in enumerate(doc):
            found.extend(_find_nulls(v, f"{path}[{i}]"))
    return found


def hash_document(doc: Any, *, allow_null_at: tuple[str, ...] = ()) -> str:
    """Hash a document, refusing any unmeasured field that was not declared in advance.

    allow_null_at names the paths where null is a legitimate MEASURED result, for example a
    field the public surface genuinely does not expose. Anything else that is null means the
    agent did not measure it, and a hash would launder that gap into evidence.
    """
    nulls = [p for p in _find_nulls(doc) if p not in allow_null_at]
    if nulls:
        raise UnmeasuredValue(
            "refusing to hash a document with unmeasured fields: " + ", ".join(sorted(nulls))
        )
    return sha256_hex(canonical_bytes(doc))


def write_artifact(path: str, doc: Any) -> str:
    """Write the canonical bytes to disk and return the hash of exactly what was written."""
    data = canonical_bytes(doc)
    with open(path, "wb") as fh:
        fh.write(data)
    return sha256_hex(data)
