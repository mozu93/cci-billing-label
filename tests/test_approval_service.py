# tests/test_approval_service.py
"""発行の承認は、担当所属長（本人以外）が、内容ごとに1回。"""
from datetime import date

import pytest

from app.database.models import OperationLog
from app.services import approval_service as approval
from app.services.issuance_service import create_direct_issuance
from app.services.report_service import get_issuance_ledger
from app.services.staff_service import create_staff, set_password

CONTENT = {"doc_type": "receipt", "lines": [{"item_name": "参加費", "quantity": 1}]}


def _staff(session, name, head=False, **kwargs):
    return create_staff(session, name, is_department_head=head,
                        email=f"{name}@example.com" if head else "", **kwargs).id


@pytest.fixture
def people(db_session):
    bucho = _staff(db_session, "bucho", head=True)
    kacho = _staff(db_session, "kacho", head=True, supervisor_id=bucho)
    clerk = _staff(db_session, "clerk", supervisor_id=kacho, supervisor2_id=bucho)
    other = _staff(db_session, "other", head=True)
    for who in (bucho, kacho, other):
        set_password(db_session, who, "password-1")
    return {"bucho": bucho, "kacho": kacho, "clerk": clerk, "other": other}


def _ids(session, who):
    return [a.id for a in approval.approvers_for(session, who)]


def test_approvers_are_own_supervisors_only(db_session, people):
    assert _ids(db_session, people["clerk"]) == [people["kacho"], people["bucho"]]
    assert _ids(db_session, people["kacho"]) == [people["bucho"]]
    assert _ids(db_session, people["bucho"]) == []       # 承認者がいなければ発行不可
    self_boss = _staff(db_session, "self", head=True)
    from app.database.models import Staff
    db_session.get(Staff, self_boss).supervisor_id = self_boss
    assert _ids(db_session, self_boss) == []


@pytest.mark.parametrize("who,password", [
    ("kacho", "wrong"), ("other", "password-1"), ("clerk", "password-1")])
def test_in_person_rejects(db_session, people, who, password):
    with pytest.raises(ValueError):
        approval.approve_in_person(db_session, people["clerk"], "counter",
                                   CONTENT, "領収書", people[who], password)
    assert approval.find_approved(db_session, people["clerk"], CONTENT) is None


def test_remote_approval_is_used_once_for_same_content(db_session, people):
    clerk = people["clerk"]
    req = approval.request_approval(db_session, clerk, "counter", CONTENT, "領収書\n詳細")
    again = approval.request_approval(db_session, clerk, "counter", CONTENT, "領収書\n詳細")
    assert req.id == again.id
    assert [r.id for r in approval.pending_for(db_session, people["kacho"])] == [req.id]
    assert approval.pending_for(db_session, people["other"]) == []

    approval.decide(db_session, req.id, people["kacho"], True)

    changed = {**CONTENT, "lines": [{"item_name": "参加費", "quantity": 2}]}
    assert approval.find_approved(db_session, clerk, changed) is None
    assert approval.find_approved(db_session, clerk, CONTENT).id == req.id
    assert approval.claim(db_session, req.id) is True
    assert approval.claim(db_session, req.id) is False
    approval.finish(db_session, req.id, [])          # 発行しなかったら戻す
    assert approval.claim(db_session, req.id) is True
    with pytest.raises(ValueError):
        approval.decide(db_session, req.id, people["kacho"], True)
    actions = [log.action for log in db_session.query(OperationLog)]
    assert actions == ["承認依頼", "承認"]


def test_reject_needs_reason(db_session, people):
    req = approval.request_approval(db_session, people["clerk"], "counter",
                                    CONTENT, "領収書")
    with pytest.raises(ValueError):
        approval.decide(db_session, req.id, people["kacho"], False, " ")
    approval.decide(db_session, req.id, people["kacho"], False, "金額違い")
    assert (req.status, req.comment) == ("差し戻し", "金額違い")


def test_ledger_shows_approver(db_session, people):
    req = approval.approve_in_person(
        db_session, people["clerk"], "counter", CONTENT, "領収書",
        people["kacho"], "password-1")
    approval.claim(db_session, req.id)
    iss = create_direct_issuance(
        db_session, lines_data=[{"item_template_id": None, "item_name": "参加費",
                                 "quantity": 1, "unit": "名", "unit_price": 100,
                                 "tax_rate": 10}],
        recipient_organization="", recipient_name="", doc_type="receipt",
        fiscal_year=2026, month=12)
    approval.finish(db_session, req.id, [iss.doc_number])
    row = get_issuance_ledger(db_session, date.today(), date.today())[0]
    assert row["承認者"] == "kacho" and row["承認日時"]
