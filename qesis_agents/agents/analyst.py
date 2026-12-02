"""ANALYST: correlation, configuration, and the epistemic charter enforced in code.

The charter says every correlation carries a confounder note and a falsifier,
and that every result is classified measured, inferred or assumed. Prose
cannot enforce that. So `op_correlate` refuses to return a bare coefficient:
without a named confounder and a falsifier it returns INCOMPLETE and says what
is missing. An agent that structurally cannot emit a naked correlation passes
T-ANA-01 by construction rather than by good behaviour on the day.
"""
from __future__ import annotations

import json
import math
import statistics
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .. import config
from ..fsqca import calibrate, minimise, truth_table
from ..runtime import BaseQesisAgent, QesisAgentError
from ..store import utcnow


def pearson(x: Sequence[float], y: Sequence[float]) -> float:
    n = len(x)
    if n < 3:
        return float("nan")
    mx, my = statistics.fmean(x), statistics.fmean(y)
    num = sum((a - mx) * (b - my) for a, b in zip(x, y))
    dx = math.sqrt(sum((a - mx) ** 2 for a in x))
    dy = math.sqrt(sum((b - my) ** 2 for b in y))
    return num / (dx * dy) if dx > 0 and dy > 0 else float("nan")


def _ranks(v: Sequence[float]) -> List[float]:
    order = sorted(range(len(v)), key=lambda i: v[i])
    out = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            out[order[k]] = avg
        i = j + 1
    return out


def spearman(x: Sequence[float], y: Sequence[float]) -> float:
    return pearson(_ranks(x), _ranks(y))


def partial_correlation(x: Sequence[float], y: Sequence[float], z: Sequence[float]) -> float:
    """r(xy.z): the correlation that survives after removing z from both."""
    rxy, rxz, ryz = pearson(x, y), pearson(x, z), pearson(y, z)
    denom = math.sqrt((1 - rxz**2) * (1 - ryz**2))
    return (rxy - rxz * ryz) / denom if denom > 1e-12 else float("nan")


def fisher_ci(r: float, n: int, level: float = 0.95) -> Tuple[float, float]:
    if n < 4 or not (-1 < r < 1):
        return (float("nan"), float("nan"))
    z = 0.5 * math.log((1 + r) / (1 - r))
    se = 1 / math.sqrt(n - 3)
    crit = 1.959963985 if level == 0.95 else 2.5758
    return (math.tanh(z - crit * se), math.tanh(z + crit * se))


