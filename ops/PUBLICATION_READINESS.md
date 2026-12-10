# qesis-commons publication readiness

Date: 2026-12-09. Agent: Claude (SENTINEL lane). Decision of record: R7, approved by the owner
2026-10-24; sequence recorded 2026-12-02 (R4, then v9.2, then R7). This repository is the L0
commons and is the only repository of the four that is to become public. qesis-mcp,
STIR-QESIS-Digital-Twin and sovereign-infra stay private (qesis-mcp per the owner decision of
2026-12-02, Option B: data/validation is internal_only). The visibility change is the owner's act.

Verdict: GO. Every item below passes on the branch claude/publication-readiness. Two defects were
found and fixed in that branch (item 9 and item 7, see "Fixed").

| # | Item | Result | Evidence command | Value |
|---|------|--------|------------------|-------|
| 1 | File set equals the allowlist | PASS | `comm` of the 82 allowlist paths (twin ops/qa/2026-10-23/QA_2026-10-23_commons_allowlist.txt, sha256 e7011f687e30be82d3d41f70e76b62b48d1871e15dcd620f529ac9bcf7fd9b53) against `git ls-files` | 82 of 82 allowlisted paths tracked, 0 missing. Extra tracked files are only the R7 package and gate: .github/workflows/commons-gate.yml, .gitignore, .well-known/tdmrep.json, CITATION.cff, CONTRIBUTING.md, LICENSE, LICENSE-DATA, MANIFEST.sha256, NOTICE, README.md, SECURITY.md, scripts/commons_gate.py, and this report |
| 2 | No secrets in any commit, branch or tag | PASS | `gitleaks git --log-opts=--all --redact` (v8.21.2); `git log --all --name-only` filtered for TOKEN_, .env, .pem, .key, service account, credentials | 5 commits scanned, no leaks found; 0 forbidden paths ever added |
| 3 | No internal_only or personal material; commit metadata clean | PASS | `commons_gate.py --history` (C3, C6, C9); `git grep` over every commit for the owner's mail domain, street, postcode, phone prefix, laptop name; `git log --all --format=%ae%n%ce` | 0 hits; no data/validation path in any commit; author and committer e-mails are only noreply@anthropic.com and the GitHub noreply address of the owner account |
| 4 | Licence and package files | PASS | `commons_gate.py` C5 and C7 | LICENSE (AGPL-3.0-or-later), LICENSE-DATA (CC BY-NC 4.0 demo vintage), NOTICE with per-axis attribution and the database-maker statement (also DATABASE_RIGHT_NOTICE.md), CITATION.cff with the examined thesis title and ESIC University, SECURITY.md (info@qesis.eu), CONTRIBUTING.md with DCO, .well-known/tdmrep.json and public/.well-known/tdmrep.json. credentials=0 |
| 5 | Remediation edits: no project ID literals, no local paths | PASS | `git grep` over every commit for the GCP project number, project ID, AI Studio project ID, run.app host, C:\Users | 0 hits. The two "/Users/" matches in qesis_agents/render_gate.py are the detector regex and a placeholder in its docstring, not a path |
| 6 | Sentinel file touched by account 86208620 | PASS | `git log --all --format='%an %ae %cn %ce'` | History starts at the clean initial cut 7101d20; no commit by that account exists in this repository, so every file, the SENTINEL files included, carries clean authorship |
| 7 | No prohibited compliance claims, no dashes | PASS after fix | `commons_gate.py` C2 and C4; `git grep` for the named claims | claims=0, dashes=0. "60 Hz" appears once as a withdrawal note (agents/analyst_telemetry_harness.py); "RK45" only inside the gate's own patterns |
| 8 | Commons CI gate present and green on main | PASS | `gh api repos/.../commits/main/check-runs` | commons-gate.yml runs the tree gate, the history gate, gitleaks and the self-test (32/32) |
| 9 | Canonical weights, no CRD axis | PASS after fix | `data/qesis_v8.json` composite_model; `git grep -w CRD` on code | weights WSE 0.3, CSE 0.3, ODI 0.17, RGD 0.08, REE 0.15, sum 1.0, FPE and ESE excluded as diagnostic. Remaining CRD mentions are lineage notes that record the D-049 rename |

## Fixed in claude/publication-readiness

- Item 9: qesis_agents/config.py, qesis_agents/structured_data.py, qesis_agents/rag.py and
  .claude/agents/scout.md listed "CRD Cloud Risk Density" as a live axis while the served index
  uses RGD (renamed under D-049 in v8.3). A public reader would have met an axis that does not
  exist in the data. Now RGD, Region Density.
- Item 7: a SCOUT citation probe read "EU AI Act compliant sovereignty dataset with provenance".
  It is a search query, not a claim, but in a public tree it reads as one. Reworded to
  "sovereignty dataset with provenance for EU AI Act documentation".
- The same CRD lines still exist in the private source repositories; they do not reach the
  commons, which is a separate tree.

## Item 10: vintage and the v9.2 sequence

The commons carries demo vintage v9.1 (2026-09-17), 35 countries, canonical weights. The record
says R7 ships on v9.2, which is not cut yet. Publishing now exposes nothing private and mislabels
nothing: README.md states that v9.1 carries no rank validation and no per-country rank interval
and that v9.2 adds both. What publishing early costs: the first public vintage is the one without
the R4 validation, and v9.1 goes stale under R5 on 2027-01-15, so v9.2 must follow within weeks
to keep the commons from serving a stale vintage.

## The owner's act

github.com/rodrigoesl92-cloud/qesis-commons/settings, General, scroll to Danger Zone, Change
repository visibility, Change to public, confirm the repository name.

Resume: `python3 scripts/commons_gate.py --history && python3 scripts/commons_gate.py --self-test`
must print RESULT: PASS and 32/32 on main before the visibility change.

## Published 2026-12-10

The owner changed the visibility to public on 2026-12-10. Measured the same day:
`gh api repos/rodrigoesl92-cloud/qesis-commons` returns visibility public, and an
unauthenticated request for the repository page and for raw `LICENSE` both return 200.
The gate on main a78ac64 still reads RESULT: PASS for the tree and the history, self-test 32/32.

Hardening applied after the change, every item free on a public repository:

| Setting | Value |
|---|---|
| Private vulnerability reporting | on, matching SECURITY.md |
| Dependency graph and Dependabot alerts | on (security update pull requests off) |
| Secret Protection and push protection | on |
| CodeQL default setup | on, Python and GitHub Actions, standard GitHub runner |
| Branch ruleset `main-protection` (id 29211607) on the default branch | active, no bypass: no deletion, no force push, linear history, pull request required (rebase only), required check `gate` |
| Fork pull request workflows | approval required for all external contributors |
| Default GITHUB_TOKEN permission | read only; Actions may not approve pull requests |
| Sign-off on web commits | required, matching the DCO in CONTRIBUTING.md |
| Wiki | off |
| Website and topics | https://qesis.eu; digital-sovereignty, sovereignty-index, fsqca, open-data, critical-infrastructure, open-policy-agent |

Open: the demo vintage is v9.1 and goes stale on 2027-01-15 (R5). v9.2 with the R4 rank
interval must reach this repository before then.

Resume: `gh api repos/rodrigoesl92-cloud/qesis-commons/rules/branches/main --jq '[.[].type]'`
must list deletion, non_fast_forward, required_linear_history, pull_request and
required_status_checks; then `python3 scripts/commons_gate.py --history` must print RESULT: PASS.
