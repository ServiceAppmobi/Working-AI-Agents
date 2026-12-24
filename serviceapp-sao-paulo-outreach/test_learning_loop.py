import datetime
import unittest
from unittest.mock import patch

import agent_crm
import learning_loop as ll

TODAY = datetime.date(2026, 12, 24)
F = agent_crm.fld


def row(**kw):
    base = {"leadid": kw.pop("leadid", "x"), "companyname": "Co",
            "emailaddress1": "contato@co.example", "telephone1": "+5511912345678",
            F("category"): "limpeza", F("sourceurl"): "https://co.example/contato",
            F("status"): "new", F("discoveredat"): "2026-12-20"}
    base.update(kw)
    return base


def sent_row(day, status, **kw):
    return row(**{F("status"): "sent", F("resendid"): "msg-" + str(day) + status,
                  F("deliverystatus"): status,
                  F("lastsentat"): f"{day}T12:00:00-03:00", **kw})


class BaselineTests(unittest.TestCase):
    def test_rolling_windows_attribute_found_and_sent_cohorts(self):
        contacts = [
            sent_row("2026-12-23", "delivered"),                 # 7d + 28d
            sent_row("2026-12-10", "bounced",
                     **{F("discoveredat"): "2026-12-01"}),       # 28d only
            sent_row("2026-11-01", "clicked",
                     **{F("discoveredat"): "2026-10-30"}),       # outside both
            row(**{F("suppressed"): True,
                   F("suppressionreason"): "email.verification:no_mx"}),
        ]
        base = ll.baseline(contacts, F, TODAY)
        self.assertEqual(base["7d"]["totals"]["sent"], 1)
        self.assertEqual(base["7d"]["totals"]["delivered"], 1)
        self.assertEqual(base["28d"]["totals"]["sent"], 2)
        self.assertEqual(base["28d"]["totals"]["bounced"], 1)
        self.assertEqual(base["28d"]["totals"]["bounce_rate"], 0.5)
        # found in 28d: delivered + bounced (2026-12-01) + rejected; verified excludes rejected
        self.assertEqual(base["28d"]["totals"]["found"], 3)
        self.assertEqual(base["28d"]["totals"]["verified"], 2)
        self.assertEqual(base["28d"]["category"]["limpeza"]["sent"], 2)
        self.assertEqual(base["28d"]["source"]["co.example"]["sent"], 2)

    def test_replies_are_explicitly_unavailable_not_zero(self):
        totals = ll.baseline([], F, TODAY)["7d"]["totals"]
        self.assertIsNone(totals["replies"])
        self.assertIn("unavailable", totals["replies_status"])

    def test_query_attribution_parsed_from_description(self):
        r = row(description="Public business source; review before outreach.\n"
                            "Discovery query: empresa limpeza São Paulo\n"
                            "Original source URL: https://co.example/x")
        self.assertEqual(ll.query_key(r), "empresa limpeza São Paulo")
        self.assertIn("before query attribution", ll.query_key(row()))


class WeightTests(unittest.TestCase):
    def stats(self, **kw):
        base = {"found": 0, "verified": 0, "sent": 0, "delivered": 0, "opened": 0,
                "clicked": 0, "bounced": 0, "complained": 0, "suppressed": 0}
        base.update(kw)
        return ll._rates(base)

    def test_zero_verified_yield_downweights_to_floor(self):
        weight, reason = ll.weight_for(self.stats(found=6, verified=0))
        self.assertEqual(weight, ll.MIN_WEIGHT)
        self.assertIn("zero verified yield", reason)
        self.assertIn("0/6", reason)

    def test_converting_category_upweights_within_bound(self):
        weight, reason = ll.weight_for(self.stats(
            found=10, verified=10, sent=10, delivered=6, opened=2, clicked=2))
        self.assertGreater(weight, 1.0)
        self.assertLessEqual(weight, ll.MAX_WEIGHT)
        self.assertIn("upweighted", reason)

    def test_bouncing_category_downweights(self):
        weight, _ = ll.weight_for(self.stats(
            found=10, verified=10, sent=10, delivered=2, bounced=8))
        self.assertLess(weight, 0.6)

    def test_insufficient_evidence_keeps_full_weight(self):
        weight, reason = ll.weight_for(self.stats(found=2, verified=2))
        self.assertEqual(weight, 1.0)
        self.assertIn("insufficient evidence", reason)

    def test_journal_entries_carry_reason_and_numbers(self):
        contacts = [row(leadid=str(i), **{F("suppressed"): True,
                    F("suppressionreason"): "email.verification:no_mx",
                    F("category"): "jardinagem"}) for i in range(6)]
        weights, journal, _ = ll.weights_and_journal(contacts, F, TODAY)
        self.assertEqual(weights["category"]["jardinagem"], ll.MIN_WEIGHT)
        entry = next(e for e in journal if e["dimension"] == "category")
        self.assertEqual(entry["found_28d"], 6)
        self.assertEqual(entry["verified_28d"], 0)
        self.assertIn("zero verified yield", entry["reason"])
        self.assertTrue(ll.journal_lines(journal)[0].startswith("LEARNING_JOURNAL {"))


