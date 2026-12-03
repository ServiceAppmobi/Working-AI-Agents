import unittest

from campaign_policy import limits, paused


class PolicyTests(unittest.TestCase):
    def test_weekly_growth_and_collection_round_up(self):
        self.assertEqual(limits(0), (20, 22))
        self.assertEqual(limits(1), (22, 25))
        self.assertEqual(limits(2), (25, 28))
        with self.assertRaises(ValueError):
            limits(-1)

    def test_stop_thresholds_and_missing_evidence(self):
        self.assertFalse(paused(1, 0, 1, True))
        self.assertTrue(paused(2, 0, 0, True))
        self.assertTrue(paused(0, 1, 0, True))
        self.assertTrue(paused(0, 0, 2, True))
        self.assertTrue(paused(0, 0, 0, False))
