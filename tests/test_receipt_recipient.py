"""まとめて発行の領収書：役職・氏名を印字して「様」／事業所名のみ「御中」。"""
import pytest
from pypdf import PdfReader

from app.database.models import CompanySettings, Issuance
from app.services.pdf.receipt_pdf import generate_receipt_pdf
from app.ui.issuance_from_project import IssuanceFromProjectWidget


def _issuance(**fields):
    base = dict(recipient_organization="○○商事", recipient_department="代表取締役",
                recipient_name="山田太郎", doc_type="receipt",
                doc_number="RCP-1", amount=1000, lines=[])
    return Issuance(**{**base, **fields})


def _text(iss, tmp_path):
    path = str(tmp_path / "r.pdf")
    generate_receipt_pdf(iss, CompanySettings(name="テスト商工会議所"), path,
                         include_copy=False)
    return PdfReader(path).pages[0].extract_text()


@pytest.mark.parametrize("show_person, honorific", [(True, "様"), (False, "御中")])
def test_recipient_forms(tmp_path, show_person, honorific):
    iss = _issuance()
    IssuanceFromProjectWidget._apply_receipt_recipient(iss, show_person)
    text = _text(iss, tmp_path)
    assert iss.recipient_honorific == honorific
    assert "○○商事" in text and honorific in text
    assert ("山田太郎" in text) is show_person
    assert ("代表取締役" in text) is show_person


def test_no_person_is_onchu_and_no_org_is_sama():
    nameless = _issuance(recipient_name="")
    IssuanceFromProjectWidget._apply_receipt_recipient(nameless, True)
    assert nameless.recipient_honorific == "御中"
    person_only = _issuance(recipient_organization="")
    IssuanceFromProjectWidget._apply_receipt_recipient(person_only, False)
    assert person_only.recipient_honorific == "様"


def test_receipt_without_honorific_is_unchanged(tmp_path):
    """単発発行・過去の領収書（敬称の指定なし）は、事業所名と「様」のまま。"""
    text = _text(_issuance(), tmp_path)
    assert "○○商事" in text and "様" in text
    assert "山田太郎" not in text


def test_long_content_stays_inside_frame(tmp_path, monkeypatch):
    """A4の4面で項目が多く宛名が2段でも、会社情報が枠の下にはみ出さない。"""
    from reportlab.pdfgen.canvas import Canvas
    from app.database.models import IssuanceLine
    from app.services.pdf.receipt_pdf import generate_receipts_a4_pdf
    frames, baselines = [], []
    rect, draw = Canvas.rect, Canvas.drawString

    def _rect(self, x, y, w, h, *a, **k):
        if not frames:          # 最初の四角が外枠
            frames.append((y, h))
        return rect(self, x, y, w, h, *a, **k)

    def _draw(self, x, y, text, *a, **k):
        baselines.append(y)
        return draw(self, x, y, text, *a, **k)
    monkeypatch.setattr(Canvas, "rect", _rect)
    monkeypatch.setattr(Canvas, "drawString", _draw)
    lines = [IssuanceLine(item_name=n, unit_price=12000, quantity=1, unit="式",
                          tax_rate=10, line_total=12000)
             for n in ("年会費", "懇親会参加費", "視察研修参加費", "テキスト代")]
    iss = _issuance(lines=lines, recipient_honorific="様")
    company = CompanySettings(
        name="テスト商工会議所", postal_code="000-0000", phone="000-000-0000",
        address="○○県○○市中央町一丁目2番地の3号", invoice_reg_number="T0000000000000")
    generate_receipts_a4_pdf([iss], company, str(tmp_path / "a4.pdf"))
    assert min(baselines) > frames[0][0]