class VerificationTierTests(unittest.TestCase):
    def base_with(self, sent, bounced):
        contacts = [sent_row("2026-12-23", "bounced") for _ in range(bounced)] + \
                   [sent_row("2026-12-23", "delivered") for _ in range(sent - bounced)]
        return ll.baseline(contacts, F, TODAY)

    def test_tiers_rise_with_bounce_rate(self):
        self.assertEqual(ll.verification_tier(self.base_with(20, 0))[0], 0)
        self.assertEqual(ll.verification_tier(self.base_with(20, 1))[0], 1)   # 5%
        self.assertEqual(ll.verification_tier(self.base_with(20, 2))[0], 2)   # 10%
        self.assertEqual(ll.verification_tier(self.base_with(5, 5))[0], 0)    # too few sends

    def test_gate_tightens_but_personal_stays_allowed(self):
        unverified_company = {"sendable": True, "status": "unverified",
                              "confidence": 0.65, "role": False, "personal": False}
        personal = {**unverified_company, "personal": True, "confidence": 0.65}
        role_unverified = {**unverified_company, "role": True}
        valid = {"sendable": True, "status": "valid", "confidence": 0.95,
                 "role": False, "personal": False}
        self.assertTrue(ll.verification_gate(unverified_company, 0)[0])
        self.assertTrue(ll.verification_gate(unverified_company, 1)[0])
        self.assertEqual(ll.verification_gate(role_unverified, 1),
                         (False, "learning_hold_role_unverified"))
        self.assertEqual(ll.verification_gate(unverified_company, 2),
                         (False, "learning_hold_unverified_company"))
        self.assertTrue(ll.verification_gate(personal, 2)[0])  # never held for being personal
        self.assertTrue(ll.verification_gate(valid, 2)[0])
        self.assertFalse(ll.verification_gate(
            {"sendable": False, "reason": "no_mx"}, 0)[0])

    def test_spacing_floor_widens_with_tier(self):
        self.assertEqual(ll.min_send_delay_seconds(0), 60)
        self.assertEqual(ll.min_send_delay_seconds(2), 120)


class OrderingTests(unittest.TestCase):
    def test_downweighted_query_keeps_exploration_slot(self):
        queries = [f"q{i}" for i in range(10)]
        ordered = ll.order_queries(queries, {"q9": 0.25, "q0": 2.0})
        self.assertEqual(ordered[0], "q0")
        self.assertEqual(ordered[2], "q9")  # explored early, not starved

    def test_candidates_ordered_by_weight_with_exploration(self):
        rows = [row(leadid=str(i), emailaddress1=f"a{i}@co.example",
                    **{F("category"): "limpeza" if i else "jardinagem"})
                for i in range(6)]
        weights = {"category": {"limpeza": 2.0, "jardinagem": 0.25}, "source": {}}
        ordered = ll.order_candidates(rows, F, weights,
                                      agent_crm.is_personal_email, agent_crm.role_email)
        self.assertEqual(ordered[4]["leadid"], "0")  # exploration slot
        self.assertNotEqual(ordered[-1]["leadid"], "0")


