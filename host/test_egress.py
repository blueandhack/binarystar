"""Offline tests for host/egress.py: no nft, docker or network."""
import unittest

import egress


def box(name, mode="gateway_default", ip="", pid=1):
    return {"Name": "/" + name, "HostConfig": {"NetworkMode": mode}, "State": {"Pid": pid},
            "NetworkSettings": {"Networks": {"n": {"IPAddress": ip}}}}


class Rules(unittest.TestCase):
    def setUp(self):
        self.bridged, self.host = egress.containers(
            [box("litellm", ip="10.77.10.7"), box("searxng", ip="10.77.10.8"), box("assistant", ip="10.77.10.2"),
             box("halogen-x", "container:llm"), box("hub", "host", pid=5), box("node-exporter", "host", pid=6)],
            lambda pid: f"system.slice/docker-{pid}.scope")
        self.text = egress.rules(self.bridged, self.host, ["2001:db8:1::/64"])

    def test_only_local_apps_are_blocked(self):
        self.assertIn("local4 { 10.77.10.7 }", self.text)
        self.assertIn('docker-6.scope" counter name r_node_exporter reject', self.text)
        self.assertNotIn('docker-5.scope" counter', self.text)

    def test_home_is_let_through_before_anything_is_refused(self):
        lines = self.text.splitlines()
        for chain in ("apps", "leaving"):
            mine = [l for l in lines if l.startswith(f"add rule inet bstar_egress {chain} ")]
            self.assertLess(next(i for i, l in enumerate(mine) if "@home4 return" in l),
                            next(i for i, l in enumerate(mine) if "reject" in l))
        self.assertIn("2001:db8:1::/64", self.text)

    def test_quiet_apps_never_reach_the_rule_that_keeps_destinations(self):
        self.assertIn("quiet4 { 10.77.10.8 }", self.text)
        self.assertLess(self.text.index("@quiet4 update @total { ip saddr } return"), self.text.index("update @pairs"))

    def test_no_app_is_in_two_lists(self):
        names = egress.LOCAL + egress.QUIET + egress.KNOWN
        self.assertEqual(len(names), len(set(names)))
        self.assertFalse([n for n in egress.LOCAL if egress.listed(n, egress.QUIET + egress.KNOWN)])


class Counting(unittest.TestCase):
    def setUp(self):
        self.book = egress.Ledger()
        self.names = {"10.0.0.2": "assistant", "10.0.0.3": "searxng", "10.0.0.7": "litellm"}

    def take(self, sets, counters=None):
        self.book.take(sets, counters or {}, self.names, {"node_exporter": "node-exporter"}, lambda ip: "ACME")

    def test_the_first_reading_is_a_starting_point_and_headers_do_not_count(self):
        self.take({"pairs": {("10.0.0.2", "192.0.2.1"): (10, 5000)}})
        self.assertFalse(self.book.sent)
        self.take({"pairs": {("10.0.0.2", "192.0.2.1"): (12, 7000)}})
        self.assertEqual(self.book.sent["assistant", "ACME"], 2000 - 2 * egress.HEADERS)

    def test_a_counter_that_started_again(self):
        self.take({"total": {"10.0.0.3": (100, 90000)}})
        self.take({"total": {"10.0.0.3": (1, 1052)}})
        self.assertEqual(self.book.sent["searxng", egress.NOT_KEPT], 1000)

    def test_refused_and_saved(self):
        self.take({}, {"r_node_exporter": 0})
        self.take({"refused": {"10.0.0.7": (3, 180)}}, {"r_node_exporter": 2})
        again = egress.Ledger(__import__("json").loads(__import__("json").dumps(self.book.saved())))
        self.assertEqual(again.refused, {"litellm": 3, "node-exporter": 2})

    def test_textfile(self):
        self.take({})
        self.take({"pairs": {("10.0.0.2", "192.0.2.1"): (1, 152)}})
        text = egress.textfile(self.book, {"litellm", "assistant", "new-thing"}, 5)
        self.assertIn('bstar_outside_sent_bytes_total{app="assistant",to="ACME"} 100', text)
        self.assertIn('bstar_outside_refused_total{app="litellm"} 0', text)
        self.assertIn('bstar_outside_unlisted{app="new-thing"} 1', text)
        self.assertNotIn("192.0.2.1", text)

    def test_elements(self):
        c = {"packets": 1, "bytes": 60}
        sets, counters = egress.elements({"nftables": [
            {"set": {"name": "pairs", "elem": [{"elem": {"val": {"concat": ["a", "b"]}, "counter": c}}]}},
            {"set": {"name": "home4", "elem": [{"prefix": {"addr": "10.0.0.0", "len": 8}}, "1.1.1.1"]}},
            {"counter": {"name": "r_x", "packets": 4, "bytes": 1}}]})
        self.assertEqual(sets, {"pairs": {("a", "b"): (1, 60)}})
        self.assertEqual(counters, {"r_x": 4})


class Whose(unittest.TestCase):
    def test_lookup(self):
        c = egress.Companies(None)
        c.load(["192.0.2.0\t192.0.2.255\t64500\tUS\tACME\n", "198.51.100.0\t198.51.100.255\t0\tNone\tNot routed\n",
                "2001:db8::\t2001:db8:0:ffff:ffff:ffff:ffff:ffff\t64501\tUS\tSIX\n"])
        self.assertEqual([c.of(a) for a in ("192.0.2.9", "198.51.100.1", "2001:db8::5", "2001:db9::1", "1.1.1.1")],
                         ["ACME", "unknown", "SIX", "unknown", "unknown"])


if __name__ == "__main__":
    unittest.main()
