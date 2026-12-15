import concurrent.futures
import base64
import http.client
import json
import tempfile
import threading
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import patch
from pathlib import Path

from backend.store import Problem, Store, settlement, split, six_months_later
from backend.server import Server

A, B, C, D = (c * 32 for c in "abcd")


class AccountingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "homebill.db"
        self.store = Store(self.path)
        for person, name in [(A, "אחד"), (B, "שתיים"), (C, "שלוש"), (D, "ארבע")]:
            self.store.login(person, name)
        self.group = self.command("group.create", {"name": "הדירה", "members": [B, C], "private": True})["group_id"]

    def tearDown(self):
        self.tmp.cleanup()

    def detail(self, actor=A, group=None, month="2026-12"):
        return self.store.detail(actor, group or self.group, month)

    def body(self, action, data, actor=A, group=None):
        body = {"request_id": str(uuid.uuid4()), "action": action, "data": data}
        if action != "group.create":
            body.update(group_id=group or self.group, revision=self.detail(actor, group)["group"]["revision"])
        return body

    def command(self, action, data, actor=A, group=None):
        return self.store.command(actor, self.body(action, data, actor, group))

    def expense(self, payer, cents, actor=A, month="2026-12", group=None):
        return self.command("expense.add", {"month": month, "date": month + "-05", "amount": cents, "name": "קניות", "payer_id": payer}, actor, group)

    def example(self):
        for p, cents in [(A, 60000), (B, 24000), (C, 6000)]:
            self.expense(p, cents)

    def test_example_and_attribution(self):
        self.expense(A, 60000, actor=B)
        self.expense(B, 24000)
        self.expense(C, 6000)
        data = self.detail()
        self.assertEqual(data["totals"]["total"], 90000)
        self.assertEqual(data["totals"]["balances"], {A: 30000, B: -6000, C: -24000})
        self.assertEqual(data["totals"]["transfers"], [{"from_id": B, "to_id": A, "amount": 6000}, {"from_id": C, "to_id": A, "amount": 24000}])
        expense = next(e for e in data["expenses"] if e["payer_id"] == A)
        self.assertEqual(expense["creator_id"], B)

    def test_delete_expense_updates_balances_and_retains_audit(self):
        self.example()
        before=self.detail()
        expense=next(e for e in before["expenses"] if e["payer_id"]==A)
        body=self.body("expense.delete",{"id":expense["id"]},actor=B)
        result=self.store.command(B,body)
        self.assertEqual(self.store.command(B,body),result)
        after=self.detail()
        self.assertEqual(after["totals"]["total"],30000)
        self.assertEqual(len(after["expenses"]),2)
        self.assertEqual(after["totals"]["balances"],{A:-10000,B:14000,C:-4000})
        audit=next(a for a in self.store.audit(A,self.group) if a["action"]=="expense.delete")
        self.assertEqual(audit["actor_id"],B)
        self.assertEqual(json.loads(audit["detail"])["before"]["amount"],60000)
        with self.assertRaises(Problem):
            self.command("expense.update",{"id":expense["id"],"month":"2026-12","date":"2026-12-05","amount":1,"name":"x","payer_id":A})
        self.assertEqual(self.store.detail(A,self.group,"2026-12")["totals"]["total"],30000)

    def test_delete_closed_or_other_group_rejected(self):
        record=self.expense(A,1000)["record_id"]
        self.command("group.update",{"name":"הדירה","private":False})
        with self.assertRaises(Problem) as ctx:
            self.command("expense.delete",{"id":record},actor=D)
        self.assertEqual(ctx.exception.status,403)
        other=self.command("group.create",{"name":"אחרת","members":[B]})["group_id"]
        with self.assertRaises(Problem):
            self.command("expense.delete",{"id":record},group=other)
        self.command("month.close",{"month":"2026-12"})
        with self.assertRaises(Problem) as ctx:
            self.command("expense.delete",{"id":record})
        self.assertEqual(ctx.exception.status,409)
        self.assertEqual(len(self.detail()["expenses"]),1)

    def test_delete_keeps_previous_payments(self):
        self.example()
        self.command("payment.add",{"month":"2026-12","date":"2026-12-09","from_id":B,"to_id":A,"amount":2000})
        expense=next(e for e in self.detail()["expenses"] if e["payer_id"]==A)
        self.command("expense.delete",{"id":expense["id"]})
        detail=self.detail()
        self.assertEqual(len(detail["payments"]),1)
        self.assertEqual(sum(detail["totals"]["balances"].values()),0)

    def test_receipt_expiry_is_six_calendar_months(self):
        start = datetime(2026, 8, 31, 12, 30, tzinfo=timezone.utc)
        self.assertEqual(six_months_later(start), datetime(2027, 2, 28, 12, 30, tzinfo=timezone.utc))
        self.assertEqual(six_months_later(datetime(2027, 9, 15, tzinfo=timezone.utc)), datetime(2028, 3, 15, tzinfo=timezone.utc))

    def test_receipt_access_and_expiration_keep_expense(self):
        picture = b"\x89PNG\r\n\x1a\nexample receipt"
        body = {"month":"2026-12", "date":"2026-12-05", "amount":1000, "name":"קניות", "payer_id":A, "receipt":base64.b64encode(picture).decode()}
        expense_id = self.command("expense.add", body)["record_id"]
        self.assertIsNotNone(self.detail()["expenses"][0]["receipt"])
        self.assertEqual(self.store.receipt(B, expense_id), (picture, "image/png"))
        with self.assertRaises(Problem) as denied:
            self.store.receipt(D, expense_id)
        self.assertEqual(denied.exception.status, 404)
        with self.store.connect(write=True) as db:
            file_id = db.execute("SELECT file_id FROM receipts WHERE expense_id=?", (expense_id,)).fetchone()[0]
            db.execute("UPDATE receipts SET expires_at='2000-01-01T00:00:00+00:00' WHERE expense_id=?", (expense_id,))
        self.store.cleanup_receipts()
        self.assertFalse((self.store.receipts_dir / file_id).exists())
        self.assertEqual(len(self.detail()["expenses"]), 1)
        self.assertIsNone(self.detail()["expenses"][0]["receipt"])
        self.assertEqual(self.detail()["totals"]["total"], 1000)

    def test_receipt_rejects_non_image_and_requires_open_month(self):
        body = {"month":"2026-12", "date":"2026-12-05", "amount":1000, "name":"קניות", "payer_id":A, "receipt":base64.b64encode(b"not an image").decode()}
        with self.assertRaises(Problem):
            self.command("expense.add", body)
        self.assertEqual(self.detail()["expenses"], [])
        body.pop("receipt")
        expense_id = self.command("expense.add", body)["record_id"]
        self.command("month.close", {"month":"2026-12"})
        body.update(id=expense_id, receipt=base64.b64encode(b"\xff\xd8\xfftest").decode())
        with self.assertRaises(Problem):
            self.command("expense.update", body)
        self.assertIsNone(self.detail()["expenses"][0]["receipt"])

    def test_receipt_retry_is_idempotent_and_size_is_limited(self):
        picture = b"\xff\xd8\xfftest receipt"
        data = {"month":"2026-12", "date":"2026-12-05", "amount":1000, "name":"קניות", "payer_id":A, "receipt":base64.b64encode(picture).decode()}
        body = self.body("expense.add", data)
        first = self.store.command(A, body)
        self.assertEqual(self.store.command(A, body), first)
        self.assertEqual(len(list(self.store.receipts_dir.iterdir())), 1)
        self.assertEqual(len(self.detail()["expenses"]), 1)
        data["receipt"] = base64.b64encode(b"\xff\xd8\xff" + b"x" * (5 * 1024 * 1024)).decode()
        with self.assertRaises(Problem) as rejected:
            self.command("expense.add", data)
        self.assertEqual(rejected.exception.status, 413)
        self.assertEqual(len(self.detail()["expenses"]), 1)

    def test_money_rounding_and_conservation(self):
        for n in range(1, 11):
            for cents in range(1, 16000, 97):
                parts = split(cents, list(range(n)))
                self.assertEqual(sum(parts.values()), cents)
                self.assertLessEqual(max(parts.values()) - min(parts.values()), 1)
        self.assertEqual(split(10000, [A, B, C]), {A: 3334, B: 3333, C: 3333})

    def test_private_visibility_and_public_read_only(self):
        self.assertEqual(self.store.bootstrap(D)["groups"], [])
        with self.assertRaises(Problem) as ctx:
            self.detail(D)
        self.assertEqual(ctx.exception.status, 404)
        self.command("group.update", {"name": "הדירה", "private": False})
        self.assertEqual(len(self.store.bootstrap(D)["groups"]), 1)
        body = {"request_id": str(uuid.uuid4()), "action": "expense.add", "group_id": self.group, "revision": self.detail(D)["group"]["revision"], "data": {}}
        with self.assertRaises(Problem) as ctx:
            self.store.command(D, body)
        self.assertEqual(ctx.exception.status, 403)

    def test_creator_is_admin_per_group(self):
        other = self.command("group.create", {"name": "קבוצה שנייה", "members": [A]}, actor=B)["group_id"]
        self.assertEqual(self.detail(group=other)["group"]["admin_id"], B)
        self.assertFalse(self.detail(group=other)["group"]["is_admin"])
        self.assertTrue(self.detail()["group"]["is_admin"])
        with self.assertRaises(Problem):
            self.command("member.remove", {"user_id": B}, actor=B, group=other)

    def test_membership_changes_preserve_history(self):
        self.example()
        before = self.detail()["totals"]
        self.command("member.remove", {"user_id": C})
        self.assertEqual(self.detail()["totals"]["balances"], before["balances"])
        self.assertIn(C, self.detail()["totals"]["people"])
        self.expense(A, 10001)
        newest = next(e for e in self.detail()["expenses"] if e["amount"] == 10001)
        self.assertEqual(newest["members"], [A, B])
        self.assertNotIn(C, newest["parts"])
        with self.assertRaises(Problem):
            self.detail(C)
        self.command("member.add", {"user_id": C})
        self.assertEqual(len(self.detail()["group"]["members"]), 3)

    def test_edit_preserves_creator_and_split_snapshot(self):
        record = self.expense(A, 10000, actor=B)["record_id"]
        self.command("member.remove", {"user_id": C})
        self.command("expense.update", {"id": record, "month": "2026-12", "date": "2026-12-06", "name": "תיקון", "amount": 11000, "payer_id": A})
        expense = self.detail()["expenses"][0]
        self.assertEqual(expense["creator_id"], B)
        self.assertEqual(expense["editor_id"], A)
        self.assertEqual(expense["members"], [A, B, C])
        self.assertEqual(sum(expense["parts"].values()), 11000)
        self.assertTrue(any(r["action"] == "expense.update" for r in self.store.audit(A, self.group)))

    def test_month_close_permissions_lock_and_reopen(self):
        with self.assertRaises(Problem):
            self.command("month.close", {"month": "2026-12"}, actor=B)
        record = self.expense(A, 500)["record_id"]
        self.command("month.close", {"month": "2026-12"})
        with self.assertRaises(Problem):
            self.expense(B, 500)
        with self.assertRaises(Problem):
            self.command("expense.update", {"id": record, "month": "2026-12", "date": "2026-12-06", "name": "תיקון", "amount": 600, "payer_id": A})
        self.assertFalse(self.detail(month="2026-11")["status"]["closed"])
        self.command("month.reopen", {"month": "2026-12"})
        self.expense(B, 500)

    def test_late_partial_repayment_on_closed_month(self):
        self.example()
        self.command("month.close", {"month": "2026-12"})
        self.command("payment.add", {"month": "2026-12", "date": "2027-01-05", "from_id": B, "to_id": A, "amount": 2000}, actor=B)
        totals = self.detail()["totals"]
        self.assertEqual(totals["total"], 90000)
        self.assertEqual(totals["balances"][B], -4000)
        self.assertEqual(self.detail(month="2027-01")["totals"]["total"], 0)
        with self.assertRaises(Problem):
            self.command("payment.add", {"month": "2026-12", "date": "2027-01-06", "from_id": B, "to_id": A, "amount": 5000})
        self.command("month.reopen", {"month": "2026-12"})
        self.assertEqual(len(self.detail()["payments"]), 1)

    def test_duplicate_request_and_stale_revision(self):
        body = self.body("expense.add", {"month": "2026-12", "date": "2026-12-04", "name": "חשבון", "amount": 500, "payer_id": A})
        first = self.store.command(A, body)
        self.assertEqual(self.store.command(A, body), first)
        self.assertEqual(len(self.detail()["expenses"]), 1)
        body["request_id"] = str(uuid.uuid4())
        with self.assertRaises(Problem) as ctx:
            self.store.command(A, body)
        self.assertEqual(ctx.exception.status, 409)

    def test_simultaneous_writes_do_not_lose_data(self):
        body = self.body("expense.add", {"month": "2026-12", "date": "2026-12-04", "name": "חשבון", "amount": 500, "payer_id": A})
        other = {**body, "request_id": str(uuid.uuid4())}
        def write(payload):
            try:
                self.store.command(A, payload)
                return 200
            except Problem as error:
                return error.status
        with concurrent.futures.ThreadPoolExecutor() as pool:
            outcomes = list(pool.map(write, [body, other]))
        self.assertEqual(sorted(outcomes), [200, 409])
        self.assertEqual(len(self.detail()["expenses"]), 1)

    def test_persistence_and_group_isolation(self):
        self.example()
        other = self.command("group.create", {"name": "זוג", "members": [B]})["group_id"]
        self.expense(B, 9999, group=other)
        reopened = Store(self.path)
        self.assertEqual(reopened.detail(A, self.group, "2026-12")["totals"]["total"], 90000)
        self.assertEqual(self.detail(group=other)["totals"]["total"], 9999)

    def test_validation_and_unknown_user(self):
        for value in [0, -1, 1.2, True, "100", 100_000_001]:
            with self.assertRaises(Problem):
                self.expense(A, value)
        with self.assertRaises(Problem):
            self.command("expense.add", {"month": "2026-12", "date": "2026-11-01", "amount": 100, "name": "שגיאה", "payer_id": A})
        with self.assertRaises(Problem):
            self.command("expense.add", {"month": "2026-02", "date": "2026-02-30", "amount": 100, "name": "שגיאה", "payer_id": A})
        with self.assertRaises(Problem):
            self.store.login("", "אורח")
        self.assertEqual(self.detail()["expenses"], [])

    def test_group_guest_visible_only_inside_its_group(self):
        guest_id = self.command("guest.add", {"name": "אורח פרטי"})["record_id"]
        for actor in (A, B, C, D):
            self.assertNotIn(guest_id, [u["id"] for u in self.store.bootstrap(actor)["users"]])
        for actor in (A, B, C):
            self.assertIn(guest_id, [u["id"] for u in self.detail(actor)["users"]])
        with self.assertRaises(Problem) as denied:
            self.detail(D)
        self.assertEqual(denied.exception.status, 404)
        other = self.command("group.create", {"name": "קבוצה אחרת", "members": [B]})["group_id"]
        self.assertNotIn(guest_id, [u["id"] for u in self.detail(group=other)["users"]])
        with self.assertRaises(Problem):
            self.command("member.add", {"user_id": guest_id}, group=other)

    def test_profile_nickname_survives_login_and_preserves_group_history(self):
        self.example()
        original = self.detail()["totals"]
        self.store.profile_save(A, "כינוי", "person.first", A)
        self.store.login(A, "שם חשבון משתנה")
        self.assertEqual(self.store.bootstrap(A)["user"]["name"], "כינוי")
        self.assertEqual(self.detail()["totals"], original)
        self.assertTrue(any(u["id"] == A and u["name"] == "כינוי" for u in self.detail()["users"]))

    def test_profile_prevents_impersonation_and_duplicate_mapping(self):
        self.store.profile_save(A, "כינוי", "person.first", A)
        with self.assertRaises(Problem):
            self.store.profile_save(B, "מתחזה", "person.first", A)
        with self.assertRaises(Problem):
            self.store.profile_save(B, "כינוי שני", "person.first", B)
        with self.assertRaises(Problem):
            self.store.profile_save(B, "כינוי", "sensor.test", B)

    def test_guest_created_in_group_shares_expenses_without_login(self):
        body = self.body("guest.add", {"name": "אורח"})
        result = self.store.command(A, body)
        self.assertEqual(self.store.command(A, body), result)
        guest_id = result["record_id"]
        self.assertEqual(self.detail()["group"]["members"].count(guest_id), 1)
        self.expense(A, 10000)
        self.assertEqual(self.detail()["expenses"][0]["parts"][guest_id], 2500)
        with self.assertRaises(Problem):
            self.store.login(guest_id, "אורח")



