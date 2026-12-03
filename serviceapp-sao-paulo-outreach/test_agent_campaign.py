import unittest
from unittest.mock import patch
from unittest.mock import Mock

import agent_crm


class CampaignGuardTests(unittest.TestCase):
    def test_render_email_falls_back_when_app_secrets_are_empty(self):
        with patch.dict("os.environ", {"LANDING_PAGE_URL": "", "APP_PLAY_URL": "", "APP_APPLE_URL": ""}):
            body = agent_crm.render_email("A", "limpeza", "mailto:sender@example.com?subject=Remover")
        self.assertIn("https://mobile.serviceapp.mobi", body)
        self.assertIn("play.google.com/store/apps/details?id=pl.serviceapp", body)
        self.assertIn("apps.apple.com/ie/app/pl-serviceapp/id1253478797", body)

    def test_source_url_fits_existing_crm_limit_and_keeps_original_evidence(self):
        source = "https://cleaning.example/contact?utm_source=directory&id=123#email"
        compact = agent_crm.compact_source_url(source)
        self.assertEqual(compact, "https://cleaning.example/contact")
        self.assertLessEqual(len(compact), 100)
        self.assertEqual(agent_crm.compact_source_url("https://example.com/" + "a" * 100), "")

    @patch.object(agent_crm, "api")
    def test_new_contact_keeps_original_source_in_description(self, api):
        source = "https://cleaning.example/contact?utm_source=directory"
        agent_crm.add({
            "company": "Cleaning Co", "email": "", "phone": None, "city": "Guarulhos",
            "category": "limpeza", "source": source, "whatsapp": False, "confidence": 0.65,
        })
        payload = api.call_args.args[2]
        self.assertEqual(payload[agent_crm.fld("sourceurl")], "https://cleaning.example/contact")
        self.assertLessEqual(len(payload[agent_crm.fld("sourceurl")]), 100)
        self.assertEqual(payload["description"].split("Original source URL: ", 1)[1], source)
        self.assertEqual(payload["websiteurl"], "https://cleaning.example/contact")

    @patch.object(agent_crm, "api")
    def test_source_dedup_keeps_query_pages_distinct_and_finds_legacy_rows(self, api):
        source_id = "https://directory.example/profile?id=1"
        compact = "https://directory.example/profile"
        api.return_value = {"value": [
            {
                "leadid": "different",
                "description": "Public source\nOriginal source URL: https://directory.example/profile?id=2",
                agent_crm.fld("sourceurl"): compact,
            },
            {
                "leadid": "same",
                "description": "Public source\nOriginal source URL: " + source_id,
                agent_crm.fld("sourceurl"): compact,
            },
        ]}
        self.assertEqual(agent_crm.get_source(source_id)[0]["leadid"], "same")

        legacy = "https://directory.example/profile?id=3"
        api.return_value = {"value": [
            {"leadid": "legacy", "description": "Public business source", agent_crm.fld("sourceurl"): legacy},
        ]}
        self.assertEqual(agent_crm.get_source(legacy)[0]["leadid"], "legacy")

    def test_public_candidate_does_not_imply_marketing_approval(self):
        candidates = agent_crm.parse(
            "", "https://cleaning.example", "Empresa de limpeza em Guarulhos",
            "Serviços de limpeza em Guarulhos",
        )
        self.assertEqual(len(candidates), 1)
        self.assertIsNone(candidates[0]["email"])
        self.assertEqual(candidates[0]["category"], "limpeza")

    @patch.object(agent_crm, "resend", return_value={"id": "resend-message-id"})
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_leads")
    def test_campaign_sends_only_eligible_business_contacts(self, leads, attempts, update, send):
        category = agent_crm.fld("category")
        suppressed = agent_crm.fld("suppressed")
        leads.return_value = [
            {"leadid": "eligible", "companyname": "Cleaning Co", "emailaddress1": "comercial@cleaning.example", category: "limpeza"},
            {"leadid": "personal", "companyname": "Person", "emailaddress1": "person@gmail.com", category: "limpeza"},
            {"leadid": "suppressed", "companyname": "Suppressed Co", "emailaddress1": "info@suppressed.example", category: "limpeza", suppressed: True},
            {"leadid": "unknown", "companyname": "Unknown Co", "emailaddress1": "contact@unknown.example", category: "não verificada"},
        ]
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key", "EMAIL_FROM": "ServiceApp <sender@example.com>"}):
            self.assertEqual(agent_crm.send_campaign(), 1)
        leads.assert_called_once_with("new")
        attempts.assert_called_once_with()
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0], "comercial@cleaning.example")
        self.assertEqual(send.call_args.kwargs["headers_extra"]["List-Unsubscribe"], "<mailto:sender@example.com?subject=Remover%20meu%20email>")
        self.assertEqual(update.call_count, 2)
        self.assertEqual(update.call_args_list[-1].args[1][agent_crm.fld("status")], "sent")

    @patch.object(agent_crm, "resend")
    @patch.object(agent_crm, "attempts_today", return_value=agent_crm.MAX_SEND)
    @patch.object(agent_crm, "campaign_leads")
    def test_campaign_respects_daily_send_cap(self, leads, attempts, send):
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key", "EMAIL_FROM": "sender@example.com"}):
            self.assertEqual(agent_crm.send_campaign(), 0)
        leads.assert_not_called()
        send.assert_not_called()

    @patch.object(agent_crm.requests, "get")
    def test_resend_sync_reports_safe_provider_auth_reason(self, get):
        response = Mock(status_code=401, ok=False)
        response.json.return_value = {"message": "API key is restricted to only send emails."}
        get.return_value = response
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key"}):
            with self.assertRaisesRegex(
                RuntimeError,
                r"HTTP 401\): API key is restricted to only send emails",
            ):
                agent_crm.sync()
        self.assertNotIn("test-key", str(response.json.return_value))
