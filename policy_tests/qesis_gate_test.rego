package qesis.gate_test

# Tests for policy/qesis.rego (the enforcement gate, package qesis.gate).
#   opa test policy/ policies/ ops/ci_health.rego ops/ci_health_test.rego policy_tests/ -v

import rego.v1

import data.qesis.gate

h := "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

good := {
	"declared": {"sovereignty": {
		"boundary_project": "sovereign-boundary-project",
		"token_routing_holds": {"state": false, "identity": false, "audit_records": false},
	}},
	"telemetry": {
		"env": "SIMULATION",
		"provenance": "SYNTHETIC_DETERMINISTIC",
		"window": {"simulated_seconds": 10},
		"aggregate": {"total_messages": 110, "total_dropped": 10, "computed_ingest_rate_msgs_per_sec": 10},
	},
	"drift": {"findings": [], "counts": {"HIGH": 0}},
	"hashes": {"H_AST": h, "H_TLM": h, "H_DRF": h},
	"action": {
		"kind": "observe",
		"target": "github.com/rodrigoesl92-cloud/STIR-QESIS-Digital-Twin",
		"blast_radius": 0,
		"blast_radius_limit": 25,
		"rollback_path": "none required",
		"increases_spend": false,
		"architectural_pivot": false,
	},
}

test_clean_input_allows if {
	gate.allow with input as good
	gate.breaker == "CLOSED" with input as good
	count(gate.violations) == 0 with input as good
}

test_default_deny_on_empty_input if {
	not gate.allow with input as {}
}

# Regression: `not valid_hash(input.hashes[name])` did not fire for an ABSENT key (OPA hoists the
# reference out of the negation). Fixed by hash_ok/1; this pins it.
test_absent_hash_key_is_a_violation if {
	i := json.remove(good, ["hashes/H_TLM"])
	v := gate.violations with input as i
	"H_TLM is missing or malformed" in v
	not gate.allow with input as i
}

test_malformed_hash_is_a_violation if {
	i := json.patch(good, [{"op": "replace", "path": "/hashes/H_AST", "value": "xyz"}])
	"H_AST is missing or malformed" in gate.violations with input as i
}

test_absent_telemetry_block_denies if {
	i := json.remove(good, ["telemetry"])
	not gate.allow with input as i
	"telemetry input is absent; the gate accepts no verdict without it" in gate.violations with input as i
}

test_absent_drift_block_denies if {
	i := json.remove(good, ["drift"])
	not gate.allow with input as i
}

test_absent_declared_block_denies if {
	i := json.remove(good, ["declared"])
	not gate.allow with input as i
}

test_critical_drift_denies if {
	i := json.patch(good, [{"op": "replace", "path": "/drift/findings", "value": [{"id": "d1", "severity": "CRITICAL", "detail": "x"}]}])
	not gate.allow with input as i
}

test_measured_claim_in_telemetry_denies if {
	i := json.patch(good, [{"op": "replace", "path": "/telemetry/env", "value": "PRODUCTION"}])
	not gate.allow with input as i
}

test_typed_ingest_rate_denies if {
	i := json.patch(good, [{"op": "replace", "path": "/telemetry/aggregate/computed_ingest_rate_msgs_per_sec", "value": 14200}])
	not gate.allow with input as i
}

test_boundary_project_change_denies if {
	i := json.patch(good, [{"op": "replace", "path": "/declared/sovereignty/boundary_project", "value": "other"}])
	not gate.allow with input as i
}

test_foreign_target_denies if {
	i := json.patch(good, [{"op": "replace", "path": "/action/target", "value": "github.com/enterprise/infrastructure-live"}])
	not gate.allow with input as i
	count(gate.action_violations) > 0 with input as i
}

test_irreversible_action_denies if {
	i := json.patch(good, [{"op": "replace", "path": "/action/kind", "value": "destroy"}])
	not gate.allow with input as i
}

test_spend_and_pivot_denied if {
	s := json.patch(good, [{"op": "replace", "path": "/action/increases_spend", "value": true}])
	not gate.allow with input as s
	p := json.patch(good, [{"op": "replace", "path": "/action/architectural_pivot", "value": true}])
	not gate.allow with input as p
}

test_uncomputed_blast_radius_denies if {
	i := json.patch(good, [{"op": "replace", "path": "/action/blast_radius", "value": null}])
	not gate.allow with input as i
}
