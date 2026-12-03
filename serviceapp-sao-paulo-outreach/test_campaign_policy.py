import unittest

import datetime

from campaign_policy import completed_healthy_weeks, limits, paused


class PolicyTests(unittest.TestCase):
    def test_weekly_growth_and_collection_round_up(self):
        self.assertEqual(limits(0), (20, 22))
        self.assertEqual(limits(1), (22, 25))
        self.assertEqual(limits(2), (25, 28))
        with self.assertRaises(ValueError):
            limits(-1)

    def test_only_complete_weeks_with_delivered_emails_increase_limits(self):
        field = lambda name: name
        contacts = [
            {"lastsentat": "2026-12-03T10:00:00-03:00", "deliverystatus": "delivered", "suppressed": False},
            {"lastsentat": "2026-12-11T10:00:00-03:00", "deliverystatus": "sent", "suppressed": False},
        ]
        weeks = completed_healthy_weeks(
            contacts, field, datetime.date(2026, 12, 3), datetime.date(2026, 12, 17)
        )
        self.assertEqual(weeks, 1)
        self.assertEqual(limits(weeks), (22, 25))

    def test_week_without_complete_delivery_evidence_does_not_increase_limits(self):
        contacts = [
            {"lastsentat": "2026-12-03T10:00:00-03:00", "deliverystatus": "sent", "suppressed": False},
        ]
        weeks = completed_healthy_weeks(
            contacts, lambda name: name, datetime.date(2026, 12, 3), datetime.date(2026, 12, 10)
        )
        self.assertEqual(weeks, 0)
        self.assertEqual(limits(weeks), (20, 22))

    def test_ramp_week_starts_when_first_send_occurs(self):
        contacts = [
            {"lastsentat": "2026-12-11T10:00:00-03:00", "deliverystatus": "delivered", "suppressed": False},
        ]
        weeks = completed_healthy_weeks(
            contacts, lambda name: name, datetime.date(2026, 12, 3), datetime.date(2026, 12, 18)
        )
        self.assertEqual(weeks, 1)

    def test_stop_thresholds_and_missing_evidence(self):
        self.assertFalse(paused(1, 0, 1, True))
        self.assertTrue(paused(2, 0, 0, True))
        self.assertTrue(paused(0, 1, 0, True))
        self.assertTrue(paused(0, 0, 2, True))
        self.assertTrue(paused(0, 0, 0, False))
