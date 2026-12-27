"""Offline tests for host/plaid.py: connecting, repairing, reading and removing banks.

    cd host && python3 -m unittest test_plaid        (make test)

Nothing here touches a box or Plaid: Plaid is a fake that `call` reaches, the credential store and every
folder are scratch, and no command runs.
"""
import json
import os
import pathlib
import sys
import tempfile
import time
import types
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import plaid as p  # noqa: E402

READ_AGAIN = p.read_again
ME, OTHER = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"


def _no_command(cmd, *a, **kw):
    raise AssertionError(f"not from a test: {cmd}")


class Plaid:
    """Plaid's side: links, banks (items) and their transactions."""

    def __init__(self):
        self.calls, self.links, self.items, self.broken, self.pages = [], {}, {}, {}, {}
        self.status = "HISTORICAL_UPDATE_COMPLETE"
        self.shared = ["a1"]

    def __call__(self, c, path, **b):
        self.calls.append((path, b))
        if path == "/link/token/create":
            n = f"link-{len(self.links)}"
            self.links[n] = {"back": b["hosted_link"]["completion_redirect_uri"], "done": [], "body": b}
            return {"link_token": n, "hosted_link_url": f"https://secure.example/{n}"}
        if path == "/link/token/get":
            return {"link_sessions": [{"results": {"item_add_results": [
                {"public_token": t, "institution": {"name": "First Example"}} for t in self.links[b["link_token"]]["done"]]}}]}
        if path == "/item/public_token/exchange":
            n = b["public_token"].replace("public", "item")
            self.items["access-" + n] = n
            return {"item_id": n, "access_token": "access-" + n}
        token = b["access_token"]
        if token in self.broken:
            raise p.PlaidError(self.broken[token], "no")
        if path == "/item/remove":
            del self.items[token]
            return {}
        if path == "/accounts/get":
            return {"accounts": [{"account_id": a, "name": "Checking", "mask": "0001", "type": "depository", "subtype": "checking",
                                  "balances": {"current": 10, "available": 9, "iso_currency_code": "USD"}} for a in self.shared]}
        if path == "/transactions/sync":
            page = int(b.get("cursor") or 0)
            pages = self.pages.get(token) or [[self.row("t1", 5)]]
            return {"added": pages[page], "modified": [], "removed": [], "has_more": page + 1 < len(pages), "next_cursor": str(page + 1),
                    "transactions_update_status": self.status}
        raise AssertionError(path)

    @staticmethod
    def row(i, amount, day="2026-01-02"):
        return {"transaction_id": i, "account_id": "a1", "date": day, "amount": amount, "iso_currency_code": "USD", "name": "Shop",
                "personal_finance_category": {"primary": "TRAVEL", "detailed": "TRAVEL_OTHER"}}


