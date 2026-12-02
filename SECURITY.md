# Security policy

## Reporting a vulnerability

Write to **info@qesis.eu** with the subject line `SECURITY: qesis-commons`.
Please do not open a public issue for a vulnerability.

Include what you found, where (file and line, or the command that shows it),
and how to reproduce it. If you found a credential, name the file and line
only. Do not paste the value, and do not test whether it works.

You will receive an acknowledgement, a decision on whether the report is in
scope, and a note when a fix lands. Reporters are credited in the fix commit
unless they ask not to be.

## Scope

In scope: everything in this repository, including the verification scripts,
the agent package under `qesis_agents/`, the Rego policies and the commons
gate.

Out of scope: the hosted sites (qesis.eu, twin.qesis.eu) and upstream
datasets listed in NOTICE. Reports about the hosted sites are still welcome at
the same address and are routed to their maintainer.

## What the repository guarantees

Every pull request runs `scripts/commons_gate.py` and gitleaks over the full
history (`.github/workflows/commons-gate.yml`). The gate refuses secrets,
prohibited compliance claims, personal data, em and en dashes, forbidden
artefact classes and any file whose hash does not match `MANIFEST.sha256`.
No credential is stored in this repository; tooling reads credentials from the
environment only.
