import unittest

import datetime

from campaign_policy import completed_healthy_weeks, limits, paused


class PolicyTests(unittest.TestCase):
    def test_send_limit_warms_up_to_hard_cap_of_20_per_day(self):
        self.assertEqual([limits(w) for w in (0, 1, 2, 3, 10)], [(5,22)]*5)
        self.assertEqual(limits(), (5, 22))
        with self.assertRaises(ValueError):
            limits(-1)

    def test_healthy_weeks_raise_warmup_cap(self):
        field = lambda name: name
        contacts = [
            {"lastsentat": "2026-12-03T10:00:00-03:00", "deliverystatus": "delivered", "suppressed": False},
            {"lastsentat": "2026-12-11T10:00:00-03:00", "deliverystatus": "sent", "suppressed": False},
        ]
        weeks = completed_healthy_weeks(
            contacts, field, datetime.date(2026, 12, 3), datetime.date(2026, 12, 17)
        )
        self.assertEqual(weeks, 1)
        self.assertEqual(limits(weeks), (5, 22))

    def test_week_without_complete_delivery_evidence_keeps_warmup_cap(self):
        contacts = [
            {"lastsentat": "2026-12-03T10:00:00-03:00", "deliverystatus": "sent", "suppressed": False},
        ]
        weeks = completed_healthy_weeks(
            contacts, lambda name: name, datetime.date(2026, 12, 3), datetime.date(2026, 12, 10)
        )
        self.assertEqual(weeks, 0)
        self.assertEqual(limits(weeks), (5, 22))

    def test_healthy_week_starts_when_first_send_occurs(self):
        contacts = [
            {"lastsentat": "2026-12-11T10:00:00-03:00", "deliverystatus": "delivered", "suppressed": False},
        ]
        weeks = completed_healthy_weeks(
            contacts, lambda name: name, datetime.date(2026, 12, 3), datetime.date(2026, 12, 18)
        )
        self.assertEqual(weeks, 1)

    def test_stop_thresholds_last_7_days(self):
        self.assertFalse(paused(62, 0, 0))  # historical bounces alone do not pause
        self.assertFalse(paused(5, 19, 0))  # below minimum sample
        self.assertFalse(paused(4, 25, 0))  # 16% does not pause (23 Dec 2026 case)
        self.assertFalse(paused(4, 20, 0))  # exactly 20% does not pause
        self.assertTrue(paused(5, 20, 0))  # >20% pauses
        self.assertTrue(paused(0, 0, 1))  # complaint pauses
