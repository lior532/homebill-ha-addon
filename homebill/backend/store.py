"""Transactional accounting, authorization and audit storage. Money is integer agorot."""
from __future__ import annotations

import hashlib
import base64
import binascii
import calendar
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def six_months_later(value):
    month_index = value.year * 12 + value.month - 1 + 6
    year, month_zero = divmod(month_index, 12)
    return value.replace(year=year, month=month_zero + 1,
                         day=min(value.day, calendar.monthrange(year, month_zero + 1)[1]))


def uid():
    return uuid.uuid4().hex


def text(value, label, limit=120):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise Problem(f"יש להזין {label} באורך 1–{limit} תווים")
    return value.strip()


def month(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}", value):
        raise Problem("חודש לא תקין")
    try:
        date.fromisoformat(value + "-01")
    except ValueError:
        raise Problem("חודש לא תקין") from None
    return value


def day(value):
    try:
        parsed = date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        parsed = None
    if parsed is None or parsed.isoformat() != value:
        raise Problem("תאריך לא תקין")
    return value


def amount(value):
    if type(value) is not int or not 0 < value <= 100_000_000:
        raise Problem("יש להזין סכום חיובי של עד מיליון שקלים, באגורות שלמות")
    return value


def split(cents, members):
    if not members or len(set(members)) != len(members):
        raise Problem("רשימת משתתפים לא תקינה")
    base, remainder = divmod(cents, len(members))
    return {p: base + (i < remainder) for i, p in enumerate(members)}


def settlement(expenses, payments, members):
    people = list(dict.fromkeys(members + [p for e in expenses for p in e["parts"]]
                                + [e["payer_id"] for e in expenses]
                                + [p for t in payments for p in (t["from_id"], t["to_id"])]))
    paid = dict.fromkeys(people, 0)
    shares = dict.fromkeys(people, 0)
    for e in expenses:
        paid[e["payer_id"]] += e["amount"]
        for person, share in e["parts"].items():
            shares[person] += share
    before = {p: paid[p] - shares[p] for p in people}
    balances = before.copy()
    for t in payments:
        balances[t["from_id"]] += t["amount"]
        balances[t["to_id"]] -= t["amount"]
    debts = [[p, -v] for p, v in balances.items() if v < 0]
    credits = [[p, v] for p, v in balances.items() if v > 0]
    transfers, i, j = [], 0, 0
    while i < len(debts) and j < len(credits):
        cents = min(debts[i][1], credits[j][1])
        transfers.append({"from_id": debts[i][0], "to_id": credits[j][0], "amount": cents})
        debts[i][1] -= cents
        credits[j][1] -= cents
        i += debts[i][1] == 0
        j += credits[j][1] == 0
    assert sum(balances.values()) == 0
    return {"total": sum(e["amount"] for e in expenses), "paid": paid, "shares": shares,
            "before": before, "balances": balances, "transfers": transfers, "people": people}


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, guest INTEGER NOT NULL DEFAULT 0,
 created_by TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS groups (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, admin_id TEXT NOT NULL REFERENCES users(id),
 private INTEGER NOT NULL DEFAULT 1, revision INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS members (
 group_id TEXT NOT NULL REFERENCES groups(id), user_id TEXT NOT NULL REFERENCES users(id),
 active INTEGER NOT NULL DEFAULT 1, position INTEGER NOT NULL,
 PRIMARY KEY(group_id,user_id));
CREATE TABLE IF NOT EXISTS months (
 group_id TEXT NOT NULL REFERENCES groups(id), month TEXT NOT NULL, closed INTEGER NOT NULL,
 actor_id TEXT NOT NULL REFERENCES users(id), updated_at TEXT NOT NULL,
 PRIMARY KEY(group_id,month));
CREATE TABLE IF NOT EXISTS expenses (
 id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id), month TEXT NOT NULL,
 name TEXT NOT NULL, date TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0),
 payer_id TEXT NOT NULL REFERENCES users(id), members_json TEXT NOT NULL, parts_json TEXT NOT NULL,
 creator_id TEXT NOT NULL REFERENCES users(id), editor_id TEXT NOT NULL REFERENCES users(id),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS expenses_month ON expenses(group_id,month);
