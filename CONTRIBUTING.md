# Contributing to qesis-commons

Thank you for helping. This repository publishes a method and its gates, so a
contribution is judged first on whether it keeps every claim checkable.

## The rules a pull request must pass

1. **Sign off every commit** (Developer Certificate of Origin, below). Use
   `git commit -s`, which appends a line of the form
   `Signed-off-by: Your Name <your.address@example.org>`. The address must be
   one you are willing to publish; a GitHub noreply address is fine. The
   commons gate refuses a pull request with an unsigned commit.
2. **Run the gate before you push:** `python3 scripts/commons_gate.py` must end
   in `RESULT: PASS`, and `python3 scripts/commons_gate.py --self-test` must
   report every fixture passing. If you add or change a file, regenerate the
   manifest with
   `python3 scripts/commons_gate.py --write-manifest e7011f687e30be82d3d41f70e76b62b48d1871e15dcd620f529ac9bcf7fd9b53`.
3. **No em or en dashes** anywhere: prose, code, comments or commit messages.
   Use a colon, a semicolon, a comma or a hyphen.
4. **No unmeasured value presented as measured.** Every served or rendered
   number carries exactly one of MEASURED, DERIVED, CITED_SNAPSHOT, SIMULATED,
   DECLARED or UNMEASURED. A missing value stays UNMEASURED; it is never
   replaced by a constant.
5. **No certification or capability claim** that the gate's claim check
   refuses, and no personal data (contact for the project is info@qesis.eu).
6. **Data changes** to `data/` name their upstream source and keep the hash
   chain verifiable: `python3 scripts/verify_chain.py` and
   `python3 scripts/verify_index.py` must pass.

## Licensing of contributions

Inbound equals outbound: code you contribute is licensed under
AGPL-3.0-or-later, and data you contribute under `data/` under CC BY-NC 4.0,
the same licences under which this repository is published (see NOTICE).

**Additional grant, for the dual licence.** The project also offers a
commercial licence for the code and an institutional licence for the data. By
signing off a contribution you additionally grant Rodrigo Batista Silva, as
maintainer and database maker, a perpetual, worldwide, non-exclusive,
royalty-free, irrevocable licence to use, reproduce, modify and distribute
your contribution under other licence terms, including those commercial and
institutional licences. You keep the copyright in your contribution. If you do
not want to make this grant, say so in the pull request before it is merged;
the contribution can then not be merged.

## Developer Certificate of Origin

```
Developer Certificate of Origin
Version 1.1

Copyright (C) 2004, 2006 The Linux Foundation and its contributors.

Everyone is permitted to copy and distribute verbatim copies of this
license document, but changing it is not allowed.


Developer's Certificate of Origin 1.1

By making a contribution to this project, I certify that:

(a) The contribution was created in whole or in part by me and I
    have the right to submit it under the open source license
    indicated in the file; or

(b) The contribution is based upon previous work that, to the best
    of my knowledge, is covered under an appropriate open source
    license and I have the right under that license to submit that
    work with modifications, whether created in whole or in part
    by me, under the same open source license (unless I am
    permitted to submit under a different license), as indicated
    in the file; or

(c) The contribution was provided directly to me by some other
    person who certified (a), (b) or (c) and I have not modified
    it.

(d) I understand and agree that this project and the contribution
    are public and that a record of the contribution (including all
    personal information I submit with it, including my sign-off) is
    maintained indefinitely and may be redistributed consistent with
    this project or the open source license(s) involved.
```

## Reporting problems

Bugs and method questions: open an issue. Security problems: follow
SECURITY.md and do not open a public issue.