class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "test.db")
        self.server = Server(("127.0.0.1", 0), self.store, trusted_proxy="127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        status, data, headers = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return status, data, headers

    def test_ingress_identity_and_json_command(self):
        self.assertEqual(self.request("GET", "/api/bootstrap")[0], 401)
        headers = {"X-Remote-User-Id": A, "X-Remote-User-Name": "Lior"}
        status, raw, response_headers = self.request("GET", "/api/bootstrap", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["user"]["id"], A)
        self.assertEqual(response_headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'self'", response_headers["Content-Security-Policy"])
        body = json.dumps({"request_id": str(uuid.uuid4()), "action": "group.create", "data": {"name": "HomeBill", "members": []}})
        self.assertEqual(self.request("POST", "/api/command", body, headers)[0], 403)
        headers.update({"Content-Type": "application/json", "X-HomeBill": "1"})
        self.assertEqual(self.request("POST", "/api/command", body, headers)[0], 200)
        status, html, _ = self.request("GET", "/", headers=headers)
        self.assertEqual(status, 200)
        self.assertIn(b'HomeBill', html)
        self.assertIn(b'src="app.js"', html)
        self.assertEqual(self.request("GET", "/../backend/store.py", headers=headers)[0], 404)

    def test_forged_headers_from_untrusted_peer_rejected(self):
        self.server.trusted_proxy = "172.30.32.2"
        headers = {"X-Remote-User-Id": A, "X-Forwarded-For": "172.30.32.2"}
        self.assertEqual(self.request("GET", "/api/bootstrap", headers=headers)[0], 403)

    def test_profile_endpoint_resolves_person_on_server(self):
        headers = {"X-Remote-User-Id": A, "X-Remote-User-Name":"Admin", "Content-Type":"application/json", "X-HomeBill":"1"}
        self.request("GET","/api/bootstrap",headers=headers)
        persons=[{"entity_id":"person.friend","name":"Friend","user_id":B}, {"entity_id":"person.no_login","name":"No login","user_id":None}]
        with patch("backend.server.own_persons",return_value=persons):
            status, raw, _ = self.request("GET","/api/profile/persons",headers=headers)
            self.assertEqual(status,200)
            self.assertNotIn(B,raw.decode())
            payload=json.dumps({"kind":"person","nickname":"חבר","person_entity":"person.friend","user_id":A})
            status,raw,_=self.request("POST","/api/profile",payload,headers)
            self.assertEqual(status,200)
            self.assertEqual(json.loads(raw)["id"],B)
            self.assertEqual(self.store.bootstrap(B)["user"]["name"],"חבר")
            payload=json.dumps({"kind":"person","nickname":"אורח","person_entity":"person.no_login"})
            self.assertEqual(self.request("POST","/api/profile",payload,headers)[0],400)

    def test_receipt_http_is_private_and_not_cached(self):
        self.store.login(A, "Owner")
        self.store.login(B, "Other")
        group = self.store.command(A, {"request_id":str(uuid.uuid4()), "action":"group.create", "data":{"name":"private", "members":[]}})["group_id"]
        revision = self.store.detail(A, group, "2026-12")["group"]["revision"]
        photo = b"\x89PNG\r\n\x1a\nreceipt"
        expense = self.store.command(A, {"request_id":str(uuid.uuid4()), "action":"expense.add", "group_id":group, "revision":revision, "data":{"month":"2026-12", "date":"2026-12-05", "amount":100, "name":"test", "payer_id":A, "receipt":base64.b64encode(photo).decode()}})["record_id"]
        owner = {"X-Remote-User-Id":A, "X-Remote-User-Name":"Owner"}
        other = {"X-Remote-User-Id":B, "X-Remote-User-Name":"Other"}
        status, data, headers = self.request("GET", "/api/receipts/"+expense, headers=owner)
        self.assertEqual((status, data), (200, photo))
        self.assertEqual(headers["Content-Type"], "image/png")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(self.request("GET", "/api/receipts/"+expense, headers=other)[0], 404)
        self.assertEqual(self.request("GET", "/api/receipts/"+expense)[0], 401)


if __name__ == "__main__":
    unittest.main()