CREATE TABLE IF NOT EXISTS payments (
 id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id), month TEXT NOT NULL,
 from_id TEXT NOT NULL REFERENCES users(id), to_id TEXT NOT NULL REFERENCES users(id),
 amount INTEGER NOT NULL CHECK(amount>0), date TEXT NOT NULL,
 creator_id TEXT NOT NULL REFERENCES users(id), created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS payments_month ON payments(group_id,month);
CREATE TABLE IF NOT EXISTS audit (
 id INTEGER PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id), actor_id TEXT NOT NULL,
 action TEXT NOT NULL, record_id TEXT, detail TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests (
 actor_id TEXT NOT NULL, request_id TEXT NOT NULL, payload_hash TEXT NOT NULL,
 result_json TEXT NOT NULL, PRIMARY KEY(actor_id,request_id));
CREATE TABLE IF NOT EXISTS profiles (
 user_id TEXT PRIMARY KEY REFERENCES users(id), nickname TEXT NOT NULL,
 person_entity TEXT UNIQUE, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deleted_expenses (
 expense_id TEXT PRIMARY KEY REFERENCES expenses(id), actor_id TEXT NOT NULL REFERENCES users(id),
 deleted_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS receipts (
 expense_id TEXT PRIMARY KEY REFERENCES expenses(id), file_id TEXT NOT NULL UNIQUE,
 mime TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
"""


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.receipts_dir = Path(path).parent / "receipts"
        self.receipts_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise RuntimeError("Database schema is newer than this HomeBill version")
            db.executescript(SCHEMA)
            db.execute("PRAGMA user_version=1")

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=15000")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def login(self, user_id, name):
        if not re.fullmatch(r"[a-f0-9]{32}", user_id or ""):
            raise Problem("לא זוהה חשבון Home Assistant. יש לפתוח דרך הממשק שלו", 401)
        name = text(name or "משתמש " + user_id[:6], "שם משתמש", 120)
        with self.connect(write=True) as db:
            existing = db.execute("SELECT guest FROM users WHERE id=?", (user_id,)).fetchone()
            if existing and existing["guest"]:
                raise Problem("מזהה משתמש מתנגש עם משתתף קיים", 409)
            db.execute("INSERT INTO users(id,name,created_at) VALUES(?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET name=excluded.name", (user_id, name, now()))
        return user_id

    def profile_save(self, actor, nickname, entity, verified_user_id):
        """Attach only the signed-in account to a server-verified HA person."""
        nickname = text(nickname, "כינוי", 60)
        if not isinstance(entity, str) or not re.fullmatch(r"person\.[a-z0-9_]+", entity):
            raise Problem("יש לבחור ישות Person תקינה")
        if not isinstance(verified_user_id,str) or not re.fullmatch(r"[a-f0-9]{32}",verified_user_id):
            raise Problem("לישות Person לא משויך חשבון Home Assistant")
        with self.connect(write=True) as db:
            if not db.execute("SELECT 1 FROM users WHERE id=? AND guest=0", (actor,)).fetchone():
                raise Problem("נדרשת כניסה", 401)
            existing=db.execute("SELECT person_entity FROM profiles WHERE user_id=?",(verified_user_id,)).fetchone()
            if existing and verified_user_id != actor:
                raise Problem("כבר קיים פרופיל לחשבון הזה; רק בעל החשבון יכול לשנות אותו",403)
            conflict = db.execute("SELECT user_id FROM profiles WHERE person_entity=? AND user_id<>?", (entity, verified_user_id)).fetchone()
            if conflict:
                raise Problem("ישות זו כבר משויכת לפרופיל אחר", 409)
            db.execute("INSERT OR IGNORE INTO users(id,name,created_at) VALUES(?,?,?)",(verified_user_id,nickname,now()))
            db.execute("INSERT INTO profiles VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET nickname=excluded.nickname,person_entity=excluded.person_entity,updated_at=excluded.updated_at", (verified_user_id,nickname,entity,now()))
        return {"id":verified_user_id,"name":nickname,"person_entity":entity}

    def guest_create(self, actor, nickname, request_id):
        nickname = text(nickname, "כינוי", 60)
        try:
            uuid.UUID(request_id)
        except (ValueError, TypeError, AttributeError):
            raise Problem("חסר מזהה פעולה תקין") from None
        payload_hash = hashlib.sha256(json.dumps({"kind":"profile_guest", "nickname":nickname},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        with self.connect(write=True) as db:
            if not db.execute("SELECT 1 FROM users WHERE id=? AND guest=0", (actor,)).fetchone():
                raise Problem("נדרשת כניסה", 401)
            cached=db.execute("SELECT payload_hash,result_json FROM requests WHERE actor_id=? AND request_id=?",(actor,request_id)).fetchone()
            if cached:
                if cached["payload_hash"] != payload_hash:
                    raise Problem("מזהה הפעולה כבר שימש לבקשה שונה",409)
                return json.loads(cached["result_json"])
            person = "guest-" + uid()
            db.execute("INSERT INTO users(id,name,guest,created_by,created_at) VALUES(?,?,1,?,?)", (person,nickname,actor,now()))
            result={"id":person,"name":nickname,"guest":True}
            db.execute("INSERT INTO requests VALUES(?,?,?,?)",(actor,request_id,payload_hash,json.dumps(result)))
        return result

    def active(self, db, group_id):
        return [r[0] for r in db.execute("SELECT user_id FROM members WHERE group_id=? AND active=1 "
                                        "ORDER BY position,user_id", (group_id,))]

    def authorize(self, db, actor, group_id, role="view"):
        group = db.execute("SELECT * FROM groups WHERE id=?", (group_id,)).fetchone()
        if group is None:
            raise Problem("הקבוצה לא נמצאה או שאין לך גישה אליה", 404)
        is_member = actor in self.active(db, group_id)
        if group["private"] and not is_member:
            raise Problem("הקבוצה לא נמצאה או שאין לך גישה אליה", 404)
        if role == "member" and not is_member or role == "admin" and group["admin_id"] != actor:
            raise Problem("אין הרשאה לבצע את הפעולה בקבוצה הזאת", 403)
        return dict(group)

    def group_info(self, db, actor, row):
        data = dict(row)
        data["private"] = bool(data["private"])
        data["members"] = self.active(db, data["id"])
        data["is_member"] = actor in data["members"]
        data["is_admin"] = actor == data["admin_id"]
        return data

    def bootstrap(self, actor):
        with self.connect() as db:
            user = db.execute("SELECT u.id,COALESCE(p.nickname,u.name) AS name,p.person_entity FROM users u LEFT JOIN profiles p ON p.user_id=u.id WHERE u.id=?", (actor,)).fetchone()
            if user is None:
                raise Problem("נדרשת כניסה", 401)
            groups = [self.group_info(db, actor, g) for g in db.execute(
                "SELECT g.* FROM groups g WHERE private=0 OR EXISTS(SELECT 1 FROM members m "
                "WHERE m.group_id=g.id AND m.user_id=? AND m.active=1) ORDER BY created_at,id", (actor,))]
            users = [dict(u) for u in db.execute("SELECT u.id,COALESCE(p.nickname,u.name) AS name,u.guest FROM users u LEFT JOIN profiles p ON p.user_id=u.id WHERE u.guest=0 ORDER BY u.created_at,u.id")]
            return {"user": dict(user), "groups": groups, "users": users, "version": "0.5.13"}

    def records(self, db, group_id, target_month):
        expenses = []
        for row in db.execute("SELECT e.* FROM expenses e WHERE e.group_id=? AND e.month=? AND NOT EXISTS (SELECT 1 FROM deleted_expenses d WHERE d.expense_id=e.id) ORDER BY e.date DESC,e.created_at DESC,e.id", (group_id, target_month)):
            e = dict(row)
            e["members"] = json.loads(e.pop("members_json"))
            e["parts"] = json.loads(e.pop("parts_json"))
            receipt = db.execute("SELECT created_at,expires_at FROM receipts WHERE expense_id=? AND expires_at>?", (e["id"], now())).fetchone()
            e["receipt"] = dict(receipt) if receipt else None
            expenses.append(e)
        payments = [dict(row) for row in db.execute(
            "SELECT * FROM payments WHERE group_id=? AND month=? ORDER BY created_at,id", (group_id, target_month))]
        return expenses, payments

    def receipt(self, actor, expense_id):
        with self.connect() as db:
            row = db.execute("SELECT r.*,e.group_id FROM receipts r JOIN expenses e ON e.id=r.expense_id WHERE e.id=? AND r.expires_at>? AND NOT EXISTS (SELECT 1 FROM deleted_expenses d WHERE d.expense_id=e.id)", (expense_id, now())).fetchone()
            if not row:
                raise Problem("החשבונית לא נמצאה", 404)
            self.authorize(db, actor, row["group_id"])
            path = self.receipts_dir / row["file_id"]
            try:
                return path.read_bytes(), row["mime"]
            except FileNotFoundError:
                raise Problem("החשבונית לא נמצאה", 404) from None

    def cleanup_receipts(self):
        """Delete expired photos, and recover orphaned files left by interrupted writes."""
        cutoff = now()
        with self.connect(write=True) as db:
            rows = db.execute("SELECT r.expense_id,r.file_id FROM receipts r WHERE r.expires_at<=? OR EXISTS (SELECT 1 FROM deleted_expenses d WHERE d.expense_id=r.expense_id)", (cutoff,)).fetchall()
            for row in rows:
                try:
                    (self.receipts_dir / row["file_id"]).unlink(missing_ok=True)
                except OSError:
                    continue
                db.execute("DELETE FROM receipts WHERE expense_id=?", (row["expense_id"],))
            referenced = {row[0] for row in db.execute("SELECT file_id FROM receipts")}
            stale = datetime.now(timezone.utc).timestamp() - 3600
            for path in self.receipts_dir.iterdir():
                if re.fullmatch(r"[a-f0-9]{32}", path.name) and path.name not in referenced:
                    try:
                        if path.is_file() and path.stat().st_mtime < stale:
                            path.unlink(missing_ok=True)
                    except OSError:
                        continue

    def save_receipt(self, db, expense_id, value):
        if not isinstance(value, str) or len(value) > 7_000_000:
            raise Problem("תמונת החשבונית גדולה מדי. הגודל המרבי הוא 5MB", 413)
        try:
            data = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError):
            raise Problem("תמונת החשבונית אינה תקינה") from None
        if not data or len(data) > 5 * 1024 * 1024:
            raise Problem("תמונת החשבונית גדולה מדי. הגודל המרבי הוא 5MB", 413)
        if data.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            mime = "image/webp"
        else:
            raise Problem("ניתן לצרף תמונת JPG, PNG או WebP בלבד")
        created = datetime.now(timezone.utc).replace(microsecond=0)
        expiration = six_months_later(created)
        file_id = uid()
        path = self.receipts_dir / file_id
        with path.open("xb") as file:
            file.write(data)
        db.execute("INSERT INTO receipts VALUES(?,?,?,?,?) ON CONFLICT(expense_id) DO UPDATE SET file_id=excluded.file_id,mime=excluded.mime,created_at=excluded.created_at,expires_at=excluded.expires_at", (expense_id, file_id, mime, created.isoformat(timespec="seconds"), expiration.isoformat(timespec="seconds")))

    def detail(self, actor, group_id, target_month):
        month(target_month)
        with self.connect() as db:
            group = self.authorize(db, actor, group_id)
            expenses, payments = self.records(db, group_id, target_month)
            status = db.execute("SELECT * FROM months WHERE group_id=? AND month=?", (group_id, target_month)).fetchone()
            totals = settlement(expenses, payments, self.active(db, group_id))
            people = totals["people"]
            users = [dict(db.execute("SELECT u.id,COALESCE(p.nickname,u.name) AS name,u.guest FROM users u LEFT JOIN profiles p ON p.user_id=u.id WHERE u.id=?", (person,)).fetchone()) for person in people]
            return {"group": self.group_info(db, actor, group), "month": target_month,
                    "status": dict(status) if status else {"closed": False},
                    "expenses": expenses, "payments": payments, "totals": totals, "users": users}

    def audit(self, actor, group_id):
        with self.connect() as db:
            self.authorize(db, actor, group_id, "member")
            return [dict(r) for r in db.execute("SELECT * FROM audit WHERE group_id=? ORDER BY id DESC LIMIT 200", (group_id,))]

    def assert_open(self, db, group_id, target_month):
        row = db.execute("SELECT closed FROM months WHERE group_id=? AND month=?", (group_id, month(target_month))).fetchone()
        if row and row[0]:
            raise Problem("החודש סגור. רק מנהל הקבוצה יכול לפתוח אותו מחדש", 409)

    def command(self, actor, body):
        if not isinstance(body, dict):
            raise Problem("בקשה לא תקינה")
        request_id = body.get("request_id")
        try:
            uuid.UUID(request_id)
        except (ValueError, TypeError, AttributeError):
            raise Problem("חסר מזהה פעולה תקין") from None
        action = body.get("action")
        data = body.get("data", {})
        if not isinstance(data, dict):
            raise Problem("נתוני פעולה לא תקינים")
        roles = {"group.update": "admin", "member.add": "admin", "member.remove": "admin",
                 "guest.add": "admin", "expense.add": "member", "expense.update": "member", "expense.delete": "member",
                 "month.close": "admin", "month.reopen": "admin", "payment.add": "member"}
        if action not in roles and action != "group.create":
            raise Problem("פעולה לא מוכרת")
        payload_hash = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        group_id = body.get("group_id")
        with self.connect(write=True) as db:
            if db.execute("SELECT 1 FROM users WHERE id=? AND guest=0", (actor,)).fetchone() is None:
                raise Problem("נדרשת כניסה", 401)
            group = self.authorize(db, actor, group_id, roles[action]) if action != "group.create" else None
            cached = db.execute("SELECT * FROM requests WHERE actor_id=? AND request_id=?", (actor, request_id)).fetchone()
            if cached:
                if cached["payload_hash"] != payload_hash:
                    raise Problem("מזהה הפעולה כבר שימש לבקשה שונה", 409)
                return json.loads(cached["result_json"])
            if group and (type(body.get("revision")) is not int or body["revision"] != group["revision"]):
                raise Problem("הקבוצה עודכנה בינתיים. יש לרענן ולנסות שוב", 409)
            record_id, detail = None, {}
            if action == "group.create":
                name = text(data.get("name"), "שם קבוצה", 60)
                supplied = data.get("members", [])
                if not isinstance(supplied, list) or any(not isinstance(p, str) for p in supplied) or len(supplied) > 100:
                    raise Problem("רשימת משתתפים לא תקינה")
                members = list(dict.fromkeys([actor] + supplied))
                # Only registered accounts can be selected from the global directory.
                directory = {u["id"] for u in self._directory(db, actor)}
                if not set(members) <= directory:
                    raise Problem("אחד המשתתפים אינו זמין")
                if type(data.get("private", True)) is not bool:
                    raise Problem("הגדרת פרטיות לא תקינה")
                guests = data.get("guests", [])
                if not isinstance(guests, list) or len(members) + len(guests) > 100:
                    raise Problem("רשימת משתתפים לא תקינה")
                guest_names = [text(g, "שם אורח", 60) for g in guests]
                group_id = uid()
                db.execute("INSERT INTO groups(id,name,admin_id,private,created_at) VALUES(?,?,?,?,?)", (group_id, name, actor, data.get("private", True), now()))
                for guest_name in guest_names:
                    person = "guest-" + uid()
                    db.execute("INSERT INTO users(id,name,guest,created_by,created_at) VALUES(?,?,1,?,?)", (person, guest_name, actor, now()))
                    members.append(person)
                db.executemany("INSERT INTO members(group_id,user_id,position) VALUES(?,?,?)", [(group_id, p, i) for i, p in enumerate(members)])
                detail = {"name": name, "members": members, "private": data.get("private", True)}
            elif action == "group.update":
                name = text(data.get("name"), "שם קבוצה", 60)
                if type(data.get("private")) is not bool:
                    raise Problem("הגדרת פרטיות לא תקינה")
                db.execute("UPDATE groups SET name=?,private=? WHERE id=?", (name, data["private"], group_id))
                detail = {"before": {"name": group["name"], "private": bool(group["private"])}, "after": data}
            elif action in ("member.add", "member.remove", "guest.add"):
                person = data.get("user_id")
                if action == "guest.add":
                    name = text(data.get("name"), "שם משתתף", 60)
                    person = "guest-" + uid()
                    db.execute("INSERT INTO users VALUES(?,?,1,?,?)", (person, name, actor, now()))
                elif not isinstance(person, str):
                    raise Problem("משתתף לא תקין")
                active = self.active(db, group_id)
                if action == "member.remove":
                    if person == group["admin_id"]:
                        raise Problem("לא ניתן להסיר את מנהל הקבוצה")
                    if person not in active:
                        raise Problem("המשתתף כבר אינו בקבוצה", 409)
                    db.execute("UPDATE members SET active=0 WHERE group_id=? AND user_id=?", (group_id, person))
                else:
                    directory = {u["id"] for u in self._directory(db, actor)}
                    if action == "member.add" and person not in directory:
                        raise Problem("המשתתף אינו זמין")
                    if person in active or len(active) >= 100:
                        raise Problem("המשתתף כבר בקבוצה או שהקבוצה מלאה", 409)
                    position = db.execute("SELECT COALESCE(MAX(position),-1)+1 FROM members WHERE group_id=?", (group_id,)).fetchone()[0]
                    db.execute("INSERT INTO members VALUES(?,?,1,?) ON CONFLICT(group_id,user_id) DO UPDATE SET active=1", (group_id, person, position))
                record_id, detail = person, {"user_id": person}
            elif action in ("expense.add", "expense.update"):
                date_value, target_month = day(data.get("date")), month(data.get("month"))
                if date_value[:7] != target_month:
                    raise Problem("התאריך חייב להיות בחודש הנבחר")
                self.assert_open(db, group_id, target_month)
                name, cents = text(data.get("name"), "שם הוצאה"), amount(data.get("amount"))
                payer = data.get("payer_id")
                current = self.active(db, group_id)
                existing = None
                if action == "expense.update":
                    existing = db.execute("SELECT e.* FROM expenses e WHERE e.id=? AND e.group_id=? AND NOT EXISTS (SELECT 1 FROM deleted_expenses d WHERE d.expense_id=e.id)", (data.get("id"), group_id)).fetchone()
                    if not existing:
                        raise Problem("ההוצאה לא נמצאה", 404)
                    if existing["month"] != target_month:
                        raise Problem("אין להעביר הוצאה לחודש אחר באמצעות עריכה")
                if payer not in current and (not existing or payer != existing["payer_id"]):
                    raise Problem("יש לבחור משלם פעיל בקבוצה")
                members = json.loads(existing["members_json"]) if existing else current
                parts = split(cents, members)
                stamp = now()
                if existing:
                    record_id = existing["id"]
                    db.execute("UPDATE expenses SET name=?,date=?,amount=?,payer_id=?,parts_json=?,editor_id=?,updated_at=? WHERE id=?",
                               (name, date_value, cents, payer, json.dumps(parts), actor, stamp, record_id))
                else:
                    record_id = uid()
                    db.execute("INSERT INTO expenses VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (record_id, group_id, target_month, name, date_value, cents, payer, json.dumps(members), json.dumps(parts), actor, actor, stamp, stamp))
                if data.get("receipt") is not None:
                    self.save_receipt(db, record_id, data["receipt"])
                elif data.get("remove_receipt") is True:
                    db.execute("DELETE FROM receipts WHERE expense_id=?", (record_id,))
                detail = {"before": dict(existing) if existing else None, "after": {"name": name, "date": date_value, "amount": cents, "payer_id": payer, "parts": parts}}
            elif action == "expense.delete":
                existing=db.execute("SELECT e.* FROM expenses e WHERE e.id=? AND e.group_id=? AND NOT EXISTS (SELECT 1 FROM deleted_expenses d WHERE d.expense_id=e.id)",(data.get("id"),group_id)).fetchone()
                if not existing:
                    raise Problem("ההוצאה לא נמצאה או שכבר נמחקה",404)
                self.assert_open(db,group_id,existing["month"])
                record_id=existing["id"]
                db.execute("INSERT INTO deleted_expenses VALUES(?,?,?)",(record_id,actor,now()))
                detail={"before":dict(existing),"month":existing["month"]}
            elif action in ("month.close", "month.reopen"):
                target_month = month(data.get("month"))
                closed = action == "month.close"
                existing = db.execute("SELECT closed FROM months WHERE group_id=? AND month=?", (group_id, target_month)).fetchone()
                if bool(existing and existing[0]) == closed:
                    raise Problem("מצב החודש כבר השתנה. יש לרענן", 409)
                db.execute("INSERT INTO months VALUES(?,?,?,?,?) ON CONFLICT(group_id,month) DO UPDATE SET closed=excluded.closed,actor_id=excluded.actor_id,updated_at=excluded.updated_at", (group_id, target_month, closed, actor, now()))
                detail = {"month": target_month, "closed": closed}
            elif action == "payment.add":
                target_month, cents = month(data.get("month")), amount(data.get("amount"))
                date_value = day(data.get("date"))
                sender, receiver = data.get("from_id"), data.get("to_id")
                expenses, payments = self.records(db, group_id, target_month)
                balances = settlement(expenses, payments, self.active(db, group_id))["balances"]
                if sender == receiver or sender not in balances or receiver not in balances:
                    raise Problem("יש לבחור מעביר ומקבל שונים מתוך ההתחשבנות")
                maximum = min(max(0, -balances[sender]), max(0, balances[receiver]))
                if cents > maximum:
                    raise Problem("הסכום גבוה מהחוב שנותר בין המשתתפים", 409)
                record_id = uid()
                db.execute("INSERT INTO payments VALUES(?,?,?,?,?,?,?,?,?)", (record_id, group_id, target_month, sender, receiver, cents, date_value, actor, now()))
                detail = {"month": target_month, "from_id": sender, "to_id": receiver, "amount": cents, "date": date_value}
            if action != "group.create":
                db.execute("UPDATE groups SET revision=revision+1 WHERE id=?", (group_id,))
            db.execute("INSERT INTO audit(group_id,actor_id,action,record_id,detail,created_at) VALUES(?,?,?,?,?,?)", (group_id, actor, action, record_id, json.dumps(detail, ensure_ascii=False), now()))
            revision = db.execute("SELECT revision FROM groups WHERE id=?", (group_id,)).fetchone()[0]
            result = {"group_id": group_id, "record_id": record_id, "revision": revision}
            db.execute("INSERT INTO requests VALUES(?,?,?,?)", (actor, request_id, payload_hash, json.dumps(result)))
            return result

    def _directory(self, db, actor):
        """Global directory contains only registered accounts."""
        return [dict(u) for u in db.execute("SELECT id,name,guest,created_by FROM users WHERE guest=0")]
