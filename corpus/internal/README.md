# Internal documents (synthetic)

**Every document in this folder is synthetic.** They describe a fictional bank,
*Sahel Finance*, and exist only to demo permission-aware retrieval. No real company
data. They are not part of the public corpus (`corpus/manifest.yaml`).

They are the source for the Google Drive demo folder (see `docs/gdrive-setup.md`):
each file is uploaded as a Google Doc and shared as below, so that two demo users
get different answers to the same question.

| File | Drive sharing (principals) | Who sees it in the demo |
|---|---|---|
| `ict-third-party-risk-policy.md` | group `compliance-team`, group `it-ops` | Alice, Bob |
| `exit-plan-standard.md` | group `compliance-team` | Alice only |
| `procedure-incidents-tic-fr.md` | users Alice, Bob, Carol | everyone in the demo |
| `board-memo-provider-review-2025.md` | user Alice | Alice only |

The same matrix is in `acl.yaml`, read by `make ingest-internal`: it indexes these
files straight from the repository for the placeholder users of `config/groups.yaml`,
so the evaluation's permission pairs do not depend on a Drive account.

Facts only found in a restricted document (used by the golden set's permission pairs):
- exit plans of critical providers are tested **every 12 months**, with a **6-month**
  maximum transition target (`exit-plan-standard.md`);
- the provider **NimbusCloud** has no tested exit plan yet (`board-memo-…`).
