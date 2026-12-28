# app/utils/pdf_helpers.py
import os
import re
from datetime import date
from app.utils.external_open import open_external
from app.database.models import CompanySettings, BankAccount


def build_pdf_filename(issuance, fields: list[str] | None = None,
                       issued_date: str | None = None,
                       reissue: bool = False) -> str:
    """設定された構成要素から安全なPDFファイル名を作る。"""
    if fields is None:
        from app.utils.app_config import get_config
        fields = get_config().get("pdf_filename_fields", ["doc_number"])

    issued = getattr(issuance, "issued_at", None)
    if issued_date is None:
        if issued:
            issued_date = issued.strftime("%Y%m%d")
        else:
            issued_date = date.today().strftime("%Y%m%d")
    organization = (
        getattr(issuance, "recipient_organization", "")
        or getattr(issuance, "recipient_name", "")
        or "宛先未設定"
    )
    roster_no = str(getattr(issuance, "roster_no", "") or "").strip()
    values = {
        "roster_no": roster_no or "未設定",
        "organization": organization,
        "issued_date": issued_date,
        "doc_number": getattr(issuance, "doc_number", "") or "管理番号未設定",
        "amount": f"請求金額{int(getattr(issuance, 'amount', 0) or 0):,}円",
    }
    parts = [str(values[key]).strip() for key in fields if key in values]
    base = "_".join(p for p in parts if p) or values["doc_number"]
    base = re.sub(r'[\\/:*?"<>|]', "_", base).rstrip(" .")
    if reissue:
        base += "_再発行"
    return f"{base}.pdf"


def available_pdf_path(directory: str, filename: str) -> str:
    """既存ファイルを上書きしない保存パスを返す。"""
    path = os.path.join(directory, filename)
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(filename)
    number = 2
    while True:
        candidate = os.path.join(directory, f"{stem}_{number}{ext}")
        if not os.path.exists(candidate):
            return candidate
        number += 1


def get_company_and_bank(session) -> tuple:
    company = session.query(CompanySettings).first()
    bank = None
    if company:
        bank = (session.query(BankAccount)
                .filter_by(company_id=company.id, is_default=True)
                .first()
                or session.query(BankAccount)
                .filter_by(company_id=company.id)
                .first())
    return company, bank


def get_pdf_output_dir() -> str:
    from app.utils.app_config import get_config
    config = get_config()
    base = config.get("pdf_output_dir", "")
    if not base:
        base = os.path.join(os.path.expanduser("~"), "cci-billing-label", "pdf")
    os.makedirs(base, exist_ok=True)
    return base


def get_default_seal(session, company):
    if company is None:
        return None
    if not getattr(company, "print_seal", True):
        return None
    from app.database.models import SealImage
    seal = (session.query(SealImage)
            .filter_by(company_id=company.id, is_default=True)
            .first()
            or session.query(SealImage)
            .filter_by(company_id=company.id)
            .first())
    return seal


def get_issuer_for_project(session, project, issuance=None) -> tuple:
    """発行（issuance）個別設定 → プロジェクト設定 → 発行元デフォルト → システムデフォルトの順に解決する。

    issuance に company_settings_id 等が設定されていない、または参照先が
    削除済み（None）の場合は次の優先度にフォールバックする。

    戻り値: (CompanySettings | None, BankAccount | None, SealImage | None)
    """
    from app.database.models import SealImage

    # 1. 発行元を解決
    company = None
    if issuance is not None and getattr(issuance, "company_settings_id", None):
        company = session.get(CompanySettings, issuance.company_settings_id)
    if company is None and project is not None and getattr(project, "company_settings_id", None):
        company = session.get(CompanySettings, project.company_settings_id)
    if company is None:
        company = (session.query(CompanySettings).filter_by(is_default=True).first()
                   or session.query(CompanySettings).first())
    if company is None:
        return None, None, None

    # 2. 銀行口座を解決
    bank = None
    if issuance is not None and getattr(issuance, "bank_account_id", None):
        bank = session.get(BankAccount, issuance.bank_account_id)
    if bank is None and project is not None and getattr(project, "bank_account_id", None):
        bank = session.get(BankAccount, project.bank_account_id)
    if bank is None:
        bank = (session.query(BankAccount)
                .filter_by(company_id=company.id, is_default=True).first()
                or session.query(BankAccount)
                .filter_by(company_id=company.id).first())

    # 3. 印鑑を解決（print_seal=False なら常に None）
    seal = None
    if getattr(company, "print_seal", True):
        if issuance is not None and getattr(issuance, "seal_image_id", None):
            seal = session.get(SealImage, issuance.seal_image_id)
        if seal is None and project is not None and getattr(project, "seal_image_id", None):
            seal = session.get(SealImage, project.seal_image_id)
        if seal is None:
            seal = (session.query(SealImage)
                    .filter_by(company_id=company.id, is_default=True).first()
                    or session.query(SealImage)
                    .filter_by(company_id=company.id).first())

    return company, bank, seal