class IntegrationTests(unittest.TestCase):
    def recent_sent(self, n, bounced):
        day = (datetime.date.fromisoformat(agent_crm.TODAY)
               - datetime.timedelta(days=1)).isoformat()
        return [sent_row(day, "bounced", leadid=f"b{i}",
                         emailaddress1=f"old{i}@x.example",
                         **{F("suppressed"): True}) for i in range(bounced)] + \
               [sent_row(day, "delivered", leadid=f"d{i}",
                         emailaddress1=f"ok{i}@x.example") for i in range(n - bounced)]

    @patch.object(agent_crm.time, "sleep")
    @patch.object(agent_crm, "verify_contact_email", side_effect=lambda e, u="": {
        "sendable": True, "reason": "ok", "status": "unverified", "confidence": 0.65,
        "role": False, "personal": e.endswith("@gmail.com"),
        "catch_all": None, "smtp_code": None, "detail": ""})
    @patch.object(agent_crm, "resend", return_value={"id": "m1"})
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(5, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_tier2_holds_unverified_company_sends_personal_dedupes_and_spaces(
            self, contacts, base, limits, attempts, update, send, verify, sleep):
        # 1/10 bounced in 7d = 10% -> tier 2, but below the >20% pause policy.
        contacts.return_value = self.recent_sent(10, 1) + [
            row(leadid="company", emailaddress1="contato@empresa.example"),
            row(leadid="personal", emailaddress1="dono@gmail.com"),
            row(leadid="dupe", emailaddress1="dono@gmail.com"),
            row(leadid="suppressed", emailaddress1="bad@empresa.example",
                **{F("suppressed"): True}),
        ]
        env = {"RESEND_API_KEY": "k", "EMAIL_FROM": "ServiceApp <sender@example.com>",
               "SEND_DELAY_MIN_SECONDS": "0", "SEND_DELAY_MAX_SECONDS": "0"}
        with patch.dict("os.environ", env):
            self.assertEqual(agent_crm.send_campaign(), 1)
        self.assertEqual([c.args[0] for c in send.call_args_list], ["dono@gmail.com"])
        self.assertIn("List-Unsubscribe", send.call_args.kwargs["headers_extra"])
        # held company contact was not suppressed: no update for it at all
        self.assertNotIn("company", [c.args[0] for c in update.call_args_list])
        self.assertNotIn("dupe", [c.args[0] for c in update.call_args_list])

    @patch.object(agent_crm.time, "sleep")
    @patch.object(agent_crm, "verify_contact_email", return_value={
        "sendable": True, "reason": "ok", "status": "valid", "confidence": 0.95,
        "role": False, "personal": False, "catch_all": None,
        "smtp_code": 250, "detail": ""})
    @patch.object(agent_crm, "resend", return_value={"id": "m1"})
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(99, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_hard_cap_20_and_delay_floor_despite_env(
            self, contacts, base, limits, attempts, update, send, verify, sleep):
        contacts.return_value = [
            row(leadid=str(i), emailaddress1=f"p{i}@empresa.example") for i in range(25)]
        env = {"RESEND_API_KEY": "k", "EMAIL_FROM": "sender@example.com",
               "SEND_DELAY_MIN_SECONDS": "0", "SEND_DELAY_MAX_SECONDS": "0",
               "SEND_TIME_BUDGET_SECONDS": "100000"}
        with patch.dict("os.environ", env):
            self.assertEqual(agent_crm.send_campaign(), 20)
        self.assertEqual(send.call_count, 20)
        self.assertTrue(all(c.args[0] >= 60 for c in sleep.call_args_list))

    @patch.object(agent_crm, "api")
    def test_add_records_discovery_query_in_crm_description(self, api):
        agent_crm.add({"company": "Cleaning Co", "email": "comercial@cleaning.example",
                       "phone": "+5511912345678", "city": "Guarulhos",
                       "category": "limpeza", "source": "https://cleaning.example/contato",
                       "whatsapp": False, "confidence": 0.65,
                       "query": "empresa limpeza São Paulo contato email"})
        description = api.call_args.args[2]["description"]
        self.assertIn("Discovery query: empresa limpeza São Paulo contato email", description)
        self.assertEqual(description.split("Original source URL: ", 1)[1],
                         "https://cleaning.example/contato")

    @patch.object(agent_crm, "resend", return_value={"id": "m1"})
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts", return_value=[])
    def test_weekly_learning_report_goes_to_admin_only(self, contacts, base, send):
        env = {"ADMIN_EMAIL": "admin@example.com", "EMAIL_FROM": "sender@example.com"}
        with patch.dict("os.environ", env):
            agent_crm.learning_weekly()
        self.assertEqual(send.call_args.args[0], "admin@example.com")
        self.assertIn("learning report", send.call_args.args[1])
        self.assertIn("replies=unavailable", send.call_args.args[3])


if __name__ == "__main__":
    unittest.main()
