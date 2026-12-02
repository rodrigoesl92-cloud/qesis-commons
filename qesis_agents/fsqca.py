"""Fuzzy-set Qualitative Comparative Analysis engine.

Implements the pipeline specified in the compliance strategy document:
logistic calibration against three qualitative anchors, a 2^k truth table
built by fuzzy intersection, and set-theoretic consistency and coverage.

Four corrections against the reference implementation in that document, each
of which changes results rather than style:

1. **Calibration used one alpha.** `alpha = ln(19) / (x_in - x_cross)` puts
   0.95 at `x_in` correctly, but only lands 0.05 on `x_out` when the anchors
   happen to be symmetric around the crossover. Ragin's direct method uses a
   separate slope on each side. Asymmetric anchors are the normal case in this
   dataset, so the single-alpha version silently mis-calibrates.
2. **`if score == 0.5`** compares floats for equality and therefore almost
   never fires. The nudge has to be a tolerance band.
3. **Bit order.** `[(i >> bit) & 1 for bit in range(k)]` joined left to right
   prints the least significant bit first, so the configuration label reads
   backwards relative to the condition order it is zipped against.
4. **Coverage denominator.** Consistency and coverage were both computed, but
   the document never computed solution-level consistency and coverage across
   the surviving configurations, which is what a solution is actually judged
   on. Added, along with the PRI score that separates a configuration
   consistent with the outcome from one consistent with its negation.

Pure standard library. numpy is used when present and is not required.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

EPS = 1e-9
NUDGE = 0.001  # keeps memberships off the 0.5 ambiguity line


def calibrate(
    raw: Sequence[float],
    x_in: float,
    x_cross: float,
    x_out: float,
    condition_name: str = "condition",
) -> Dict[str, Any]:
    """Logistic calibration into fuzzy membership on [0, 1].

    Anchors: `x_in` maps to 0.95, `x_cross` to 0.50, `x_out` to 0.05. The
    direction is inferred, so a condition where low values mean high
    membership works by passing `x_in < x_out`.
    """
    if x_in == x_cross or x_cross == x_out:
        raise ValueError("Qualitative anchors must be distinct.")
    if (x_in > x_cross) != (x_cross > x_out):
        raise ValueError(
            "Anchors must be monotonic: expected x_in > x_cross > x_out or the reverse."
        )

    ln19 = math.log(19.0)
    alpha_hi = ln19 / (x_in - x_cross)      # slope above the crossover
    alpha_lo = ln19 / (x_cross - x_out)     # slope below it

    scores: List[float] = []
    for value in raw:
        v = float(value)
        alpha = alpha_hi if (v >= x_cross) == (x_in > x_cross) else alpha_lo
        z = -alpha * (v - x_cross)
        # Guard the exponential so extreme values saturate instead of raising.
        if z > 700:
            score = 0.0
        elif z < -700:
            score = 1.0
        else:
            score = 1.0 / (1.0 + math.exp(z))
        if abs(score - 0.5) < NUDGE:
            score = 0.5 + NUDGE if score >= 0.5 else 0.5 - NUDGE
        scores.append(round(min(max(score, 0.0), 1.0), 4))

    return {
        "condition_name": condition_name,
        "anchors": {"x_in": x_in, "x_cross": x_cross, "x_out": x_out},
        "alpha_above_crossover": round(alpha_hi, 6),
        "alpha_below_crossover": round(alpha_lo, 6),
        "raw_count": len(scores),
        "calibrated_scores": scores,
        "method": "Ragin direct method, two-sided logistic",
    }


def _fuzzy_and(values: Sequence[float]) -> float:
    return min(values) if values else 0.0


def consistency_coverage(x: Sequence[float], y: Sequence[float]) -> Dict[str, float]:
    """Set-theoretic sufficiency of X for Y, plus PRI."""
    sum_x = sum(x)
    sum_y = sum(y)
    sum_min = sum(min(a, b) for a, b in zip(x, y))
    cons = sum_min / sum_x if sum_x > EPS else 0.0
    cov = sum_min / sum_y if sum_y > EPS else 0.0

    # PRI: proportional reduction in inconsistency. Separates a configuration
    # that is consistent with the outcome from one consistent with both the
    # outcome and its negation, which is the classic fsQCA trap.
    #
    # D-134, 2026-09-17. The subtracted term is the membership in X AND Y AND
    # ~Y, min(X, Y, 1-Y), as Ragin (2008) defines it and as QCA::pof and
    # SetMethods::QCAfit compute it. Through v9.0 this function subtracted
    # min(X, 1-Y), the membership in X AND ~Y, which is a different set: it
    # omits the Y term, so a case whose X exceeds both Y and 1-Y was charged
    # more inconsistency than it carries. Every PRI served through v9.0 is
    # therefore lower than the defined measure (complex solution 0.8360
    # against 0.8537). No consistency or coverage figure is affected. The
    # served block is corrected by the axis pipeline at the next vintage, not
    # by editing the artifact (L-085).
    sum_min_not = sum(min(a, b, 1.0 - b) for a, b in zip(x, y))
    denom = sum_x - sum_min_not
    pri = (sum_min - sum_min_not) / denom if denom > EPS else 0.0
    return {
        "consistency": round(cons, 4),
        "coverage": round(cov, 4),
        "pri": round(max(pri, 0.0), 4),
    }


def necessity(x: Sequence[float], y: Sequence[float]) -> Dict[str, float]:
    """Necessity is sufficiency with the arguments swapped."""
    swapped = consistency_coverage(y, x)
    return {
        "necessity_consistency": swapped["consistency"],
        "necessity_coverage": swapped["coverage"],
    }


# Thresholds for the necessity gate. Working conventions, not laws, which is why
# they are named here rather than buried at the call site.
RON_PUBLISHABLE = 0.60
RON_TRIVIAL = 0.50
COVN_PUBLISHABLE = 0.60
#: D-109, 2026-08-12. The conjunctive bar. Consistency alone cannot establish
#: necessity, and RoN alone is worse: RoN rewards rarity, so a condition that is
#: almost never present scores near 1.0 by construction. Under the RoN-only rule
#: GCI_inv returned consistency_N 0.0217 with RoN 1.0000 and was labelled
#: NECESSARY. A condition present in two percent of the outcome is not necessary
#: for it under any reading. Both bars must hold, and so must coverage_N.
CONSN_PUBLISHABLE = 0.90

#: The rule as data, so a caller can declare it and a gate can recompute from it.
#: D-109 was first applied by patching the served artifact while this function
#: kept emitting the superseded rule, which is L-085: a rule applied to an
#: artifact and not to its generator has been described, not enforced.
D109_THRESHOLDS = {
    "consistency_N_publishable": CONSN_PUBLISHABLE,
    "RoN_publishable": RON_PUBLISHABLE,
    "RoN_trivial_below": RON_TRIVIAL,
    "coverage_N_publishable": COVN_PUBLISHABLE,
}


def relevance_of_necessity(x: Sequence[float], y: Sequence[float]) -> float:
    """Relevance of Necessity, Schneider and Wagemann.

    `RoN = sum(1 - X) / sum(1 - min(X, Y))`.

    Consistency alone cannot establish necessity. A condition held by almost
    every case is a superset of almost every outcome, so it scores high
    consistency without carrying information. RoN is the correction: as X
    approaches constancy the numerator approaches zero and RoN collapses,
    which is the signal consistency cannot give.
    """
    num = sum(1.0 - float(v) for v in x)
    den = sum(1.0 - min(float(a), float(b)) for a, b in zip(x, y))
    return round(num / den, 4) if den > EPS else 0.0


def necessity_gate(
    x: Sequence[float],
    y: Sequence[float],
    condition_name: str = "condition",
    thresholds: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Necessity with the artefact checks that make it readable.

    A bare consistency number is not publishable as necessity. This returns the
    four measures that let a reader tell a finding from an artefact, and applies
    the decision rule rather than leaving it to prose:

    * `consistency_N`, `sum(min(X,Y)) / sum(Y)`, the usual number.
    * `coverage_N`, `sum(min(X,Y)) / sum(X)`, how much of the condition the
      outcome accounts for.
    * `RoN`, which falls towards zero as the condition approaches constancy.
    * necessity re-run against `~Y`. A condition necessary for an outcome and
      for its negation is necessary for nothing.

    On `coverage_N`: the session brief wrote it as `sum(min(X,Y)) / sum(Y)`,
    which is the consistency formula. Implemented that way the gate would compare
    a number against itself and pass whenever consistency passed, defeating the
    reason the gate exists. The standard denominator, `sum(X)`, is used instead
    and the divergence is recorded here rather than made silently.
    """
    # The rule is a parameter, defaulting to D-109. Every threshold must be
    # present: a rule with a missing bar silently stops testing that dimension,
    # which is how a gate reads as applied while enforcing less than it claims.
    t = dict(D109_THRESHOLDS)
    if thresholds:
        unknown = sorted(set(thresholds) - set(D109_THRESHOLDS))
        if unknown:
            raise ValueError(
                f"necessity_gate: unknown threshold(s) {unknown}. A bar the rule "
                "does not define cannot be applied and would pass silently.")
        t.update(thresholds)
    missing = [k for k, v in t.items() if v is None]
    if missing:
        raise ValueError(f"necessity_gate: threshold(s) {missing} are None.")
    CONS_BAR = t["consistency_N_publishable"]
    RON_BAR = t["RoN_publishable"]
    RON_TRIV = t["RoN_trivial_below"]
    COVN_BAR = t["coverage_N_publishable"]

    xs = [float(v) for v in x]
    ys = [float(v) for v in y]
    not_y = [1.0 - v for v in ys]

    base = necessity(xs, ys)
    cons_n = base["necessity_consistency"]
    cov_n = base["necessity_coverage"]
    ron = relevance_of_necessity(xs, ys)

    neg = necessity(xs, not_y)
    cons_neg = neg["necessity_consistency"]

    n_above_half = sum(1 for v in xs if v > 0.5)
    prevalence = round(n_above_half / len(xs), 4) if xs else 0.0

    # The decision rule, encoded. RoN is checked first because a trivial
    # condition is trivial no matter how well the other two numbers read.
    if ron < RON_TRIV:
        verdict = "NON-NECESSARY"
        label = (
            f"RoN {ron} is below {RON_TRIV}. Report {condition_name} explicitly as "
            "non-necessary or trivial. The consistency figure is an artefact of prevalence."
        )
    else:
        # D-109 is conjunctive. Every failing bar is named, because a reader who
        # is told only that the label was declined cannot tell a condition that
        # missed one bar narrowly from one that failed all three.
        fails = []
        if cons_n < CONS_BAR:
            fails.append(f"consistency_N {cons_n} below {CONS_BAR}")
        if ron < RON_BAR:
            fails.append(f"RoN {ron} below {RON_BAR}")
        if cov_n < COVN_BAR:
            fails.append(f"coverage_N {cov_n} below {COVN_BAR}")
        if fails:
            verdict = "LABEL-DECLINED"
            label = ("Report the values and decline the necessity label: "
                     + "; ".join(fails)
                     + ". D-109 is conjunctive, so one failing measure declines it.")
        else:
            verdict = "NECESSARY"
            label = (
                f"Publishable as necessary: consistency_N {cons_n} clears {CONS_BAR}, "
                f"RoN {ron} clears {RON_BAR}, coverage_N {cov_n} clears {COVN_BAR}. "
                f"Prevalence caveat: {condition_name} holds above 0.5 in "
                f"{n_above_half} of {len(xs)} cases ({prevalence})."
            )

    # A condition that is "necessary" for both Y and ~Y is necessary for neither.
    # Two signals, because the absolute one alone is too coarse. A condition can
    # sit well under 0.90 against both and still be uninformative if it scores no
    # better against the outcome than against its negation, and that relative
    # comparison is the one that catches a prevalent condition.
    also_necessary_for_negation = cons_neg >= 0.90
    no_better_than_negation = cons_neg >= cons_n
    if also_necessary_for_negation:
        verdict = "TRIVIAL"
        label = (
            f"{condition_name} returns necessity consistency {cons_neg} against the negated "
            f"outcome as well as {cons_n} against the outcome. A condition necessary for a "
            "result and for its absence discriminates nothing. Report as trivial."
        )
    elif no_better_than_negation and verdict != "NON-NECESSARY":
        verdict = "TRIVIAL"
        label = (
            f"{condition_name} scores {cons_neg} against the negated outcome against "
            f"{cons_n} against the outcome, so it tracks the negation at least as closely "
            "as the result. Neither figure is evidence of necessity. Report as trivial."
        )

    return {
        "condition": condition_name,
        "consistency_N": cons_n,
        "coverage_N": cov_n,
        "relevance_of_necessity": ron,
        "cases_above_half": n_above_half,
        "n": len(xs),
        "prevalence": prevalence,
        "negated_outcome": {
            "consistency_N": cons_neg,
            "coverage_N": neg["necessity_coverage"],
            "also_necessary_for_negation": also_necessary_for_negation,
            "no_better_than_negation": no_better_than_negation,
        },
        "thresholds": dict(t),
        "rule": "D-109 conjunctive",
        "verdict": verdict,
        "reading": label,
    }


