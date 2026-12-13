"""Pure diff between a source listing and what is already indexed.

- new / changed  → parse, chunk, embed, replace
- acl_only       → content identical, permissions changed: update ACL, no re-embedding
- deleted        → gone from the source: delete from the index
- unchanged      → nothing to do (this is what makes re-ingestion idempotent and cheap)
"""

from __future__ import annotations

from dataclasses import dataclass, field

from reglens.sources.base import SourceDocument


@dataclass(frozen=True)
class IndexedDoc:
    doc_id: str
    version: str
    allowed_principals: frozenset[str]


@dataclass
class SyncPlan:
    new: list[SourceDocument] = field(default_factory=list)
    changed: list[SourceDocument] = field(default_factory=list)
    acl_only: list[SourceDocument] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)

    @property
    def to_index(self) -> list[SourceDocument]:
        return self.new + self.changed


def plan_sync(listing: list[SourceDocument], indexed: dict[str, IndexedDoc]) -> SyncPlan:
    plan = SyncPlan()
    seen: set[str] = set()
    for doc in listing:
        if doc.doc_id in seen:
            raise ValueError(f"duplicate doc_id in source listing: {doc.doc_id}")
        seen.add(doc.doc_id)
        current = indexed.get(doc.doc_id)
        if current is None:
            plan.new.append(doc)
        elif current.version != doc.version:
            plan.changed.append(doc)
        elif current.allowed_principals != frozenset(doc.allowed_principals):
            plan.acl_only.append(doc)
        else:
            plan.unchanged.append(doc.doc_id)
    plan.deleted = sorted(set(indexed) - seen)
    return plan
