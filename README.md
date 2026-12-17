# qesis-commons

The L0 commons of **QESIS+**, a sovereignty observatory with live shadows. It
publishes the open method, the verification gates and a CC BY-NC demo vintage
of the digital sovereignty index, so that every number can be rebuilt and
every gate can be re-run by someone who is not the author.

The index scores 35 states on seven axes of infrastructure dependency. The
composite uses five of them with canonical weights WSE 0.30, CSE 0.30,
ODI 0.17, RGD 0.08 and REE 0.15; FPE and ESE carry weight 0 and are kept as
diagnostic and audit strata. The demo vintage here is **v9.2 (2026-12-17)**;
what changed from v9.1 is in [CHANGELOG.md](CHANGELOG.md).

## What is in this repository

| Path | What it is | Licence |
|---|---|---|
| `data/` | demo vintage: index values, frames, lineage, hash chain spine and its chain summary, uncertainty, fsQCA equifinality, BigQuery-ready exports | CC BY-NC 4.0 |
| `CODEBOOK.md`, `docs/`, `public/method.html`, `public/gaps.html` | axis definitions, dimensional mapping, fsQCA method, the published gap register | AGPL-3.0-or-later |
| `scripts/verify_*.py`, `scripts/claim_gate.py`, `scripts/coupling.py`, `scripts/compute_fidelity.py`, `scripts/fsqca_*`, `scripts/run_fsqca.R`, `tests/` | verification and analysis scripts | AGPL-3.0-or-later |
| `qesis_agents/`, `.claude/agents/`, `ops/AGENT_ACCEPTANCE_TESTS.md` | the six-agent registry (SCOUT, SENTINEL, ANALYST, ARCHITECT, HERALD, COUNSEL) with its gates and acceptance tests | AGPL-3.0-or-later |
| `agents/`, `policy/`, `policy_tests/`, `schemas/`, `scripts/detect_fabrication.py`, `scripts/check_rendered_literals.py` | probes, the fabrication detector and its baseline, OPA Rego policies with tests, the telemetry schema | AGPL-3.0-or-later |
| `public/tdm-policy.json`, `.well-known/tdmrep.json`, `DATABASE_RIGHT_NOTICE.md` | text and data mining reservation and the database-maker statement | AGPL-3.0-or-later |

Licences, the database-maker statement, per-axis upstream attribution and the
list of files changed from their source are in [NOTICE](NOTICE). Full texts:
[LICENSE](LICENSE) (code) and [LICENSE-DATA](LICENSE-DATA) (data).

## Verify it yourself

Python 3.10 or later, standard library only:

```
python3 scripts/verify_chain.py           # the chain summary reproduces from the committed spine
python3 scripts/verify_index.py           # the index passes its publication gate
python3 scripts/verify_vintage_pairing.py # the served vintage is recorded in the lineage
python3 scripts/detect_fabrication.py     # no fabrication beyond the recorded baseline
python3 scripts/commons_gate.py --self-test
python3 scripts/commons_gate.py --history
sha256sum -c <(grep -v '^#' MANIFEST.sha256)
```

## The commons gate

`scripts/commons_gate.py` runs on every pull request through
`.github/workflows/commons-gate.yml`, together with gitleaks over the full
history. It refuses secrets, prohibited compliance and capability claims,
personal data, em and en dashes, credential wording that misstates the degree,
forbidden artefact classes, a missing or malformed licence package, any file
whose hash differs from `MANIFEST.sha256`, and an unsigned commit. Each check
owns a fixture it must refuse and one it must accept.

## What this is not

It is a sovereignty observatory: a digital model of national infrastructure
dependency with live digital shadows in the hosted service. Data does not flow
back to any physical system. The repository makes no certification, audit or
conformity claim of any kind.

## Rank validation in this vintage

v9.2 carries a rank validation against a documented outage dataset and a
per-country rank interval beside each composite. The validation is a weak
test, not a validation of the index: Spearman rho between the composite and
per-country outage burden is -0.1209, 95 percent bootstrap interval -0.4807 to
0.2531, n 32, so an association was not detected. The outage data come from
Cloudflare Radar (CC BY-NC 4.0); only derived statistics are published here,
not the event table. See [NOTICE](NOTICE) for attribution.

## Citing

See [CITATION.cff](CITATION.cff). The method is that of the master's thesis
"Ontological Blind Spots: The Epistemic Gap of Digital Sovereignty in the
4IR", Rodrigo Batista Silva, MIRGE, ESIC University.

## Contributing and security

Contributions need a DCO sign-off; see [CONTRIBUTING.md](CONTRIBUTING.md).
Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
Contact: info@qesis.eu.