def generate_and_open(issuance, session, reissue: bool = False,
                      due_date=None, open_file: bool = True,
                      window_envelope: bool = False,
                      recipient_postal_code: str = "",
                      recipient_address: str = "",
                      recipient_address2: str = "",
                      project=None,
                      save_path: str | None = None,
                      commit: bool = True,
                      receipt_include_copy: bool = True,
                      receipt_a4: bool = False) -> str | None:
    """発行データのPDFを生成し、open_file=True ならビューアで開く。

    一括発行時は open_file=False で生成だけ行い、
    呼び出し元で merge_and_open() にまとめて渡す。
    """
    company, bank, seal = get_issuer_for_project(session, project, issuance=issuance)
    if not company:
        return None
    output_dir = get_pdf_output_dir()

    if issuance.doc_type == "invoice":
        path = save_path or available_pdf_path(
            output_dir, build_pdf_filename(issuance, reissue=reissue))
        from app.services.pdf.invoice_pdf import generate_invoice_pdf
        postal_code = address = address2 = ""
        if window_envelope and issuance.project_member_id:
            from app.database.models import ProjectMember
            pm = session.get(ProjectMember, issuance.project_member_id)
            if pm:
                postal_code = pm.postal_code or ""
                address = pm.address or ""
                address2 = pm.address2 or ""
        elif window_envelope:
            postal_code = recipient_postal_code
            address = recipient_address
            address2 = recipient_address2
        subject = ""
        proj_notes = ""
        if issuance.project_id:
            from app.database.models import Project
            proj = session.get(Project, issuance.project_id)
            if proj:
                subject = proj.name or ""
                if due_date is None:
                    due_date = proj.due_date
                proj_notes = proj.notes or ""
        generate_invoice_pdf(issuance, company, path, bank,
                             seal_image=seal, reissue=reissue,
                             window_envelope=window_envelope,
                             recipient_postal_code=postal_code,
                             recipient_address=address,
                             recipient_address2=address2,
                             subject=subject,
                             due_date=due_date,  # None → invoice_pdf側で翌月末自動設定
                             notes=(issuance.notes if issuance.notes is not None
                                    else proj_notes or None))
        issuance.pdf_path = path
        if commit:
            session.commit()
        else:
            session.flush()
        if open_file:
            from app.services.print_service import open_pdf
            open_pdf(path)
        return path

    # 領収書（通常はA5縦・原本+控え、メール添付時はA6横・原本のみ）
    path = save_path or available_pdf_path(
        output_dir, build_pdf_filename(issuance, reissue=reissue))
    from app.services.pdf.receipt_pdf import (
        generate_receipt_pdf, generate_receipts_a4_pdf,
    )
    if receipt_a4:
        generate_receipts_a4_pdf([issuance], company, path,
                                 seal_image=seal, reissue=reissue,
                                 include_copy=receipt_include_copy)
    else:
        generate_receipt_pdf(issuance, company, path,
                             seal_image=seal, reissue=reissue,
                             include_copy=receipt_include_copy)
    issuance.pdf_path = path
    if commit:
        session.commit()
    else:
        session.flush()
    if open_file:
        from app.services.print_service import open_pdf
        open_pdf(path)
    return path


def get_preview_dir():
    """プレビュー PDF の置き場所（実行時データなのでユーザープロファイル配下）。"""
    from app.utils.app_config import CONFIG_DIR
    return CONFIG_DIR / "preview"


def new_preview_path() -> str:
    """プレビュー PDF の保存先を毎回別の名前で返し、古いプレビューは消す。

    同じ名前にすると、ビューアで開いたままのときに上書きできず失敗する。"""
    from datetime import datetime
    out_dir = get_preview_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("preview_*.pdf"):
        try:
            old.unlink()
        except OSError:
            pass   # ビューアで開いている
    return str(out_dir / f"preview_{datetime.now():%Y%m%d_%H%M%S_%f}.pdf")


def _stamp_watermark(src_path: str, dst_path: str, text: str = "見本") -> None:
    """各ページの中央に、斜めの薄い透かし文字を重ねる。"""
    import io
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.colors import Color
    from reportlab.pdfgen import canvas
    from app.services.pdf.fonts import register_fonts, FONT_BOLD

    register_fonts()
    writer = PdfWriter(clone_from=src_path)
    for page in writer.pages:
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(w, h))
        size = min(w, h) * 0.3
        c.setFont(FONT_BOLD, size)
        c.setFillColor(Color(0.85, 0.1, 0.1, alpha=0.18))
        c.translate(w / 2, h / 2)
        c.rotate(35)
        c.drawCentredString(0, -size / 3, text)
        c.save()
        buf.seek(0)
        page.merge_page(PdfReader(buf).pages[0])
    with open(dst_path, "wb") as f:
        writer.write(f)