def truth_table(
    data_matrix: Dict[str, Sequence[float]],
    outcome_key: str,
    consistency_cutoff: float = 0.80,
    frequency_cutoff: float = 1.0,
) -> Dict[str, Any]:
    """Build the 2^k truth table and evaluate every configuration.

    Returns all rows, not only the surviving ones. A configuration that fails
    the cutoff is evidence too: the document's version discarded them, which
    makes the solution impossible to audit.
    """
    if outcome_key not in data_matrix:
        raise KeyError(f"Outcome key '{outcome_key}' not present in data matrix.")

    conditions = [c for c in data_matrix if c != outcome_key]
    if not conditions:
        raise ValueError("At least one causal condition is required.")
    k = len(conditions)
    if k > 12:
        raise ValueError(f"{k} conditions means {2**k} rows; limit is 12 for tractability.")

    n = len(data_matrix[outcome_key])
    for name, col in data_matrix.items():
        if len(col) != n:
            raise ValueError(f"Column '{name}' has {len(col)} rows, expected {n}.")
        for v in col:
            if not (0.0 - EPS <= float(v) <= 1.0 + EPS):
                raise ValueError(f"Column '{name}' holds {v}, which is outside [0,1]. Calibrate first.")

    outcome = [float(v) for v in data_matrix[outcome_key]]
    rows: List[Dict[str, Any]] = []

    for i in range(2 ** k):
        # Most significant bit first so the label reads in condition order.
        bits = [(i >> (k - 1 - pos)) & 1 for pos in range(k)]
        label = "".join(str(b) for b in bits)

        memberships = []
        for case in range(n):
            parts = []
            for pos, cond in enumerate(conditions):
                v = float(data_matrix[cond][case])
                parts.append(v if bits[pos] == 1 else 1.0 - v)
            memberships.append(_fuzzy_and(parts))

        stats = consistency_coverage(memberships, outcome)
        n_cases = sum(1 for m in memberships if m > 0.5)
        rows.append(
            {
                "config_id": label,
                "conditions": dict(zip(conditions, bits)),
                "expression": " * ".join(
                    c if b else f"~{c}" for c, b in zip(conditions, bits)
                ),
                "n_cases": n_cases,
                "raw_consistency": stats["consistency"],
                "pri": stats["pri"],
                "raw_coverage": stats["coverage"],
                "sufficient": bool(
                    stats["consistency"] >= consistency_cutoff and n_cases >= frequency_cutoff
                ),
                "memberships": [round(m, 4) for m in memberships],
            }
        )

    sufficient = [r for r in rows if r["sufficient"]]

    # Solution-level statistics: union of the surviving configurations.
    if sufficient:
        union = [
            max(r["memberships"][case] for r in sufficient) for case in range(n)
        ]
        sol = consistency_coverage(union, outcome)
    else:
        sol = {"consistency": 0.0, "coverage": 0.0, "pri": 0.0}

    necessity_results = {}
    for cond in conditions:
        col = [float(v) for v in data_matrix[cond]]
        necessity_results[cond] = necessity(col, outcome)
        necessity_results[f"~{cond}"] = necessity([1.0 - v for v in col], outcome)

    return {
        "conditions_analyzed": conditions,
        "outcome": outcome_key,
        "n_cases": n,
        "consistency_cutoff": consistency_cutoff,
        "frequency_cutoff": frequency_cutoff,
        "configurations_total": len(rows),
        "sufficient_configurations": [
            {kk: vv for kk, vv in r.items() if kk != "memberships"} for r in sufficient
        ],
        "all_configurations": [
            {kk: vv for kk, vv in r.items() if kk != "memberships"} for r in rows
        ],
        "solution_consistency": sol["consistency"],
        "solution_coverage": sol["coverage"],
        "necessity": necessity_results,
        "note": (
            "Necessity consistency at or above 0.90 with coverage at or above 0.60 "
            "is the conventional bar for calling a condition necessary. Nothing here "
            "is minimised by Quine-McCluskey yet; these are the raw sufficient terms."
        ),
    }


