# Google Drive source: setup

RegLens reads company documents from one Google Drive folder, as a **service account**
with the read-only scope `drive.readonly`. It mirrors each file's sharing: a demo user
only retrieves what they could open in Drive.

## 1. Service account (Google Cloud console)

1. Pick your project → **APIs & Services → Library** → enable **Google Drive API**.
2. **IAM & Admin → Service Accounts → Create**: name `reglens-reader`. No project role.
3. Service account → **Keys → Add key → JSON**. Save it as
   `secrets/gdrive-service-account.json` (`secrets/` is git-ignored; never commit it).
4. Copy the service account's e-mail (`reglens-reader@<project>.iam.gserviceaccount.com`).

## 2. Drive folder

1. Create a folder, e.g. `RegLens demo – Sahel Finance (synthetic)`.
2. Share it with the service account e-mail as **Editor**, and set *General access* to
   *Restricted*. The folder ID is the last part of its URL
   (`https://drive.google.com/drive/folders/<FOLDER_ID>`).

   Why Editor: Drive hides a file's permissions from viewers (`permissions.list` → 403
   `insufficientFilePermissions`, measured on 2026-12-10), and RegLens cannot mirror an
   ACL it cannot read. The API token still only has the scope `drive.readonly`, so
   RegLens can read the files and their sharing but cannot change anything. With Viewer
   only, the sync indexes nothing (deny by default).
3. Create one Google Doc per file of `corpus/internal/` (paste the Markdown, or upload
   and open as Google Doc). Name the French procedure with a `[FR]` tag, e.g.
   `Procédure de déclaration des incidents TIC [FR]`; other files default to English.
4. Share each document as in `corpus/internal/README.md`, with the accounts you use as
   demo users (Google Groups for the `group:` shares).

## 3. Configure and sync

`.env`:
```
GDRIVE_SERVICE_ACCOUNT_FILE=secrets/gdrive-service-account.json
GDRIVE_FOLDER_ID=<FOLDER_ID>
GROUPS_PATH=config/groups.local.yaml   # your real demo accounts (git-ignored)
```
Copy `config/groups.yaml` to `config/groups.local.yaml` and replace the placeholder
e-mails with the accounts you shared the files with.

```
make sync     # = uv run python -m reglens.ingest.run --source gdrive
```

## How permissions are mirrored

| Drive sharing | RegLens principal |
|---|---|
| a person (any role: viewer, commenter, editor, owner) | `user:<email>` |
| a Google Group | `group:<email>` (members from `config/groups.yaml`) |
| everyone at `<domain>`, discoverable | `domain:<domain>` |
| anyone on the internet, discoverable | `anyone` |
| *anyone with the link* / *domain with the link* | nothing (search would make it discoverable) |
| expired, deleted, pending-owner permission | nothing |

Deny by default:
- a file whose permissions the service account cannot read is **not indexed**, and is
  removed from the index if it was;
- a file no principal can read is not indexed;
- if the folder itself cannot be listed, the sync stops and the index is left as is
  (a partial listing must not delete documents).

A sharing change is an ACL-only update: the content version (`md5Checksum`, or
`modifiedTime` for Google Docs) does not change, so nothing is re-downloaded or
re-embedded and chunk IDs stay the same. A file deleted or trashed in Drive is
removed from the index at the next sync.

Limits (documented, not built): group membership comes from the static
`config/groups.yaml`, not the Google Admin SDK; nested groups are not expanded;
changes reach RegLens at the next `make sync` (no push notifications).

## Production path (not built)

RegLens authenticates its own accounts (e-mail + password, created by the
administrator) and reads groups from `config/groups.yaml`.
In production:
- **identity** comes from SSO (OIDC with Google or Entra ID): the API verifies the JWT
  and takes the e-mail from it, never from a request parameter;
- **groups** come from the company directory behind a `DirectoryProvider` interface
  (same pattern as `DocumentSource`): Google Cloud Identity Groups API
  (`searchTransitiveGroups`, nested groups included) or Microsoft Graph
  (`/users/{id}/transitiveMemberOf`), cached with a short TTL; that TTL is also the
  maximum delay before a group removal takes effect. If the directory is down, the
  caller gets `anyone` only (deny by default).
