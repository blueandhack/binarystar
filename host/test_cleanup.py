"""Offline tests for host/cleanup.py's build cache limit: every docker command is faked."""
import unittest
from unittest import mock

import cleanup


class PruneCache(unittest.TestCase):
    def prune(self, *results):
        with mock.patch.object(cleanup, "sh", side_effect=list(results)) as sh:
            return cleanup.prune_cache(), [c.args for c in sh.call_args_list]

    def test_repeats_until_a_pass_frees_nothing(self):
        freed, calls = self.prune((0, "Total:\t0B\n", ""), (0, "Total:\t89.53GB\n", ""),
                                  (0, "Total:\t53.21GB\n", ""), (0, "Total:\t0B\n", ""))
        self.assertEqual(freed, ["89.53GB", "53.21GB"])
        self.assertIn("until=720h", calls[0])
        for c in calls[1:]:
            self.assertEqual(c[-2:], ("--max-used-space", cleanup.BUILD_CACHE_MAX))

    def test_stops_after_the_last_pass(self):
        n = cleanup.PRUNE_PASSES + 1
        freed, calls = self.prune(*[(0, "Total:\t1GB\n", "")] * n)
        self.assertEqual(len(calls), n)

    def test_a_failed_prune_fails_the_run(self):
        with self.assertRaises(SystemExit):
            self.prune((1, "", "unknown flag"))


if __name__ == "__main__":
    unittest.main()