class PlaidTest(unittest.TestCase):
    env = "production"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = pathlib.Path(tmp.name)
        self.creds, self.plaid = {}, Plaid()
        self.creds[p.CLIENT] = {"client_id": "id", "secret": "s3cret", "env": self.env, "redirect_uri": "https://box.example/bank-callback", "made": 0}
        for name in [p.CLIENT]:
            (d / "cred").mkdir()
            (d / "cred" / name).touch()

        def save(cred, name):
            self.creds[name] = json.loads(json.dumps(cred))
            (d / "cred" / name).touch()
        for name, value in dict(CREDSTORE=d / "cred", DATA_DIR=d / "data", LINKS=d / "links", LOCK=d / "run" / "lock", ASKS=d / "asks",
                                USERS=d / "state" / "users.json", save=save, load=lambda n: json.loads(json.dumps(self.creds[n])),
                                call=self.plaid, need_root=lambda: None, log=lambda m: self.said.append(m),
                                subprocess=types.SimpleNamespace(run=_no_command)).items():
            q = mock.patch.object(p, name, value)
            q.start()
            self.addCleanup(q.stop)
        q = mock.patch.object(p.time, "sleep", lambda s: None)
        q.start()
        self.addCleanup(q.stop)
        q = mock.patch.object(p, "read_again")
        q.start()       # it runs a command; its own test puts it back
        self.addCleanup(q.stop)
        self.said = []
        p.ASKS.mkdir()

    def ask(self, action, user=ME, **more):
        (p.ASKS / "x.ask").write_text(json.dumps({"action": action, "user": user, "nonce": "n1", **more}))
        p.request()
        self.assertEqual(list(p.ASKS.glob("*.ask")), [])
        return json.loads(p.USERS.read_text())["users"][user]

    def state(self, url):
        return urllib.parse.parse_qs(urllib.parse.urlsplit(self.plaid.links[url.rsplit("/", 1)[1]]["back"]).query)["state"][0]

    def connect(self, public="public-1", user=ME):
        url = self.ask("connect", user)["url"]
        self.plaid.links[url.rsplit("/", 1)[1]]["done"] = [public]
        return self.ask("finish", user, state=self.state(url))

    def test_connect_reads_the_bank(self):
        got = self.connect()
        self.assertEqual((got["error"], got["done"], [b["name"] for b in got["banks"]]), (None, "n1", ["First Example"]))
        data = p.data_file(ME)
        self.assertEqual(oct(data.stat().st_mode & 0o777), "0o600")
        item = json.loads(data.read_text())["items"][0]
        self.assertEqual((item["accounts"][0]["current"], item["transactions"][0]["amount"], item["complete"]), (10, 5, False))     # too new to believe Plaid
        self.assertEqual(self.creds[p.CLIENT]["made"], 1)
        body = self.plaid.links["link-0"]["body"]
        self.assertEqual((body["products"], body["transactions"]), (["transactions"], {"days_requested": 730}))

    def test_a_new_banks_history_is_read_soon(self):
        planned = []
        run = types.SimpleNamespace(run=lambda cmd, **kw: planned.append(cmd) or types.SimpleNamespace(returncode=0))
        with mock.patch.object(p, "subprocess", run), mock.patch.object(p, "read_again", READ_AGAIN):
            self.plaid.status = "INITIAL_UPDATE_COMPLETE"
            self.connect()
            self.assertEqual((len(planned), planned[0][0], planned[0][-1]), (1, "systemd-run", "bstar-plaid.service"))
            self.assertIn("--on-active=10", planned[0])
            p.refresh()
            self.assertEqual(len(planned), 2)
            self.creds[p.PREFIX + ME]["items"][0]["t"] -= p.READ_AGAIN + 1     # too long: the timer is enough
            p.refresh()
            self.assertEqual(len(planned), 2)
            self.creds[p.PREFIX + ME]["items"][0]["t"] = int(time.time())
            self.plaid.status = "HISTORICAL_UPDATE_COMPLETE"
            p.refresh()         # Plaid says it is all in, but too soon to be believed
            self.assertEqual(len(planned), 3)
            self.creds[p.PREFIX + ME]["items"][0]["t"] -= p.SETTLE + 1
            p.refresh()
            self.assertEqual(len(planned), 3)
            self.assertTrue(json.loads(p.data_file(ME).read_text())["items"][0]["complete"])

    def test_nothing_secret_leaves_root(self):
        url = self.ask("connect")["url"]
        state = self.state(url)
        self.plaid.links["link-0"]["done"] = ["public-1"]
        self.assertNotIn(state, p.USERS.read_text())
        self.ask("finish", state=state)
        for text in (p.USERS.read_text(), p.data_file(ME).read_text(), "\n".join(self.said)):
            for secret in ("s3cret", "access-item-1", "item-1", state):
                self.assertNotIn(secret, text)
        self.assertNotIn("transactions", p.USERS.read_text())

    def test_a_link_is_only_its_own_accounts(self):
        url = self.ask("connect")["url"]
        self.plaid.links["link-0"]["done"] = ["public-1"]
        self.assertIn("another account's", self.ask("finish", OTHER, state=self.state(url))["error"])
        for bad in ("", "../../etc/passwd", "x" * 43):
            self.assertIn("run out", self.ask("finish", state=bad)["error"])
        self.assertEqual(self.plaid.items, {})
        self.assertIsNone(self.ask("finish", state=self.state(url))["error"])
        self.assertIn("run out", self.ask("finish", state=self.state(url))["error"])      # once only

    def test_an_abandoned_link(self):
        for done in ([], ["public-9"]):
            url = self.ask("connect")["url"]
            self.plaid.links[url.rsplit("/", 1)[1]]["done"] = done
            f = next(p.LINKS.glob("*.json"))
            p.refresh()
            self.assertTrue(f.exists())         # it may still come back
            f.write_text(json.dumps({**json.loads(f.read_text()), "t": time.time() - 2 * p.LINK_LIFE - 1}))
            p.refresh()
            self.assertFalse(f.exists())
            self.assertEqual((self.plaid.items, p.accounts()), ({}, []))     # not kept, here or at Plaid

    def test_ten_connections(self):
        self.creds[p.CLIENT]["made"] = 9
        self.assertIsNone(self.ask("connect")["error"])
        self.assertIn("used up", self.ask("connect", OTHER)["error"])       # one is being made with the last

    def test_repair_uses_no_connection(self):
        self.creds[p.CLIENT]["made"] = 9
        key = self.connect()["banks"][0]["id"]
        self.plaid.broken["access-item-1"] = "ITEM_LOGIN_REQUIRED"
        p.refresh()
        bank = json.loads(p.USERS.read_text())["users"][ME]["banks"][0]
        self.assertEqual((bank["repair"], bank["accounts"]), (True, 1))
        self.assertEqual(len(json.loads(p.data_file(ME).read_text())["items"][0]["transactions"]), 1)       # what was read stays
        self.assertIn("isn't connected", self.ask("repair", OTHER, bank=key)["error"])
        url = self.ask("repair", bank=key)["url"]
        body = self.plaid.links[url.rsplit("/", 1)[1]]["body"]
        self.assertEqual((body["access_token"], "products" in body), ("access-item-1", False))
        self.plaid.broken.clear()
        got = self.ask("finish", state=self.state(url))
        self.assertEqual((got["error"], got["banks"][0]["repair"], got["banks"][0]["error"]), (None, False, ""))
        self.assertEqual(self.creds[p.CLIENT]["made"], 10)

    def test_change_accounts(self):
        key = self.connect()["banks"][0]["id"]
        self.assertIn("isn't connected", self.ask("accounts", OTHER, bank=key)["error"])
        self.creds[p.PREFIX + ME]["items"][0]["t"] -= p.SETTLE + 1
        p.refresh()
        read = lambda: json.loads(p.data_file(ME).read_text())["items"][0]
        self.assertTrue(read()["complete"])
        url = self.ask("accounts", bank=key)["url"]
        body = self.plaid.links[url.rsplit("/", 1)[1]]["body"]
        self.assertEqual((body["access_token"], body["update"], "products" in body), ("access-item-1", {"account_selection_enabled": True}, False))
        self.plaid.shared = ["a1", "a2"]        # one more, with no transactions yet
        got = self.ask("finish", state=self.state(url))
        self.assertEqual((got["error"], got["banks"][0]["accounts"], len(got["banks"])), (None, 2, 1))
        self.assertFalse(read()["complete"])    # the new account's older transactions are still to come
        self.plaid.shared = ["a2"]              # the first no longer shared: what was read from it goes
        self.ask("finish", state=self.state(self.ask("accounts", bank=key)["url"]))
        self.assertEqual(([a["id"] for a in read()["accounts"]], read()["transactions"]), (["a2"], []))
        self.assertEqual(self.creds[p.CLIENT]["made"], 1)

    def test_disconnect(self):
        key = self.connect()["banks"][0]["id"]
        self.connect("public-2")
        self.assertIn("isn't connected", self.ask("disconnect", OTHER, bank=key)["error"])
        self.plaid.broken["access-item-1"] = "INTERNAL_SERVER_ERROR"
        self.assertIn("INTERNAL", self.ask("disconnect", bank=key)["error"])
        self.assertEqual(len(p.banks(ME)), 2)           # still here, to try again
        self.plaid.broken.clear()
        got = self.ask("disconnect", bank=key)
        self.assertEqual((len(got["banks"]), list(self.plaid.items)), (1, ["access-item-2"]))
        got = self.ask("disconnect", bank=got["banks"][0]["id"])
        self.assertEqual((got["banks"], p.data_file(ME).exists(), p.accounts()), ([], False, []))
        self.assertEqual(self.creds[p.CLIENT]["made"], 2)        # Plaid gives none back

    def test_pages(self):
        self.connect()
        self.plaid.pages["access-item-1"] = [[Plaid.row("t1", 5)], [Plaid.row("t2", 6, "2026-01-03"), Plaid.row("t1", 7)]]
        p.refresh()
        rows = json.loads(p.data_file(ME).read_text())["items"][0]["transactions"]
        self.assertEqual([r["amount"] for r in rows], [6, 7])


class Sandbox(PlaidTest):
    env = "sandbox"

    def test_ten_connections(self):         # made-up banks aren't counted
        for n in range(12):
            self.assertIsNone(self.connect(f"public-{n}")["error"])
        self.assertEqual(self.creds[p.CLIENT]["made"], 0)

    test_connect_reads_the_bank = test_repair_uses_no_connection = test_change_accounts = test_disconnect = None


if __name__ == "__main__":
    unittest.main()
