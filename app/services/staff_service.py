# app/services/staff_service.py
import hashlib
import hmac
import secrets
from sqlalchemy.orm import Session
from app.database.models import Staff

_MAX_ADMINS = 2
MIN_PASSWORD_LENGTH = 8


def _hash_password(raw: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", raw.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}:{h.hex()}"


def _check_password(raw: str, stored: str) -> bool:
    try:
        salt, hashed = stored.split(":", 1)
        h = hashlib.pbkdf2_hmac("sha256", raw.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return hmac.compare_digest(h.hex(), hashed)
    except Exception:
        return False


def create_staff(session: Session, name: str,
                 supervisor_id: int | None = None,
                 is_department_head: bool = False,
                 email: str = "",
                 supervisor2_id: int | None = None) -> Staff:
    staff = Staff(name=name, supervisor_id=supervisor_id,
                  supervisor2_id=supervisor2_id,
                  is_department_head=is_department_head,
                  email=email or None)
    session.add(staff)
    session.commit()
    session.refresh(staff)
    return staff


def get_staff(session: Session, staff_id: int) -> Staff | None:
    return session.get(Staff, staff_id)


def get_active_staff(session: Session) -> list[Staff]:
    return session.query(Staff).filter_by(is_active=True).order_by(Staff.name).all()


def get_all_staff(session: Session) -> list[Staff]:
    return session.query(Staff).order_by(Staff.name).all()


def deactivate_staff(session: Session, staff_id: int) -> None:
    staff = session.get(Staff, staff_id)
    if staff:
        staff.is_active = False
        session.commit()


def reactivate_staff(session: Session, staff_id: int) -> None:
    staff = session.get(Staff, staff_id)
    if staff:
        staff.is_active = True
        session.commit()


def update_staff_name(session: Session, staff_id: int, name: str) -> Staff:
    staff = session.get(Staff, staff_id)
    staff.name = name
    session.commit()
    return staff


def update_staff(session: Session, staff_id: int, name: str,
                 supervisor_id: int | None = None,
                 is_department_head: bool = False,
                 email: str = "",
                 supervisor2_id: int | None = None) -> Staff:
    staff = session.get(Staff, staff_id)
    staff.name = name
    staff.supervisor_id = supervisor_id
    staff.supervisor2_id = supervisor2_id
    staff.is_department_head = is_department_head
    staff.email = email.strip() or None
    session.commit()
    return staff


def get_department_heads(session: Session) -> list[Staff]:
    return (session.query(Staff)
            .filter_by(is_department_head=True, is_active=True)
            .order_by(Staff.name)
            .all())


def get_supervisor_emails(session: Session, staff_id: int | None) -> list[str]:
    """職員の担当所属長（最大2人）のメールアドレス。重複と未登録は除く。"""
    staff = session.get(Staff, staff_id) if staff_id else None
    if staff is None:
        return []
    emails: list[str] = []
    for supervisor_id in (staff.supervisor_id, staff.supervisor2_id):
        supervisor = session.get(Staff, supervisor_id) if supervisor_id else None
        email = (supervisor.email or "").strip() if supervisor else ""
        if email and email not in emails:
            emails.append(email)
    return emails


EXPORT_HEADERS = ["ID", "氏名", "メール", "所属長", "担当所属長", "担当所属長2"]


def export_staff_to_excel(session: Session, file_path: str) -> int:
    """有効な職員を、そのまま取り込み直せる形の Excel に出力する。件数を返す。

    パスワードと管理者の設定は出力しない。
    """
    import openpyxl

    names = {s.id: s.name for s in session.query(Staff).all()}
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "職員"
    sheet.append(EXPORT_HEADERS)
    staff_list = get_active_staff(session)
    for staff in staff_list:
        sheet.append([
            staff.id, staff.name, staff.email or "",
            "○" if staff.is_department_head else "",
            names.get(staff.supervisor_id, ""),
            names.get(staff.supervisor2_id, ""),
        ])
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"      # 「=」で始まっても数式にしない
    for letter, width in zip("ABCDEF", (6, 18, 30, 8, 18, 18), strict=True):
        sheet.column_dimensions[letter].width = width
    sheet.freeze_panes = "C2"
    book.save(file_path)
    return len(staff_list)


_IMPORT_KEYS = {
    "id":     {"id", "職員id"},
    "name":   {"氏名", "名前", "name"},
    "email":  {"メール", "メールアドレス", "email"},
    "head":   {"所属長", "所属長フラグ", "is_head"},
    "sup":    {"担当所属長", "上司", "supervisor"},
    "sup2":   {"担当所属長2", "担当所属長２", "supervisor2"},
}


def _read_staff_rows(file_path: str) -> list[dict]:
    """ファイルの各行を {項目: 値} にする。列が無い項目はキーを持たない。"""
    import csv
    import pathlib

    def _text(value) -> str:
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return "" if value is None else str(value).strip()

    if pathlib.Path(file_path).suffix.lower() in (".xlsx", ".xls"):
        import openpyxl
        book = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        table = [list(r) for r in book.active.iter_rows(values_only=True)]
        book.close()
    else:
        try:
            with open(file_path, encoding="utf-8-sig", newline="") as f:
                table = list(csv.reader(f))
        except UnicodeDecodeError:        # Excel で保存し直した CSV
            with open(file_path, encoding="cp932", newline="") as f:
                table = list(csv.reader(f))
    if not table:
        return []

    columns = {}
    for index, header in enumerate(table[0]):
        label = _text(header).lower().replace(" ", "")
        for field, keys in _IMPORT_KEYS.items():
            if label in keys:
                columns[field] = index
    if "name" not in columns:
        raise ValueError("「氏名」の列がありません。")
    rows = []
    for number, values in enumerate(table[1:], start=2):
        row = {field: _text(values[i]) if i < len(values) else ""
               for field, i in columns.items()}
        if any(row.values()):
            row["line"] = number
            rows.append(row)
    return rows


def import_staff_from_csv(session: Session, file_path: str) -> tuple[int, int]:
    """CSV / Excel から職員を追加・更新する。

    ID があれば ID で、無ければ氏名で既存の職員を探し、見つかれば上書きする。
    ファイルに列が無い項目は変えない。ファイルに無い職員は削除しない。
    誤りがあれば ValueError にして、何も変更しない。

    対応ヘッダー: ID / 氏名 / メール / 所属長（○で ON）/ 担当所属長 / 担当所属長2

    Returns: (追加件数, 更新件数)
    """
    rows = _read_staff_rows(file_path)
    try:
        result = _apply_staff_rows(session, rows)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise


def _apply_staff_rows(session: Session, rows: list[dict]) -> tuple[int, int]:
    everyone = session.query(Staff).all()
    by_id = {s.id: s for s in everyone}
    by_name = {s.name: s for s in everyone}

    def _values(staff):
        return (staff.name, staff.email or "", bool(staff.is_department_head),
                staff.supervisor_id, staff.supervisor2_id)

    before = {s.id: _values(s) for s in everyone}
    targets: list[tuple[Staff, dict]] = []
    added: list[Staff] = []
    seen: set[int] = set()
    for row in rows:
        line, name = row["line"], row["name"]
        if not name:
            raise ValueError(f"{line}行目：氏名が空欄です。")
        if row.get("id"):
            staff = by_id.get(int(row["id"])) if row["id"].isdigit() else None
            if staff is None:
                raise ValueError(
                    f"{line}行目：ID {row['id']} の職員はいません。"
                    "新しい職員はIDを空欄にしてください。")
        else:
            staff = by_name.get(name)
        if staff is None:
            staff = Staff(name=name, is_department_head=False)
            session.add(staff)
            session.flush()
            by_name[name] = staff
            added.append(staff)
        if staff.id in seen:
            raise ValueError(f"{line}行目：同じ職員の行が重複しています（{name}）。")
        seen.add(staff.id)
        targets.append((staff, row))

    for staff, row in targets:
        staff.name = row["name"]
        if "email" in row:
            staff.email = row["email"] or None
        if "head" in row:
            staff.is_department_head = row["head"].lower() in (
                "○", "〇", "1", "true", "yes", "はい")

    # 担当所属長は、全員の氏名が確定してから氏名で引く
    final: dict[str, list[Staff]] = {}
    for staff in [*everyone, *added]:
        final.setdefault(staff.name, []).append(staff)
    for staff, row in targets:
        if len(final[staff.name]) > 1:
            raise ValueError(f"{row['line']}行目：氏名が重複しています（{staff.name}）。")
        for key, attribute in (("sup", "supervisor_id"), ("sup2", "supervisor2_id")):
            if key not in row:
                continue
            boss_name = row[key]
            current = by_id.get(getattr(staff, attribute))
            if current is not None and current.name == boss_name:
                continue
            matches = final.get(boss_name, [])
            if boss_name and len(matches) != 1:
                raise ValueError(
                    f"{row['line']}行目：担当所属長「{boss_name}」が特定できません。")
            setattr(staff, attribute, matches[0].id if boss_name else None)

    updated = sum(1 for staff, _ in targets
                  if staff.id in before and _values(staff) != before[staff.id])
    return len(added), updated


# ── パスワード管理 ────────────────────────────────────────

def set_password(session: Session, staff_id: int, raw_password: str) -> None:
    """パスワードをハッシュ化して保存する。"""
    if len(raw_password or "") < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"パスワードは{MIN_PASSWORD_LENGTH}文字以上で設定してください。")
    staff = session.get(Staff, staff_id)
    if staff:
        staff.password_hash = _hash_password(raw_password)
        session.commit()


def verify_password(session: Session, staff_id: int, raw_password: str) -> bool:
    """パスワードを照合する。"""
    staff = session.get(Staff, staff_id)
    if not staff or not staff.password_hash:
        return False
    return _check_password(raw_password, staff.password_hash)


def reset_password(session: Session, staff_id: int) -> None:
    """パスワードをリセット（NULL）する。次回ログイン時に再設定を求める。"""
    staff = session.get(Staff, staff_id)
    if staff:
        staff.password_hash = None
        session.commit()


# ── 管理者管理 ────────────────────────────────────────────

def count_admins(session: Session) -> int:
    return session.query(Staff).filter_by(is_admin=True, is_active=True).count()


def has_any_admin(session: Session) -> bool:
    return count_admins(session) > 0


def set_admin(session: Session, staff_id: int, is_admin: bool) -> None:
    """管理者フラグを設定する。管理者は最大2名まで。"""
    if is_admin and count_admins(session) >= _MAX_ADMINS:
        raise ValueError(f"管理者は最大{_MAX_ADMINS}名まで設定できます。")
    staff = session.get(Staff, staff_id)
    if staff:
        staff.is_admin = is_admin
        session.commit()


def set_department_head(session: Session, staff_id: int,
                        is_department_head: bool) -> None:
    staff = session.get(Staff, staff_id)
    if staff:
        staff.is_department_head = is_department_head
        session.commit()


def update_staff_email(session: Session, staff_id: int, email: str) -> None:
    staff = session.get(Staff, staff_id)
    if staff:
        staff.email = email.strip() or None
        session.commit()