def minimise(sufficient: List[Dict[str, Any]], conditions: List[str]) -> Dict[str, Any]:
    """One pass of Quine-McCluskey style absorption over the sufficient terms.

    Two configurations differing in exactly one condition collapse into a term
    without it. A single pass is honest about what it is: this is not a full
    prime-implicant reduction, and it does not use counterfactual simplifying
    assumptions, so the result is the conservative solution.
    """
    terms = [r["config_id"] for r in sufficient]
    if not terms:
        return {"solution_type": "conservative", "terms": [], "reduced": False}

    current = set(terms)
    reduced_any = False
    changed = True
    while changed:
        changed = False
        nxt = set()
        consumed = set()
        items = sorted(current)
        for a in items:
            for b in items:
                if a >= b:
                    continue
                diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
                if len(diff) == 1:
                    merged = a[: diff[0]] + "-" + a[diff[0] + 1 :]
                    nxt.add(merged)
                    consumed.add(a)
                    consumed.add(b)
                    changed = True
                    reduced_any = True
        current = (current - consumed) | nxt

    def expr(term: str) -> str:
        parts = []
        for cond, ch in zip(conditions, term):
            if ch == "1":
                parts.append(cond)
            elif ch == "0":
                parts.append(f"~{cond}")
        return " * ".join(parts) if parts else "(tautology)"

    return {
        "solution_type": "conservative",
        "terms": sorted(current),
        "expressions": [expr(t) for t in sorted(current)],
        "reduced": reduced_any,
        "caveat": (
            "Conservative solution: no counterfactuals on logical remainders. "
            "Parsimonious and intermediate solutions require remainder treatment, "
            "which is a substantive theoretical choice and not an automatic step."
        ),
    }