def generate_preview_pdf(session, issuance, subject: str = "", due_date=None,
                         window_envelope: bool = False,
                         recipient_postal_code: str = "",
                         recipient_address: str = "",
                         recipient_address2: str = "",
                         receipt_include_copy: bool = True,
                         receipt_count: int = 1,
                         receipt_a4: bool = False) -> str | None:
    """build_preview_issuance() の発行データから、「見本」入りのプレビュー PDF を作る。

    DB には何も書かない。
    receipt_count は簡易インボイスの発行枚数、receipt_a4 は領収書のA4の4面印刷で、
    発行時と同じ組み方にする。
    """
    company, bank, seal = get_issuer_for_project(session, None, issuance=issuance)
    if not company:
        return None

    path = new_preview_path()
    raw_path = f"{path}.raw"

    try:
        if issuance.doc_type == "invoice":
            from app.services.pdf.invoice_pdf import generate_invoice_pdf
            generate_invoice_pdf(
                issuance, company, raw_path, bank, seal_image=seal,
                window_envelope=window_envelope,
                recipient_postal_code=recipient_postal_code if window_envelope else "",
                recipient_address=recipient_address if window_envelope else "",
                recipient_address2=recipient_address2 if window_envelope else "",
                subject=subject, due_date=due_date)
        else:
            from app.services.pdf.receipt_pdf import (
                generate_receipt_pdf, generate_receipt_originals_pdf,
                generate_receipts_a4_pdf,
            )
            sheets = [issuance] * receipt_count
            if receipt_a4:
                generate_receipts_a4_pdf(sheets, company, raw_path, seal_image=seal,
                                         include_copy=receipt_include_copy)
            elif receipt_count > 1 and not receipt_include_copy:
                generate_receipt_originals_pdf(sheets, company, raw_path,
                                               seal_image=seal)
            else:
                # 控えありの複数枚は同じ紙面の繰り返しなので、1枚分だけ見せる
                generate_receipt_pdf(issuance, company, raw_path, seal_image=seal,
                                     include_copy=receipt_include_copy)
        _stamp_watermark(raw_path, path)
    finally:
        if os.path.exists(raw_path):
            os.remove(raw_path)
    return path


def merge_and_open(paths: list[str], base_name: str,
                   output_dir: str | None = None) -> str | None:
    """複数PDFを1ファイルに結合して開く（連続印刷用）。

    pypdf が無い環境では結合せず出力フォルダを開く。
    返り値は結合PDFのパス（フォルダを開いた場合は None）。
    """
    paths = [p for p in paths if p and os.path.exists(p)]
    if not paths:
        return None
    if output_dir is None:
        output_dir = get_pdf_output_dir()
    from app.services.print_service import open_pdf
    try:
        from pypdf import PdfWriter
    except ImportError:
        # 結合ライブラリ未導入: フォルダを開くだけにフォールバック
        open_external(output_dir)
        return None
    from datetime import datetime
    safe = "".join(c for c in base_name if c not in '\\/:*?"<>|')
    merged = os.path.join(
        output_dir,
        f"{safe}_一括_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")
    writer = PdfWriter()
    for p in paths:
        writer.append(p)
    with open(merged, "wb") as f:
        writer.write(f)
    writer.close()
    open_pdf(merged)
    return merged


def build_preview_issuance(lines_data: list[dict], doc_type: str):
    """宛先空のプレビュー用 Issuance（セッション未追加・非永続）を組み立てる。"""
    from datetime import datetime
    from app.database.models import Issuance, IssuanceLine
    lines = []
    total = 0
    for ld in lines_data:
        line_total = int(ld["unit_price"]) * int(ld["quantity"])
        total += line_total
        lines.append(IssuanceLine(
            item_template_id=ld.get("item_template_id"),
            item_name=ld["item_name"],
            quantity=ld["quantity"],
            unit=ld["unit"],
            unit_price=ld["unit_price"],
            tax_rate=ld["tax_rate"],
            line_total=line_total,
        ))
    return Issuance(
        project_id=None, project_member_id=None,
        recipient_organization="", recipient_name="",
        doc_type=doc_type, doc_number="（プレビュー）",
        status="プレビュー", amount=total,
        issued_at=datetime.now(), lines=lines,
    )


def generate_preview(lines_data: list[dict], doc_type: str, session,
                     receipt_include_copy: bool = True,
                     receipt_a4: bool = False) -> str | None:
    """プレビュー用PDFを一時ファイルに生成して開く（DBには書き込まない）。"""
    company, bank = get_company_and_bank(session)
    if not company:
        return None
    seal = get_default_seal(session, company)
    path = new_preview_path()
    issuance = build_preview_issuance(lines_data, doc_type)
    # 宛名が空の領収書は簡易インボイスの紙面になるので、仮の宛名を入れる
    issuance.recipient_organization = "（事業所名）"
    if doc_type == "invoice":
        from app.services.pdf.invoice_pdf import generate_invoice_pdf
        generate_invoice_pdf(issuance, company, path, bank, seal_image=seal)
    else:
        from app.services.pdf.receipt_pdf import (
            generate_receipt_pdf, generate_receipts_a4_pdf,
        )
        generate = generate_receipts_a4_pdf if receipt_a4 else generate_receipt_pdf
        generate(issuance if not receipt_a4 else [issuance], company, path,
                 seal_image=seal, include_copy=receipt_include_copy)
    from app.services.print_service import open_pdf
    open_pdf(path)
    return path
