# Changelog

Changes to the demo vintage and the commons tree, newest first.

## v9.2-demo (2026-12-17)

Demo vintage re-cut on QESIS+ index **v9.2 (2026-12-17)**, artefact
`data/qesis_v8.json` sha256
`88204af35aef8e0eb60b34c4fd3dace40a6fd819b36838ceed0a1757cbe0948f`, which
supersedes v9.1 (2026-09-17), sha256
`e94b1a03b81d2a0926950fdc9e78f479fb96e748a1aaa4de9951aed6fa50dc45`.

v9.2 is a provenance-and-validation vintage:

- **Rank validation folded into `fidelity`.** The earlier three-state
  Bhattacharyya object is replaced by the measured R4 rank-validation object:
  Spearman rho between the composite and per-country outage burden is
  -0.1209, 95 percent bootstrap interval -0.4807 to 0.2531, n 32, verdict
  ASSOCIATION_NOT_DETECTED. An association was not detected. This is a weak
  test, not a validation of the index: the outage annotations come from one
  observer, are a curated selection rather than an exhaustive log, and a
  country with no annotation scores zero, which does not mean no disruption.
  The known gaps travel with the object (`fidelity.gaps`).
- **Rank band beside the composite.** Each ranked state carries a rank
  interval from 1,000 weight vectors drawn around the canonical weights
  (`rank_band`). It is sensitivity to the weighting, not a sampling or
  measurement error.
- **Per-source editions.** An `editions` block names, per axis source, the
  edition used and its ingest date; an unknown edition is served as
  UNMEASURED.
- **Nothing analytical moved.** No axis value, no weight and no composite
  changed from v9.1. Ember 2025 electricity data for ESE (weight 0) is not
  promoted in this vintage.

Licence of the derived R4 statistics: the outage data are from Cloudflare
Radar, CC BY-NC 4.0, attribution required (see NOTICE). The demo data here
were already CC BY-NC 4.0. The event table itself is not part of this
repository.

Files rebuilt from the allowlist (sha256
`e7011f687e30be82d3d41f70e76b62b48d1871e15dcd620f529ac9bcf7fd9b53`):
`data/qesis_v8.json`, `data/RELEASES.json`, `data/vintage_lineage.json`,
`data/chain_spine.jsonl`, `data/chain_attestation.json`,
`data/axes/fidelity_full_sample.json`, `public/method.html`,
`public/gaps.html`. `CITATION.cff` is now version `v9.2-demo`.

## v9.1-demo (2026-12-02)

First cut of the commons, on QESIS+ index v9.1 (2026-09-17); the repository was made public on 2026-12-10.
