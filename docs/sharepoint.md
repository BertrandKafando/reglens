# SharePoint / OneDrive source (designed, not built)

The ingestion pipeline only depends on `DocumentSource` (`list_documents()` → versions
and ACLs, `fetch()` → a local file). A `SharePointSource` would implement it with
Microsoft Graph, like `GoogleDriveSource` does with the Drive API; nothing else changes.

| Concern | Google Drive (built) | SharePoint via Microsoft Graph (design) |
|---|---|---|
| Auth | service account, scope `drive.readonly` | Entra ID app, application permission `Sites.Selected` (read granted on one site only) |
| Listing | `files.list` with `'<folder>' in parents` | `GET /sites/{site}/drives/{drive}/items/{folder}/children`, then `/delta` for incremental sync |
| Version | `md5Checksum` / `modifiedTime` | `cTag` (content only; `eTag` also changes with metadata) |
| Content | `files.get_media`, Google Docs → `export` DOCX | `GET /items/{id}/content` (DOCX / PDF as stored) |
| ACL | `permissions.list` | `GET /items/{id}/permissions` |
| User | `type=user` → `user:<email>` | `grantedToV2.user` → `user:<email>` |
| Group | `type=group` → `group:<email>` | `grantedToV2.group` / `siteGroup` → `group:<id>` (Entra group ID or SharePoint group) |
| Organisation | `type=domain` (discoverable) | `link.scope = organization` → treated like a link-only share: nothing |
| Public | `type=anyone` (discoverable) | `link.scope = anonymous` → nothing (link-only) |
| Inherited | listed on the file | listed with `inheritedFrom`; same handling |
| Group members | `config/groups.yaml` | `config/groups.yaml`; next step: Graph `/users/{id}/transitiveMemberOf` |

SharePoint-specific points to handle:
- **SharePoint groups** (Owners / Members / Visitors of a site) are not Entra groups:
  their members come from `GET /sites/{site}/... /siteGroups` (SharePoint REST), mapped
  to `group:sp-<site>-<name>`.
- **Sharing links** are permissions with a `link` facet; like Drive's "anyone with the
  link", they grant nothing in RegLens unless the link is restricted to named people
  (`grantedToIdentitiesV2`), which map to `user:` principals.
- **Deny by default** stays the same: unreadable permissions → not indexed.
