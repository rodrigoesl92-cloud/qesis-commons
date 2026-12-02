#!/usr/bin/env python3
"""SCOUT. Produces H_AST, the hash of the observed asset state.

What this agent measures, and nothing else:

  1. The git tree of the commit under test. This is the exact content of the codebase and
     is obtained from git, not asserted. It is the strongest asset-state signal available
     and it costs nothing.
  2. The observable descriptor of the deployed front end and backend, read over public
     HTTP: status code, the version the service reports about itself, selected response
     headers, and the served content hash of the endpoints that return JSON.

What this agent does NOT do: it does not describe the Cloud Run service through gcloud,
because no workload-identity credential is configured for this workflow. That capability is
NOT BUILT. Rather than assert a control-plane view it does not have, the document records
`control_plane: null` at a declared path and says why. When workload identity federation is
configured, set GCP_WIF_PROVIDER and this agent will populate it from
`gcloud run services describe`; until then the null is the measurement.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.lib.canon import hash_document, sha256_hex, write_artifact  # noqa: E402

TIMEOUT = 20

FRONT_END = os.environ.get("TWIN_ORIGIN", "https://twin.qesis.eu")

# Endpoints observed on every run. `expect` is the status this run treats as healthy; a
# different status is recorded as measured, never corrected, and the drift agent decides
# whether it matters.
OBSERVED = [
    {"path": "/api/health", "method": "GET", "expect": 200, "capture_body": True},
    {"path": "/api/stir/canonical", "method": "GET", "expect": 200, "capture_body": True},
    {"path": "/api/config", "method": "GET", "expect": 200, "capture_body": False},
    # QA 2026-10-23 (F-01): declared in infra/declared_state.json endpoints so HERALD checks its body
    # for prohibited claims. Body hash not captured: the payload carries served_at and live risk.
    {"path": "/api/geopolitical/opportunity-telemetry", "method": "GET", "expect": 200, "capture_body": False},
]


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def observe(url: str, method: str) -> dict:
    req = urllib.request.Request(url, method=method)
    req.add_header("User-Agent", "qesis-scout/1.0 (+rdl asset state)")
    req.add_header("Accept", "application/json")
    started = datetime.now(timezone.utc)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read()
            status = resp.status
            headers = dict(resp.headers)
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        headers = dict(exc.headers)
    except Exception as exc:  # network failure is a measurement, and a bad one
        return {
            "reachable": False,
            "error_class": type(exc).__name__,
            "status": 0,
            "body_sha256": None,
            "elapsed_ms": None,
            "server_version": None,
        }
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    version = None
    try:
        parsed = json.loads(body.decode("utf-8"))
        if isinstance(parsed, dict):
            version = parsed.get("version") or parsed.get("twinVersion")
    except Exception:
        version = None
    return {
        "reachable": True,
        "error_class": None,
        "status": status,
        "body_sha256": sha256_hex(body),
        # Rounded to 50 ms buckets on purpose. Latency is real but jittery, and an unbucketed
        # figure would make every run drift from the last for no substantive reason.
        "elapsed_ms": int(round(elapsed * 1000 / 50.0)) * 50,
        "server_version": version,
        "content_type": headers.get("Content-Type"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="rdl/asset_state.json")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

    commit = git("rev-parse", "HEAD")
    tree = git("rev-parse", "HEAD^{tree}")

    endpoints = {}
    for spec in OBSERVED:
        result = observe(FRONT_END + spec["path"], spec["method"])
        result["expected_status"] = spec["expect"]
        result["status_matches_expectation"] = result["status"] == spec["expect"]
        if not spec["capture_body"]:
            result.pop("body_sha256", None)
            result["body_sha256_captured"] = False
        else:
            result["body_sha256_captured"] = True
        endpoints[spec["path"]] = result

    doc = {
        "agent": "SCOUT",
        "produces": "H_AST",
        "schema_version": 1,
        "env": os.environ.get("QESIS_ENV", "PRODUCTION_OBSERVATION"),
        "repository": {
            "commit": commit,
            "tree": tree,
            "ref": os.environ.get("GITHUB_REF_NAME", git("rev-parse", "--abbrev-ref", "HEAD")),
        },
        "origin": FRONT_END,
        "endpoints": endpoints,
        "control_plane": {
            "source": "NOT_MEASURED",
            "reason": (
                "no workload identity credential is configured for this workflow, so the "
                "Cloud Run control plane was not queried. This is a missing capability, "
                "not a healthy state."
            ),
        },
        "unreachable_count": sum(1 for e in endpoints.values() if not e["reachable"]),
        "mismatch_count": sum(
            1 for e in endpoints.values() if not e["status_matches_expectation"]
        ),
    }

    # elapsed_ms and server_version are legitimately null when an endpoint is unreachable or
    # does not report a version; those paths are declared so the refusal stays meaningful.
    allowed = tuple(
        f"$.endpoints.{p}.{field}"
        for p in endpoints
        for field in ("elapsed_ms", "server_version", "content_type", "error_class", "body_sha256")
    )
    h = hash_document(doc, allow_null_at=allowed)
    doc["H_AST"] = h
    written = write_artifact(args.out, doc)

    print(f"SCOUT H_AST={h}")
    print(f"  artifact {args.out} sha256={written}")
    print(f"  commit={commit[:12]} tree={tree[:12]}")
    for path, e in endpoints.items():
        flag = "ok " if e["status_matches_expectation"] else "OFF"
        print(f"  {flag} {path} status={e['status']} expected={e['expected_status']}")

    if doc["unreachable_count"]:
        print("SCOUT: at least one endpoint was unreachable. Recorded, not corrected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
