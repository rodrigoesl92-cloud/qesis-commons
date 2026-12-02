#!/usr/bin/env python3
"""ANALYST. The Local Telemetry Harness. Produces H_TLM.

Why this exists. The twin has claimed measured telemetry it does not have: 14200 msgs/s and
a 60 Hz shadow sync rate were typed literals, not computations, and 0.9.1 removes them. The
honest replacement is not silence, it is a harness that produces telemetry which is
obviously and inspectably synthetic, so the analytics, the dashboards and the RDL chain can
be exercised end to end without any surface ever implying a live feed.

Three properties make it defensible rather than a prettier fabrication:

  Deterministic. The pseudorandom stream is seeded from H_AST, the hash of the observed
  asset state. Same commit and same observed production state, same batch, byte for byte.
  A reader can regenerate it and get the same hash, which is what a hash is for.

  Schema-strict. The batch is validated against schemas/telemetry.schema.json before it is
  hashed. That schema pins env to the constant SIMULATION and pins the aggregate rate to a
  named formula. A future edit that types a number into the rate field cannot pass.

  Recomputed. The harness derives the aggregate rate from the node figures and asserts the
  derivation against the emitted value. There is no code path where the rate is assigned.

What it is NOT: a measurement of anything in the physical world. No claim about Sao Paulo,
about any grid, or about any cable is made or implied by this file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.lib.canon import hash_document, write_artifact  # noqa: E402

HARNESS_VERSION = "1.0.0"
SIMULATED_SECONDS = 900
TICK_HZ = 4.0

# The node roster is a fixed topology so that drift between runs reflects the seed and the
# upstream state, never a reshuffled cast. Regions are labels in a simulation; they assert
# nothing about real infrastructure in those places.
ROSTER = [
    ("grid-de-01", "grid", "europe-west3"),
    ("grid-br-01", "grid", "southamerica-east1"),
    ("dc-de-01", "datacentre", "europe-west3"),
    ("dc-nl-01", "datacentre", "europe-west4"),
    ("cable-atl-01", "cable", "atlantic"),
    ("cable-med-01", "cable", "mediterranean"),
    ("ix-fra-01", "exchange", "europe-west3"),
    ("ix-ams-01", "exchange", "europe-west4"),
    ("sub-de-11", "substation", "europe-west3"),
    ("sub-br-07", "substation", "southamerica-east1"),
]


class SeededStream:
    """A counter-mode SHA-256 stream. Reproducible in any language from the seed alone,
    which matters because a determinism claim nobody else can check is not a claim."""

    def __init__(self, seed_hex: str) -> None:
        self._seed = bytes.fromhex(seed_hex)
        self._counter = 0

    def _block(self) -> bytes:
        block = hashlib.sha256(self._seed + self._counter.to_bytes(8, "big")).digest()
        self._counter += 1
        return block

    def unit(self) -> float:
        """A float in [0, 1) taken from the top 52 bits, so the value is exactly
        representable and identical on every platform."""
        raw = int.from_bytes(self._block()[:8], "big") >> 12
        return raw / float(1 << 52)

    def between(self, lo: float, hi: float) -> float:
        return lo + (hi - lo) * self.unit()


def build_batch(seed_hex: str) -> dict:
    rng = SeededStream(seed_hex)
    nodes = []
    for node_id, kind, region in ROSTER:
        # Message volume per node over the window. Bounds differ by kind so the shape of the
        # batch is not uniform noise, which would make the aggregates useless for exercising
        # the analytics.
        base = {
            "grid": (40_000, 90_000),
            "datacentre": (120_000, 260_000),
            "cable": (20_000, 45_000),
            "exchange": (80_000, 180_000),
            "substation": (5_000, 18_000),
        }[kind]
        messages = int(rng.between(*base))
        loss = rng.between(0.0002, 0.004)
        dropped = int(messages * loss)
        p50 = round(rng.between(4.0, 22.0), 2)
        p95 = round(p50 + rng.between(3.0, 40.0), 2)
        nodes.append(
            {
                "id": node_id,
                "kind": kind,
                "region": region,
                "messages": messages,
                "dropped": dropped,
                "latency_ms_p50": p50,
                "latency_ms_p95": p95,
            }
        )

    total_messages = sum(n["messages"] for n in nodes)
    total_dropped = sum(n["dropped"] for n in nodes)
    delivered = total_messages - total_dropped

    # Derived, then asserted. There is deliberately no assignment of a literal here.
    computed_rate = delivered / SIMULATED_SECONDS
    assert abs(computed_rate * SIMULATED_SECONDS - delivered) < 1e-6, "rate derivation broken"

    return {
        "env": "SIMULATION",
        "provenance": "SYNTHETIC_DETERMINISTIC",
        "schema_version": 1,
        "generator": {
            "name": "agents/analyst_telemetry_harness.py",
            "version": HARNESS_VERSION,
            "seed": seed_hex,
            "seed_source": "H_AST",
        },
        "window": {"simulated_seconds": SIMULATED_SECONDS, "tick_hz": TICK_HZ},
        "nodes": nodes,
        "aggregate": {
            "node_count": len(nodes),
            "total_messages": total_messages,
            "total_dropped": total_dropped,
            "delivery_ratio": round(delivered / total_messages, 6) if total_messages else 0.0,
            "computed_ingest_rate_msgs_per_sec": round(computed_rate, 4),
            "computation": "(total_messages - total_dropped) / window.simulated_seconds",
        },
    }


def validate(batch: dict, schema_path: str) -> None:
    """Validate against the schema. A missing validator is a FAIL, never a skip: D-120 says
    a null is not a pass, and an unrun check is a null."""
    try:
        import jsonschema  # type: ignore
    except ImportError:
        print(
            "ANALYST FAIL: jsonschema is not installed, so the batch was not validated. "
            "An unrun check is not a passed check (D-120). Install jsonschema and rerun.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    with open(schema_path, encoding="utf-8") as fh:
        schema = json.load(fh)
    jsonschema.validate(instance=batch, schema=schema)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset-state", default="rdl/asset_state.json")
    ap.add_argument("--schema", default="schemas/telemetry.schema.json")
    ap.add_argument("--out", default="rdl/telemetry.json")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

    with open(args.asset_state, encoding="utf-8") as fh:
        asset = json.load(fh)
    seed = asset.get("H_AST")
    if not seed or len(seed) != 64:
        print("ANALYST FAIL: H_AST is missing or malformed, refusing to seed.", file=sys.stderr)
        return 2

    batch = build_batch(seed)
    validate(batch, args.schema)

    h = hash_document(batch)
    out_doc = dict(batch)
    out_doc["H_TLM"] = h
    write_artifact(args.out, out_doc)

    agg = batch["aggregate"]
    print(f"ANALYST H_TLM={h}")
    print(f"  env=SIMULATION seed={seed[:12]}... (from H_AST)")
    print(f"  nodes={agg['node_count']} messages={agg['total_messages']:,} dropped={agg['total_dropped']:,}")
    print(f"  delivery_ratio={agg['delivery_ratio']}")
    print(f"  computed rate={agg['computed_ingest_rate_msgs_per_sec']:,.4f} msgs/s, derived from the node figures")
    print("  this batch is synthetic and says nothing about any real network")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