def _term_expression(term: str, conditions: Sequence[str]) -> str:
    parts = []
    for cond, ch in zip(conditions, term):
        if ch == "1":
            parts.append(cond)
        elif ch == "0":
            parts.append(f"~{cond}")
    return " * ".join(parts) if parts else "(tautology)"


def _term_membership(term: str, case: int, data_matrix, conditions: Sequence[str]) -> float:
    parts = []
    for pos, cond in enumerate(conditions):
        ch = term[pos]
        if ch == "-":
            continue
        v = float(data_matrix[cond][case])
        parts.append(v if ch == "1" else 1.0 - v)
    return _fuzzy_and(parts) if parts else 1.0


def _prime_implicants(on_set: Sequence[str], dc_set: Sequence[str]) -> List[str]:
    """Quine-McCluskey prime implicants over the ON set plus don't-cares.

    Don't-cares are the logical remainders. They may be absorbed to simplify a
    term but are never required to be covered, which is exactly what a
    counterfactual simplifying assumption is.
    """
    current = set(on_set) | set(dc_set)
    if not current:
        return []
    primes: set = set()
    while current:
        nxt: set = set()
        consumed: set = set()
        items = sorted(current)
        for i, a in enumerate(items):
            for b in items[i + 1:]:
                diff = [p for p, (x, y) in enumerate(zip(a, b)) if x != y]
                if len(diff) == 1 and a[diff[0]] != "-" and b[diff[0]] != "-":
                    nxt.add(a[: diff[0]] + "-" + a[diff[0] + 1:])
                    consumed.add(a)
                    consumed.add(b)
        primes |= (current - consumed)
        current = nxt
    return sorted(primes)


