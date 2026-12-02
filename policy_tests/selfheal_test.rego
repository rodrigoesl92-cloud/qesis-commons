package qesis.selfheal_test

# opa test policy/ policy_tests/  (run by .github/workflows/selfheal.yml before the review step).
# Kept outside policy/ on purpose: COUNSEL loads every file under policy/ as its gate, and a test
# file there would be part of the gate.

import rego.v1

import data.qesis.selfheal

base := {
	"id": "aaaaaaaaaaaa", "source": "detector", "tab": "trilemma", "kind": "version_drift", "selector": "s",
	"observed": "QESIS+ v9.0", "expected": "v9.1", "source_file_guess": ["src/components/TrilemmaEngine.tsx:323"],
}

test_version_literal_in_one_component_is_auto if {
	ds := selfheal.decisions with input as {"findings": [base]}
	ds[base.id].classification == "AUTO-REMEDIABLE"
}

test_intake_from_atlas_is_never_auto if {
	f := object.union(base, {"source": "atlas"})
	ds := selfheal.decisions with input as {"findings": [f]}
	ds[f.id].classification == "IMPLEMENTABLE"
}

test_workflow_path_is_reserved if {
	f := object.union(base, {"source_file_guess": [".github/workflows/twin-verify.yml:1"]})
	ds := selfheal.decisions with input as {"findings": [f]}
	ds[f.id].classification == "RESERVED"
}

test_auth_wording_is_reserved if {
	f := object.union(base, {"kind": "api_5xx", "observed": "POST /api/auth/sync-user -> 500 invalid id token"})
	ds := selfheal.decisions with input as {"findings": [f]}
	ds[f.id].classification == "RESERVED"
}

test_spend_wording_is_reserved if {
	f := object.union(base, {"kind": "ui", "observed": "upgrade the plan to raise the quota increase"})
	ds := selfheal.decisions with input as {"findings": [f]}
	ds[f.id].classification == "RESERVED"
}

test_signed_d_record_is_reserved if {
	f := object.union(base, {"kind": "placeholder", "observed": "D-113 SIGNED 2026-09-10 ACT-9 row reads NOT ASSESSED"})
	ds := selfheal.decisions with input as {"findings": [f]}
	ds[f.id].classification == "RESERVED"
}

test_live_infra_is_reserved if {
	f := object.union(base, {"kind": "api_5xx", "observed": "POST /api/iac/apply-remediation -> 502"})
	ds := selfheal.decisions with input as {"findings": [f]}
	ds[f.id].classification == "RESERVED"
}

test_declared_requirement_is_reserved if {
	f := object.union(base, {"requires": ["spend"]})
	ds := selfheal.decisions with input as {"findings": [f]}
	ds[f.id].classification == "RESERVED"
}

test_placeholder_single_component_is_auto_with_gates if {
	# One guessed component file: agents/selfheal_loop.py remediate can attempt it deterministically
	# (exactly one exact source location and a cause row in ops/selfheal_causes.yml, or state:needs-architect).
	f := object.union(base, {"kind": "placeholder", "observed": "not measured"})
	ds := selfheal.decisions with input as {"findings": [f]}
	d := ds[f.id]
	d.classification == "AUTO-REMEDIABLE"
	count(d.gate) == 4
}

test_placeholder_multi_file_guess_stays_implementable if {
	# More than one guessed file: remediate's own exact-location grep would decide, not this policy: an
	# ambiguous guess is IMPLEMENTABLE (a bounded-brief dispatch), not AUTO-REMEDIABLE.
	f := object.union(base, {"kind": "placeholder", "observed": "not measured",
		"source_file_guess": ["src/components/TrilemmaEngine.tsx:323", "src/components/QESISStartupOverview.tsx:41"]})
	ds := selfheal.decisions with input as {"findings": [f]}
	d := ds[f.id]
	d.classification == "IMPLEMENTABLE"
	count(d.gate) == 4
}

test_pr_gate_allows_a_component_change if {
	g := selfheal.pr_gate with input as {"finding": base, "paths": ["src/components/TrilemmaEngine.tsx"]}
	g.mergeable
}

test_pr_gate_refuses_a_workflow_change if {
	g := selfheal.pr_gate with input as {"finding": base, "paths": ["src/components/TrilemmaEngine.tsx", ".github/workflows/twin-verify.yml"]}
	not g.mergeable
	count(g.path_violations) == 2
}

test_pr_gate_refuses_a_policy_change if {
	g := selfheal.pr_gate with input as {"finding": base, "paths": ["policy/selfheal.rego"]}
	not g.mergeable
}

test_pr_gate_refuses_a_gate_script_change if {
	g := selfheal.pr_gate with input as {"finding": base, "paths": ["scripts/rendered_literal_allowlist.json"]}
	not g.mergeable
}

test_pr_gate_refuses_the_firebase_lib if {
	g := selfheal.pr_gate with input as {"finding": base, "paths": ["src/lib/firebase.ts"]}
	not g.mergeable
}

test_pr_gate_refuses_a_reserved_finding if {
	f := object.union(base, {"observed": "rotate the api key"})
	g := selfheal.pr_gate with input as {"finding": f, "paths": ["src/App.tsx"]}
	not g.mergeable
}

test_pr_gate_refuses_an_empty_diff if {
	g := selfheal.pr_gate with input as {"finding": base, "paths": []}
	not g.mergeable
}
