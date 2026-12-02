package qesis.gate

# rego.v1 is required, not stylistic. It makes `if`, `contains` and `some x in xs` the
# language rather than optional future keywords, which means this policy has one meaning
# rather than a meaning that depends on the evaluator's flags. A gate whose semantics shift
# with the binary is not a gate.
import rego.v1

# The QESIS+ enforcement gate. This is the policy the COUNSEL agent evaluates with a real
# OPA binary; it is not documentation of an intention. Its verdict feeds H_POL and, through
# the RDL composite, the deterministic circuit breaker.
#
# Default deny. Under D-120 a null is not a pass, and under D-125 a missing or erroring
# policy engine is a FAIL. Default allow would convert a broken evaluation into permission,
# which is precisely the fault class this whole gate exists to make impossible.

default allow := false

default breaker := "OPEN"

# --------------------------------------------------------------------------------------
# Violations. Each rule states a condition that must not hold. A non-empty violation set
# denies, regardless of anything else in the input.
# --------------------------------------------------------------------------------------

violations contains msg if {
	some f in input.drift.findings
	f.severity == "CRITICAL"
	msg := sprintf("critical drift: %s (%s)", [f.id, f.detail])
}

violations contains msg if {
	input.drift.counts.HIGH > 0
	msg := sprintf("%d high-severity drift findings", [input.drift.counts.HIGH])
}

# The telemetry batch must declare itself a simulation. A batch that arrives without that
# label, or with a different one, is claiming to be measured data and must not pass.
violations contains msg if {
	input.telemetry.env != "SIMULATION"
	msg := sprintf("telemetry env is %v, not SIMULATION; this gate accepts no feed that claims to be measured", [input.telemetry.env])
}

violations contains msg if {
	input.telemetry.provenance != "SYNTHETIC_DETERMINISTIC"
	msg := "telemetry provenance label is missing or altered"
}

# The aggregate rate must be the derivation, never a typed value. Recomputed here, in the
# policy engine, independently of the harness that produced it. This is the specific check
# that would have caught 14200 msgs/s.
violations contains msg if {
	delivered := input.telemetry.aggregate.total_messages - input.telemetry.aggregate.total_dropped
	expected := delivered / input.telemetry.window.simulated_seconds
	actual := input.telemetry.aggregate.computed_ingest_rate_msgs_per_sec
	abs(expected - actual) > 0.01
	msg := sprintf("ingest rate %v is not the derivation of the node figures (expected %v); a literal has been typed into a computed field", [actual, expected])
}

# Every upstream hash must be present and well formed. A missing hash is the null that
# D-120 refuses to read as a pass.
violations contains msg if {
	some name in ["H_AST", "H_TLM", "H_DRF"]
	not hash_ok(name)
	msg := sprintf("%s is missing or malformed", [name])
}

# `not valid_hash(input.hashes[name])` does not do what it reads as: OPA hoists the reference out of
# the negation, so an ABSENT key makes the whole body undefined and the rule silently does not fire
# (only a present-but-malformed hash fired). The lookup has to live inside the function body.
hash_ok(name) if valid_hash(input.hashes[name])

# Absent evidence is not a pass (D-120). Without these two rules a document that omits the whole
# telemetry or drift block skips every telemetry and drift rule above, because each of them reads a
# field of that block and is undefined when the block is missing.
violations contains "declared-state input is absent; sovereignty cannot be checked without it" if {
	not input.declared
}

violations contains "telemetry input is absent; the gate accepts no verdict without it" if {
	not input.telemetry
}

violations contains "drift input is absent; the gate accepts no verdict without it" if {
	not input.drift
}

# Sovereignty. Nothing may place state outside the boundary project.
violations contains msg if {
	input.declared.sovereignty.boundary_project != "sovereign-boundary-project"
	msg := "the sovereign boundary project has been changed; that is a human-jurisdiction decision under D-124 and D-125"
}

violations contains msg if {
	input.declared.sovereignty.token_routing_holds.state == true
	msg := "the token-routing project is declared to hold state, which D-124 forbids"
}

violations contains msg if {
	input.declared.sovereignty.token_routing_holds.identity == true
	msg := "the token-routing project is declared to hold identity, which D-124 forbids"
}

violations contains msg if {
	input.declared.sovereignty.token_routing_holds.audit_records == true
	msg := "the token-routing project is declared to hold audit records, which D-124 forbids"
}

valid_hash(h) if {
	is_string(h)
	count(h) == 64
	regex.match("^[0-9a-f]{64}$", h)
}

# --------------------------------------------------------------------------------------
# Autonomous action authorisation, D-125 section 3.
#
# These rules decide whether a PROPOSED MUTATION may execute without a human. They are
# written so that every one of the five conditions must be positively established. Nothing
# is inferred from absence.
# --------------------------------------------------------------------------------------

# Condition 3: ownership. Targets are allowlisted, never inferred. F4's actual defect was
# acting against github.com/enterprise/infrastructure-live, which the operator does not own.
owned_targets := {
	"github.com/rodrigoesl92-cloud/STIR-QESIS-Digital-Twin",
	"github.com/rodrigoesl92-cloud/qesis-mcp",
	"gcp://sovereign-boundary-project",
}

# Condition 4: reversibility. Deletion of data or infrastructure stays outside the
# jurisdiction regardless of policy verdict, so it is denied by kind, not by score.
irreversible_kinds := {"delete", "destroy", "purge", "drop", "revoke", "detach-disk"}

action_violations contains msg if {
	not input.action.target in owned_targets
	msg := sprintf("target %v is not in the owned-target allowlist; ownership is never inferred", [input.action.target])
}

action_violations contains msg if {
	input.action.kind in irreversible_kinds
	msg := sprintf("action kind %v is irreversible and is outside the autonomous jurisdiction under D-125 section 3.4", [input.action.kind])
}

action_violations contains msg if {
	not is_number(input.action.blast_radius)
	msg := "blast radius was not computed; an action whose blast radius cannot be computed does not execute"
}

action_violations contains msg if {
	input.action.blast_radius > input.action.blast_radius_limit
	msg := sprintf("blast radius %v exceeds the limit %v", [input.action.blast_radius, input.action.blast_radius_limit])
}

action_violations contains msg if {
	not input.action.rollback_path
	msg := "no rollback path was recorded; reversibility must be established, not assumed"
}

action_violations contains msg if {
	input.action.increases_spend == true
	msg := "the action increases spend, which is reserved to human jurisdiction under D-125 section 2"
}

action_violations contains msg if {
	input.action.architectural_pivot == true
	msg := "the action is an architectural pivot, which is reserved to human jurisdiction under D-125 section 2"
}

# --------------------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------------------

allow if {
	count(violations) == 0
	count(action_violations) == 0
}

breaker := "CLOSED" if {
	allow
}

# The escalation decision. Under D-125 section 6 the operator is reached only when an action
# cannot complete autonomously or a failure needs an architectural decision, so routine
# INFO-level findings never page anyone.
#
# The default is not decoration. Without it this rule is undefined on a clean run, which makes
# the whole verdict object undefined, which makes `opa eval` return an empty result, which the
# COUNSEL agent correctly refuses to parse and records as DENY. A clean run would have failed
# closed for a reason that had nothing to do with the system being examined.
default escalate := false

escalate if {
	count(violations) > 0
}

escalate if {
	count(action_violations) > 0
}

verdict := {
	"allow": allow,
	"breaker": breaker,
	"escalate": escalate,
	"violations": violations,
	"action_violations": action_violations,
	"policy_package": "qesis.gate",
}
