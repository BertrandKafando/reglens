import pytest

from reglens.ingest.sync import IndexedDoc, plan_sync
from reglens.schemas import SourceKind
from reglens.sources.base import SourceDocument


def _doc(doc_id, version="v1", acl=("anyone",)):
    return SourceDocument(
        source=SourceKind.GDRIVE,
        doc_id=doc_id,
        title=doc_id,
        version=version,
        format="pdf",
        language="en",
        source_url=f"https://drive.example/{doc_id}",
        allowed_principals=acl,
    )


def _indexed(doc_id, version="v1", acl=("anyone",)):
    return IndexedDoc(doc_id, version, frozenset(acl))


def test_first_run_indexes_everything():
    plan = plan_sync([_doc("a"), _doc("b")], {})
    assert [d.doc_id for d in plan.new] == ["a", "b"]
    assert not plan.changed and not plan.acl_only and not plan.deleted


def test_second_run_is_a_no_op():
    plan = plan_sync([_doc("a")], {"a": _indexed("a")})
    assert plan.unchanged == ["a"]
    assert not plan.to_index and not plan.acl_only and not plan.deleted


def test_content_change_reindexes():
    plan = plan_sync([_doc("a", version="v2")], {"a": _indexed("a")})
    assert [d.doc_id for d in plan.changed] == ["a"]


def test_permission_change_only_updates_acl():
    doc = _doc("a", acl=("group:risk@bank.example",))
    plan = plan_sync([doc], {"a": _indexed("a", acl=("anyone",))})
    assert plan.acl_only == [doc]
    assert not plan.to_index


def test_acl_order_does_not_matter():
    acl = ("user:a@bank.example", "group:risk@bank.example")
    plan = plan_sync([_doc("a", acl=acl)], {"a": _indexed("a", acl=tuple(reversed(acl)))})
    assert plan.unchanged == ["a"]


def test_content_and_acl_change_reindexes_with_new_acl():
    doc = _doc("a", version="v2", acl=())
    plan = plan_sync([doc], {"a": _indexed("a")})
    assert plan.changed == [doc] and not plan.acl_only


def test_document_removed_at_source_is_deleted():
    plan = plan_sync([_doc("a")], {"a": _indexed("a"), "gone": _indexed("gone")})
    assert plan.deleted == ["gone"]


def test_duplicate_ids_rejected():
    with pytest.raises(ValueError):
        plan_sync([_doc("a"), _doc("a")], {})