def _covers(prime: str, minterm: str) -> bool:
    return all(p == "-" or p == m for p, m in zip(prime, minterm))


def _cover_on_set(primes: Sequence[str], on_set: Sequence[str]) -> List[str]:
    """Greedy cover of the ON set. Essential primes first, then largest gain.

    Greedy rather than exact: a minimum-cover search is NP-hard and the honest
    trade is a possibly non-minimal term list, never an incorrect one. Every
    term returned is a genuine prime implicant and the ON set is fully covered.
    """
    remaining = set(on_set)
    chosen: List[str] = []

    for m in list(remaining):
        covering = [p for p in primes if _covers(p, m)]
        if len(covering) == 1 and covering[0] not in chosen:
            chosen.append(covering[0])
    remaining -= {m for m in remaining if any(_covers(p, m) for p in chosen)}

    while remaining:
        best = max(primes, key=lambda p: sum(1 for m in remaining if _covers(p, m)))
        gain = sum(1 for m in remaining if _covers(best, m))
        if gain == 0:
            break
        chosen.append(best)
        remaining -= {m for m in remaining if _covers(best, m)}
    return sorted(set(chosen))


def solution_suite(
    truth_table_result: Dict[str, Any],
    data_matrix: Dict[str, Sequence[float]],
    outcome_key: str,
    directional_expectations: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Complex, intermediate and parsimonious solutions, with the ordering check.

    The three differ only in which logical remainders they are allowed to use:

    * **complex** uses none, so it is the most specific and covers least.
    * **intermediate** uses only remainders that agree with the directional
      expectations, which are a theoretical input and must be declared.
    * **parsimonious** uses any remainder, so it is the most general and covers
      most.

    Because each solution is a set-theoretic superset of the one below it,
    coverage is monotonic: `parsimonious >= intermediate >= complex`. The check
    is asserted rather than trusted. A violation is a reporting error, and the
    v6.6 chapter contains one: parsimonious 0.76 reported against intermediate
    0.920, which no correct pair of solutions can produce.
    """
    conditions = list(truth_table_result["conditions_analyzed"])
    n = truth_table_result["n_cases"]
    outcome = [float(v) for v in data_matrix[outcome_key]]
    expectations = directional_expectations or {}

    all_rows = truth_table_result["all_configurations"]
    on_set = [r["config_id"] for r in all_rows if r["sufficient"]]
    remainders = [r["config_id"] for r in all_rows if r["n_cases"] < truth_table_result["frequency_cutoff"]]

    # Intermediate: keep only remainders that do not contradict theory. A
    # remainder contradicts an expectation when it sets a condition against the
    # direction that condition is expected to take.
    def agrees(term: str) -> bool:
        for pos, cond in enumerate(conditions):
            want = expectations.get(cond)
            if want is None:
                continue
            if int(term[pos]) != want:
                return False
        return True

    permitted = [t for t in remainders if agrees(t)] if expectations else []

    def build(dc: Sequence[str], label: str) -> Dict[str, Any]:  # noqa: C901
        if not on_set:
            return {
                "solution_type": label, "terms": [], "expressions": [],
                "consistency": 0.0, "coverage": 0.0, "remainders_used": 0,
            }
        primes = _prime_implicants(on_set, dc)
        terms = _cover_on_set(primes, on_set)
        union = [
            max((_term_membership(t, c, data_matrix, conditions) for t in terms), default=0.0)
            for c in range(n)
        ]
        stats = consistency_coverage(union, outcome)
        return {
            "solution_type": label,
            "terms": terms,
            "expressions": [_term_expression(t, conditions) for t in terms],
            "per_term": [
                {
                    "term": t,
                    "expression": _term_expression(t, conditions),
                    **consistency_coverage(
                        [_term_membership(t, c, data_matrix, conditions) for c in range(n)],
                        outcome,
                    ),
                }
                for t in terms
            ],
            "consistency": stats["consistency"],
            "coverage": stats["coverage"],
            "pri": stats["pri"],
            "remainders_used": len(dc),
        }

    complex_sol = build([], "complex")
    parsimonious = build(remainders, "parsimonious")

    # The intermediate solution is only meaningful against declared directional
    # expectations. Defaulting them, for instance to "every condition present",
    # would manufacture a theoretical claim and publish it as a computed result.
    # Absent a declaration this returns the refusal rather than a number.
    if expectations:
        intermediate = build(permitted, "intermediate")
    else:
        intermediate = {
            "solution_type": "intermediate",
            "produced": False,
            "reason": (
                "No directional expectations declared. An intermediate solution is the "
                "complex solution plus the logical remainders that theory says are "
                "plausible, so it cannot be computed without that theory. Declare "
                "directional_expectations per condition to produce it."
            ),
            "coverage": None,
            "consistency": None,
        }

    cov_p = parsimonious["coverage"]
    cov_i = intermediate.get("coverage")
    cov_c = complex_sol["coverage"]

    if cov_i is None:
        holds = cov_p + EPS >= cov_c
        assertion = "coverage(parsimonious) >= coverage(complex)"
        note = (
            "Two-term check only: no intermediate solution was produced, because no "
            "directional expectations were declared."
            if holds else
            f"VIOLATED: parsimonious {cov_p} below complex {cov_c}."
        )
    else:
        holds = (cov_p + EPS >= cov_i) and (cov_i + EPS >= cov_c)
        assertion = "coverage(parsimonious) >= coverage(intermediate) >= coverage(complex)"
        note = (
            "Holds by construction: each solution is a superset of the one below it. "
            "A violation means the three were not produced from one truth table, or "
            "were transcribed from different runs."
            if holds else
            f"VIOLATED: {cov_p} / {cov_i} / {cov_c}. These cannot come from one truth table."
        )

    return {
        "complex": complex_sol,
        "intermediate": intermediate,
        "parsimonious": parsimonious,
        "directional_expectations": expectations or None,
        "coverage_ordering": {
            "parsimonious": cov_p,
            "intermediate": cov_i,
            "complex": cov_c,
            "assertion": assertion,
            "holds": holds,
            "note": note,
        },
    }


def assert_coverage_ordering(suite: Dict[str, Any]) -> None:
    """Raise if the monotonicity is broken. For use as a gate, not a report."""
    order = suite["coverage_ordering"]
    if not order["holds"]:
        raise ValueError(
            "fsQCA coverage ordering violated: parsimonious "
            f"{order['parsimonious']}, intermediate {order['intermediate']}, "
            f"complex {order['complex']}. Coverage cannot decrease as remainders are "
            "added, so at least one of the three is misreported."
        )
