"""历史对话删除（单条/批量、级联、归属隔离）的服务层测试。"""
from app.db.models import Attachment, Conversation, Message, Patient
from app.services import conversation_service


def _make_patient(db, seq: int) -> Patient:
    p = Patient(ooh_patient_id=9_000_000 + seq, name=f"删除测试患者{seq}")
    db.add(p)
    db.flush()
    return p


def _make_conversation(db, patient_id: int, title: str) -> Conversation:
    c = conversation_service.create_conversation(db, patient_id, title)
    db.add(Message(conversation_id=c.id, role="user", content="测试提问"))
    db.add(Message(conversation_id=c.id, role="assistant", content="测试回答"))
    db.add(
        Attachment(
            patient_id=patient_id,
            conversation_id=c.id,
            file_name="test.txt",
            file_path="/tmp/test.txt",
            rag_ready=False,
        )
    )
    db.flush()
    return c


def test_delete_single_conversation_cascades_messages_and_attachments(db):
    p = _make_patient(db, 1)
    c = _make_conversation(db, p.id, "待删除单条")
    cid = c.id

    ok = conversation_service.delete_conversation(db, p.id, cid)

    assert ok is True
    assert db.query(Conversation).filter(Conversation.id == cid).one_or_none() is None
    assert db.query(Message).filter(Message.conversation_id == cid).count() == 0
    assert db.query(Attachment).filter(Attachment.conversation_id == cid).count() == 0


def test_batch_delete_only_removes_owned_and_returns_ids(db):
    p = _make_patient(db, 2)
    other = _make_patient(db, 3)
    c1 = _make_conversation(db, p.id, "批量-1")
    c2 = _make_conversation(db, p.id, "批量-2")
    keep = _make_conversation(db, other.id, "他人会话")

    deleted = conversation_service.delete_conversations(db, p.id, [c1.id, c2.id, keep.id, 999999])

    assert sorted(deleted) == sorted([c1.id, c2.id])
    remaining_ids = {x.id for x in db.query(Conversation).filter(
        Conversation.id.in_([c1.id, c2.id, keep.id]))}
    assert remaining_ids == {keep.id}
    # 他人会话的消息不受影响
    assert db.query(Message).filter(Message.conversation_id == keep.id).count() == 2


def test_delete_conversation_not_owned_returns_false(db):
    owner = _make_patient(db, 4)
    intruder = _make_patient(db, 5)
    c = _make_conversation(db, owner.id, "归属保护")

    # 用别的患者身份删除：不应删除，返回 False
    assert conversation_service.delete_conversation(db, intruder.id, c.id) is False
    assert db.query(Conversation).filter(Conversation.id == c.id).one_or_none() is not None


def test_delete_empty_or_missing_ids_is_noop(db):
    p = _make_patient(db, 6)
    assert conversation_service.delete_conversations(db, p.id, []) == []
    assert conversation_service.delete_conversations(db, p.id, [888888]) == []


def test_batch_delete_dedupes_ids(db):
    p = _make_patient(db, 7)
    c = _make_conversation(db, p.id, "去重删除")
    deleted = conversation_service.delete_conversations(db, p.id, [c.id, c.id, c.id])
    assert deleted == [c.id]
    assert db.query(Conversation).filter(Conversation.id == c.id).count() == 0