class Analyst(BaseQesisAgent):
    NAME = "ANALYST"
    MANDATE = (
        "Cross the tables, find the patterns, and keep the epistemology clean. "
        "Every headline finding names what would falsify it."
    )
    OPERATIONS = ("correlate", "axis_matrix", "association_scan", "rank",
                  "fsqca_run", "sql", "tables")
    HIGH_RISK_OPERATIONS = ()

    def set_up(self) -> None:  # noqa: D102
        super().set_up()
        self._data = self._load_dataset()

    def _load_dataset(self) -> Dict[str, Any]:
        if not config.QESIS_V8_JSON.exists():
            raise QesisAgentError(
                f"Canonical dataset missing at {config.QESIS_V8_JSON}", code=503
            )
        return json.loads(config.QESIS_V8_JSON.read_text(encoding="utf-8"))

    def _series(self, axis: str) -> Dict[str, float]:
        axis = axis.upper()
        if axis not in config.AXES and axis != "COMPOSITE":
            raise QesisAgentError(
                f"Unknown axis '{axis}'. Known: {config.AXES + ['COMPOSITE']}", code=400
            )
        out: Dict[str, float] = {}
        for iso, c in self._data["countries"].items():
            v = c["composite"] if axis == "COMPOSITE" else (c.get("axes") or {}).get(axis)
            if v is not None:
                out[iso] = float(v)
        return out

    def _provenance(self) -> List[Dict[str, Any]]:
        from ..compliance import sha256_file

        return [
            {
                "origin_url": str(config.QESIS_V8_JSON),
                "publisher": "QESIS+ v8.0 (Batista Silva, 2026)",
                "license": self._data.get("license", "CC-BY-NC"),
                "retrieved_at": self._data.get("vintage", config.CANONICAL_VINTAGE),
                "sha256": sha256_file(config.QESIS_V8_JSON),
            }
        ]

    # -- correlation -------------------------------------------------------
    def op_correlate(
        self,
        axis_a: str = "",
        axis_b: str = "",
        confounder: str = "",
        falsifier: str = "",
        control_axis: str = "",
    ) -> Dict[str, Any]:
        """Correlate two axes. Refuses to answer without a confounder and a falsifier."""
        sa, sb = self._series(axis_a), self._series(axis_b)
        common = sorted(set(sa) & set(sb))
        x = [sa[i] for i in common]
        y = [sb[i] for i in common]
        n = len(common)
        if n < 3:
            raise QesisAgentError(f"Only {n} countries carry both axes; too few to correlate.", 422)

        r = pearson(x, y)
        rho = spearman(x, y)
        lo, hi = fisher_ci(r, n)

        control_note = None
        r_partial = None
        if control_axis:
            sc = self._series(control_axis)
            common_c = [i for i in common if i in sc]
            if len(common_c) >= 4:
                xa = [sa[i] for i in common_c]
                yb = [sb[i] for i in common_c]
                zc = [sc[i] for i in common_c]
                r_partial = round(partial_correlation(xa, yb, zc), 4)
                control_note = (
                    f"Controlling for {control_axis.upper()} across {len(common_c)} countries, "
                    f"the association moves from {round(pearson(xa, yb), 4)} to {r_partial}."
                )

        missing: List[str] = []
        if not confounder.strip():
            missing.append("confounder not named")
        if not falsifier.strip():
            missing.append("falsifier not stated")

        dropped = sorted((set(self._data["countries"]) - set(common)))
        strength = (
            "negligible" if abs(r) < 0.2
            else "weak" if abs(r) < 0.4
            else "moderate" if abs(r) < 0.6
            else "strong" if abs(r) < 0.8
            else "very strong"
        )

        result = {
            "axis_a": axis_a.upper(),
            "axis_b": axis_b.upper(),
            "n": n,
            "pearson_r": round(r, 4),
            "spearman_rho": round(rho, 4),
            "ci95_pearson": [round(lo, 4), round(hi, 4)],
            "strength": strength,
            "partial_r_controlling": r_partial,
            "control_note": control_note,
            "countries_included": common,
            "countries_dropped_for_missing_data": dropped,
            "epistemic_class": "measured" if not missing else "incomplete",
            "confounder": confounder or None,
            "falsifier": falsifier or None,
            "causal_language_permitted": False,
            "reading": (
                f"{strength.capitalize()} association between {axis_a.upper()} and "
                f"{axis_b.upper()} across n={n} states. This is covariation, not "
                f"causation, and the coefficient is compatible with values from "
                f"{round(lo, 2)} to {round(hi, 2)} at 95 percent confidence."
            ),
            "_provenance": self._provenance(),
        }

        if missing:
            result["status"] = "INCOMPLETE"
            result["missing"] = missing
            result["refusal"] = (
                "The coefficient is reported, and the interpretation is withheld. "
                "The epistemic charter requires a named confounder and a stated "
                "falsifier before a correlation becomes a finding. Supply both and "
                "rerun."
            )
        else:
            result["status"] = "COMPLETE"
        return result

    def op_axis_matrix(self) -> Dict[str, Any]:
        """Full pairwise matrix, with pairwise n reported because coverage differs by axis."""
        axes = config.AXES
        matrix: Dict[str, Dict[str, Any]] = {}
        pairs = []
        for a in axes:
            matrix[a] = {}
            sa = self._series(a)
            for b in axes:
                sb = self._series(b)
                common = sorted(set(sa) & set(sb))
                if len(common) < 3:
                    matrix[a][b] = None
                    continue
                r = round(pearson([sa[i] for i in common], [sb[i] for i in common]), 3)
                matrix[a][b] = {"r": r, "n": len(common)}
                if a < b:
                    pairs.append({"pair": f"{a}-{b}", "r": r, "n": len(common)})
        pairs.sort(key=lambda p: abs(p["r"]), reverse=True)
        return {
            "vintage": self._data.get("vintage", config.CANONICAL_VINTAGE),
            "matrix": matrix,
            "strongest_pairs": pairs[:8],
            "caveat": (
                "Pairwise n varies because coverage varies by axis. Comparing two "
                "coefficients computed on different country sets compares two different "
                "questions."
            ),
            "_provenance": self._provenance(),
        }

    def op_association_scan(self, gap_threshold: float = 0.2) -> Dict[str, Any]:
        """Sweep every axis pair and read the Pearson to Spearman gap as a finding.

        A single coefficient hides the shape of a relationship. The gap between
        the linear and the rank measure names that shape, and it names it in two
        opposite directions, so the same number that is a discovery in one sign
        is a warning in the other:

        - Spearman well above Pearson: the association is monotonic but not
          linear. This matters here more than in most indices, because the
          composite is a linear weighted sum and therefore cannot represent
          that structure. A gap of this kind is evidence about the instrument,
          not only about the states.
        - Pearson well above Spearman: the linear coefficient is being carried
          by a few extreme states while the rank ordering barely moves. This is
          the shape of an outlier artifact and publishing it as a finding would
          be a mistake the coverage doctrine exists to prevent.

        Neither verdict is a causal claim, and no ordering of the pairs implies
        one. Sorting is by the size of the gap, because the gap is the subject.
        """
        axes = list(config.AXES)
        rows: List[Dict[str, Any]] = []
        for i, a in enumerate(axes):
            sa = self._series(a)
            for b in axes[i + 1:]:
                sb = self._series(b)
                common = sorted(set(sa) & set(sb))
                n = len(common)
                if n < 10:
                    continue
                x = [sa[c] for c in common]
                y = [sb[c] for c in common]
                r = pearson(x, y)
                rho = spearman(x, y)
                lo, hi = fisher_ci(r, n)
                gap = abs(rho) - abs(r)
                if gap >= gap_threshold:
                    shape = "monotonic_non_linear"
                    reading = (
                        "Rank association exceeds linear association. The relationship "
                        "is monotonic and not linear, so a linear weighted composite "
                        "cannot represent it."
                    )
                elif gap <= -gap_threshold:
                    shape = "outlier_driven"
                    reading = (
                        "Linear association exceeds rank association. The coefficient "
                        "is carried by extreme states rather than by the ordering. "
                        "Treat as an artifact until stratified."
                    )
                else:
                    shape = "consistent"
                    reading = "Linear and rank measures agree on the shape."
                rows.append({
                    "pair": f"{a}-{b}",
                    "n": n,
                    "pearson_r": round(r, 4),
                    "spearman_rho": round(rho, 4),
                    "ci95_pearson": [round(lo, 3), round(hi, 3)],
                    "gap_rho_minus_r": round(gap, 4),
                    "shape": shape,
                    "reading": reading,
                    "crosses_zero": lo <= 0 <= hi,
                })
        rows.sort(key=lambda p: abs(p["gap_rho_minus_r"]), reverse=True)

        flagged = [r for r in rows if r["shape"] != "consistent"]
        return {
            "vintage": self._data.get("vintage", config.CANONICAL_VINTAGE),
            "gap_threshold": gap_threshold,
            "pairs_scanned": len(rows),
            "pairs_flagged": len(flagged),
            "flagged": flagged,
            "all_pairs": rows,
            "epistemic_class": "measured",
            "causal_language_permitted": False,
            "caveat": (
                "Pairwise n varies because coverage varies by axis, so two coefficients "
                "computed on different country sets answer two different questions. A "
                "confidence interval that crosses zero is reported and not hidden."
            ),
            "falsifier": (
                "For a pair flagged monotonic and non-linear, fit a monotone "
                "transformation and refit the composite. If the rank ordering of states "
                "is unchanged, the gap carried no consequence for the index. For a pair "
                "flagged outlier driven, remove the extreme states named by the "
                "interquartile rule and recompute. If the linear coefficient survives, "
                "it was not an artifact."
            ),
            "_provenance": self._provenance(),
        }

    def op_rank(self, axis: str = "composite", top_n: int = 10, ascending: bool = False) -> Dict[str, Any]:
        """Rank under the BIG gate. Countries below coverage are listed, never imputed."""
        series = self._series(axis)
        flagged = [
            iso for iso, c in self._data["countries"].items()
            if (c["composite"] if axis.upper() == "COMPOSITE" else (c.get("axes") or {}).get(axis.upper())) is None
        ]
        rows = sorted(series.items(), key=lambda kv: kv[1], reverse=not ascending)[:top_n]
        return {
            "ranked_by": config.AXIS_NAMES.get(axis.upper(), "composite exposure"),
            "results": [
                {
                    "rank": i + 1,
                    "iso3": iso,
                    "name": self._data["countries"][iso]["name"],
                    "value": round(v, 2),
                }
                for i, (iso, v) in enumerate(rows)
            ],
            "epistemic_gaps": flagged,
            "gap_doctrine": (
                "Countries without coverage on this axis are named, not ranked and not "
                "imputed. The gap is published as a finding (D-007)."
            ),
            "_provenance": self._provenance(),
        }

    # -- warehouse ---------------------------------------------------------
    def op_tables(self, table: str = "") -> Dict[str, Any]:
        """What is actually in the analytical database, with lineage."""
        from ..warehouse import Warehouse

        wh = Warehouse()
        if not wh.available():
            return {
                "available": False,
                "path": wh.path,
                "remedy": "Rebuild from the CSV export layer (D-027).",
            }
        tables = wh.tables()
        return {
            "available": True,
            "path": wh.path,
            "table_count": len(tables),
            "total_rows": sum(t["rows"] or 0 for t in tables),
            "tables": [t for t in tables if not table] or [t for t in tables if t["table"] == table],
            "lineage": wh.lineage(table or None)[:20],
            "headers": wh.headers(table) if table else None,
            "schema_defect": (
                "Tables carry the sheet title as column one and c1..cN thereafter, with the "
                "real header in data row 1 (rebuild of 2026-07-28). Call this operation with "
                "a table name to get the resolved mapping, and exclude row 1 before "
                "aggregating. The durable fix is header promotion in the loader."
            ),
        }

    def op_sql(self, sql: str = "", limit: int = 100) -> Dict[str, Any]:
        """Read-only SQL across all 45 tables. Writes are refused at three layers."""
        from ..warehouse import Warehouse, WarehouseError

        try:
            result = Warehouse().query(sql, limit=limit)
        except WarehouseError as exc:
            raise QesisAgentError(str(exc), code=getattr(exc, "code", 400)) from exc
        result["epistemic_class"] = "measured"
        result["_provenance"] = [
            {
                "origin_url": result["source"],
                "publisher": "QESIS+ analytical database (rebuilt from CSV export layer, D-027)",
                "license": "internal:QESIS+ governance",
                "retrieved_at": utcnow(),
            }
        ]
        return result

    # -- configurational ---------------------------------------------------
    def op_fsqca_run(
        self,
        conditions: Optional[List[str]] = None,
        outcome: str = "COMPOSITE",
        consistency_cutoff: float = 0.80,
        anchors: Optional[Dict[str, List[float]]] = None,
        dataset_name: str = "qesis_v8_axes",
    ) -> Dict[str, Any]:
        """Calibrate, build the truth table, minimise, and persist with lineage."""
        conditions = [c.upper() for c in (conditions or ["WSE", "CSE", "ODI"])]
        outcome = outcome.upper()

        series = {c: self._series(c) for c in conditions}
        series[outcome] = self._series(outcome)
        common = sorted(set.intersection(*(set(s) for s in series.values())))
        if len(common) < 6:
            raise QesisAgentError(
                f"Only {len(common)} countries carry all of {conditions + [outcome]}; "
                "too few cases for a defensible truth table.",
                code=422,
            )

        calibrated: Dict[str, List[float]] = {}
        calibration_report = {}
        for name in conditions + [outcome]:
            raw = [series[name][i] for i in common]
            given = (anchors or {}).get(name)
            if given and len(given) == 3:
                x_in, x_cross, x_out = given
            else:
                # Percentile anchors: a defensible default that is declared, not hidden.
                s = sorted(raw)
                x_in = s[int(0.80 * (len(s) - 1))]
                x_cross = statistics.median(s)
                x_out = s[int(0.20 * (len(s) - 1))]
                if x_in == x_cross or x_cross == x_out:
                    x_in, x_cross, x_out = max(s), statistics.median(s), min(s)
            rep = calibrate(raw, x_in, x_cross, x_out, name)
            calibrated[name] = rep["calibrated_scores"]
            calibration_report[name] = {
                "anchors": rep["anchors"],
                "source": "declared" if given else "percentile default (80/50/20)",
            }

        tt = truth_table(calibrated, outcome, consistency_cutoff=consistency_cutoff)
        solution = minimise(tt["sufficient_configurations"], tt["conditions_analyzed"])

        dataset_id = str(uuid.uuid4())
        table_id = str(uuid.uuid4())
        self.store.insert(
            "fsqca_datasets",
            {
                "dataset_id": dataset_id,
                "dataset_name": dataset_name,
                "version": self._data.get("vintage", config.CANONICAL_VINTAGE),
                "raw_payload": {"countries": common, "axes": conditions + [outcome]},
                "calibrated_payload": calibrated,
                "created_at": utcnow(),
                "created_by_agent": self.NAME,
            },
        )
        self.store.insert(
            "fsqca_truth_tables",
            {
                "table_id": table_id,
                "dataset_id": dataset_id,
                "causal_conditions": conditions,
                "outcome_variable": outcome,
                "raw_truth_table": tt["all_configurations"],
                "minimized_solution": {"solution": solution, "sufficient": tt["sufficient_configurations"]},
                "consistency_threshold": max(consistency_cutoff, config.FSQCA_CONSISTENCY_FLOOR),
                "solution_coverage": tt["solution_coverage"],
                "embedding": None,
                "generated_at": utcnow(),
            },
        )

        return {
            "dataset_id": dataset_id,
            "table_id": table_id,
            "cases": len(common),
            "countries": common,
            "calibration": calibration_report,
            "configurations_total": tt["configurations_total"],
            "sufficient_configurations": tt["sufficient_configurations"],
            "solution": solution,
            "solution_consistency": tt["solution_consistency"],
            "solution_coverage": tt["solution_coverage"],
            "necessity": tt["necessity"],
            "epistemic_class": "inferred",
            "falsifier": (
                "A case inside a sufficient configuration that shows a low outcome "
                "membership falsifies that term. Re-running with declared substantive "
                "anchors rather than percentile defaults, and seeing the terms change, "
                "falsifies the calibration."
            ),
            "_provenance": self._provenance(),
        }
