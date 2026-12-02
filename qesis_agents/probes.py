"""Live source probes: derive a source's status from a response, never a string.

`refresh_audit` reported ENTSO-E as BLOCKED because a CSV cell said BLOCKED.
That is not a check, it is a recital, and it cannot tell a working token from a
missing one. It is also the fifth instance of the same failure and the first in
the data layer rather than in code: a check that reads a stored claim about the
world is a check on the store, not on the world.

Two rules bind everything here.

The token is never handled by the ecosystem beyond reading it from the
environment at the moment of the call (D-006, AI_POLICY 5). It is not logged,
not echoed, not written to the store, not placed in a returned payload, and not
included in an exception message. `_redact` runs over every string that leaves
this module, because the failure mode of a credential is that it escapes in the
one path nobody thought about, which is usually the error path.

A 200 is not a pass. The probe asserts a minimum shape in the body and fails the
run below it, because a fetch that returns an empty body with a 200 looks exactly
like a working one from the status line, and four PeeringDB artefacts reported
success while delivering zero rows (L-055).
"""
from __future__ import annotations

import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

ENTSOE_ENDPOINT = "https://web-api.tp.entsoe.eu/api"
ENTSOE_TOKEN_VAR = "ENTSOE_API_TOKEN"

# Czech bidding zone. Small, always populated, and politically uninteresting,
# which is what you want in a liveness probe.
_PROBE_ZONE = "10YCZ-CEPS-----N"
_TIMEOUT = 20


def _redact(text: str, secret: Optional[str]) -> str:
    """Remove the token from anything about to be returned or logged."""
    if not text:
        return ""
    out = text
    if secret:
        out = out.replace(secret, "***REDACTED***")
    # Belt and braces: any securityToken= in a URL echoed back by the server.
    return re.sub(r"(securityToken=)[^&\s\"']+", r"\1***REDACTED***", out)


def entsoe_probe(token: Optional[str] = None) -> Dict[str, Any]:
    """Ask ENTSO-E for one small document and report what actually came back.

    Returns a verdict, never the token and never the document. The caller gets
    enough to act on and nothing that would be unsafe in a log or a report.
    """
    secret = token if token is not None else os.environ.get(ENTSOE_TOKEN_VAR, "").strip()
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

    if not secret:
        return {
            "source": "ENTSO-E Transparency REST API",
            "status": "BLOCKED",
            "reason": f"{ENTSOE_TOKEN_VAR} is not set in this process environment",
            "token_present": False,
            "remedy": (
                "Set the variable at user scope, then restart the shell so the "
                "process inherits it. The value is never pasted into a session."
            ),
            "checked_at": checked_at,
        }

    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=2)
    fmt = "%Y%m%d%H00"
    url = (
        f"{ENTSOE_ENDPOINT}?documentType=A65&processType=A16"
        f"&outBiddingZone_Domain={_PROBE_ZONE}"
        f"&periodStart={start.strftime(fmt)}&periodEnd={end.strftime(fmt)}"
        f"&securityToken={secret}"
    )

    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT) as resp:
            code = resp.getcode()
            body = resp.read(200_000).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(4000).decode("utf-8", errors="replace")
        except Exception:
            pass
        verdict = {
            401: "token rejected by ENTSO-E, it is not yet activated or is wrong",
            403: "token present but not authorised for this document type",
            429: "rate limited, the token works",
        }.get(exc.code, f"HTTP {exc.code}")
        return {
            "source": "ENTSO-E Transparency REST API",
            "status": "LIVE" if exc.code == 429 else "BLOCKED",
            "http_status": exc.code,
            "reason": verdict,
            "server_said": _redact(detail, secret)[:400],
            "token_present": True,
            "checked_at": checked_at,
        }
    except Exception as exc:
        return {
            "source": "ENTSO-E Transparency REST API",
            "status": "UNREACHABLE",
            "reason": _redact(f"{type(exc).__name__}: {exc}", secret),
            "token_present": True,
            "note": "network failure is not the same as a bad token; retry before concluding",
            "checked_at": checked_at,
        }

    # A 200 proves the request was served. It does not prove a document came
    # back. Assert the minimum shape and count the payload before calling it a
    # pass, because the empty-body 200 is precisely the case that looks healthy.
    points = body.count("<Point>")
    is_document = "GL_MarketDocument" in body
    rejected = "Acknowledgement_MarketDocument" in body

    if rejected and not is_document:
        reason_text = ""
        match = re.search(r"<text>(.*?)</text>", body, re.S)
        if match:
            reason_text = match.group(1).strip()
        return {
            "source": "ENTSO-E Transparency REST API",
            "status": "BLOCKED",
            "http_status": code,
            "reason": f"server returned an acknowledgement, not data: {_redact(reason_text, secret)[:300]}",
            "token_present": True,
            "checked_at": checked_at,
        }

    ok = is_document and points > 0
    return {
        "source": "ENTSO-E Transparency REST API",
        "status": "LIVE" if ok else "EMPTY",
        "http_status": code,
        "reason": (
            f"GL_MarketDocument with {points} points"
            if ok
            else "200 with no data points; a served request is not a delivered document (L-055)"
        ),
        "points_returned": points,
        "bytes": len(body),
        "token_present": True,
        "checked_at": checked_at,
    }


PROBES = {"entsoe_grid_load": entsoe_probe}


def probe_for(table_name: str):
    """The live probe for a scheduled table, or None if it has no probe yet."""
    return PROBES.get((table_name or "").strip())
