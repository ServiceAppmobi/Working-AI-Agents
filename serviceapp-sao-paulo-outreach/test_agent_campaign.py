import unittest
from io import StringIO
from unittest.mock import patch
from unittest.mock import Mock

import agent_crm
import requests


class CampaignGuardTests(unittest.TestCase):
    @patch.object(agent_crm, "resend")
    def test_preview_uses_the_same_mailto_unsubscribe_as_campaign(self, send):
        with patch.dict("os.environ", {"EMAIL_FROM": "ServiceApp <sender@example.com>",
                                       "ADMIN_EMAIL": "admin@example.com"}, clear=False):
            agent_crm.send_test_email()
        self.assertIn("mailto:sender@example.com?subject=Remover%20meu%20email", send.call_args.args[2])
        self.assertNotIn("/unsubscribe?token=preview", send.call_args.args[2])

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
        long_path = "https://example.com/" + "a" * 100
        self.assertEqual(agent_crm.compact_source_url(long_path), "https://example.com")
        self.assertEqual(agent_crm.compact_source_url("https://[invalid"), "")

    @patch.object(agent_crm, "api")
    def test_new_contact_keeps_original_source_in_description(self, api):
        source = "https://cleaning.example/contact?utm_source=directory"
        agent_crm.add({
            "company": "Cleaning Co", "email": "comercial@cleaning.example", "phone": "11912345678", "city": "Guarulhos",
            "category": "limpeza", "source": source, "whatsapp": False, "confidence": 0.65,
        })
        payload = api.call_args.args[2]
        self.assertEqual(payload[agent_crm.fld("sourceurl")], "https://cleaning.example/contact")
        self.assertLessEqual(len(payload[agent_crm.fld("sourceurl")]), 100)
        self.assertEqual(payload["description"].split("Original source URL: ", 1)[1], source)
        self.assertEqual(payload["websiteurl"], "https://cleaning.example/contact")

    @patch.object(agent_crm, "api")
    def test_new_contact_with_long_source_path_uses_origin_and_keeps_full_link(self, api):
        source = "https://cleaning.example/" + "a" * 100 + "?utm_source=directory"
        agent_crm.add({
            "company": "Cleaning Co", "email": "comercial@cleaning.example", "phone": "11912345678",
            "city": "Guarulhos", "category": "limpeza", "source": source, "whatsapp": False,
            "confidence": 0.65,
        })
        payload = api.call_args.args[2]
        self.assertEqual(payload[agent_crm.fld("sourceurl")], "https://cleaning.example")
        self.assertEqual(payload["websiteurl"], "https://cleaning.example")
        self.assertIn("Original source URL: " + source, payload["description"])

    def test_new_contact_without_any_required_field_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "name, email, and phone"):
            agent_crm.add({
                "company": "Cleaning Co", "email": "comercial@cleaning.example", "phone": None,
                "city": "Guarulhos", "category": "limpeza", "source": "https://cleaning.example",
                "whatsapp": False, "confidence": 0.65,
            })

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

    def test_candidate_requires_name_phone_and_business_email(self):
        candidates = agent_crm.parse(
            "", "https://directory.example", "Empresa de limpeza em Guarulhos",
            "Serviços de limpeza em Guarulhos, telefone (11) 91234-5678, comercial@cleaning.example",
        )
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["email"], "comercial@cleaning.example")
        self.assertEqual(candidates[0]["phone"], "11912345678")
        self.assertEqual(candidates[0]["category"], "limpeza")

    def test_candidate_without_phone_or_email_is_not_added(self):
        candidates = agent_crm.parse(
            "", "https://cleaning.example", "Empresa de limpeza em Guarulhos",
            "Serviços de limpeza em Guarulhos",
        )
        self.assertEqual(candidates, [])

    @patch.object(agent_crm, "add")
    @patch.object(agent_crm, "get_email", return_value=[])
    @patch.object(agent_crm, "get_source", return_value=[])
    @patch.object(agent_crm, "leads_today", return_value=[])
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "cities_for_day", return_value=["Guarulhos"])
    @patch.object(agent_crm.requests, "post")
    def test_collection_counts_only_contacts_with_all_required_fields(
        self, post, cities, limits, today, source, email, add
    ):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [
            {"url": "https://[invalid", "title": "Empresa inválida Guarulhos",
             "content": "Serviços em Guarulhos, telefone (11) 91234-5678, contato@example.com"},
            {"url": "https://directory.example/incomplete", "title": "Empresa A Guarulhos",
             "content": "Serviços em Guarulhos, comercial@empresa.example"},
            {"url": "https://directory.example/" + "a" * 100, "title": "Empresa B Guarulhos",
             "content": "Serviços em Guarulhos",
             "raw_content": "telefone (11) 91234-5678, comercial@empresa.example"},
        ]}
        empty_response = Mock()
        empty_response.json.return_value = {"results": []}
        post.side_effect = [response, empty_response]
        with patch.dict("os.environ", {"TAVILY_API_KEY": "test-key"}), \
             patch("sys.stdout", new_callable=StringIO) as output:
            agent_crm.collect()
        add.assert_called_once()
        self.assertIn("invalid_source=1", output.getvalue())
        self.assertIn("incomplete_or_unrelated=1", output.getvalue())
        self.assertTrue(post.call_args.kwargs["json"]["include_raw_content"])
        self.assertEqual(add.call_args.args[0]["company"], "Empresa B Guarulhos")
        self.assertEqual(add.call_args.args[0]["phone"], "11912345678")
        self.assertEqual(add.call_args.args[0]["source"], "https://directory.example/" + "a" * 100)
        self.assertEqual(add.call_args.args[0]["email"], "comercial@empresa.example")

    @patch.object(agent_crm, "add")
    @patch.object(agent_crm, "get_email", return_value=[])
    @patch.object(agent_crm, "get_source", return_value=[])
    @patch.object(agent_crm, "leads_today")
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "cities_for_day", return_value=["Guarulhos"])
    @patch.object(agent_crm.requests, "post")
    def test_second_pass_uses_a_different_query_and_stops_at_target(
        self, post, cities, limits, today, source, email, add
    ):
        today.return_value = [
            {"companyname": "Existing", "emailaddress1": "existing@example.com", "telephone1": "11912345678"}
        ] * 21
        first = Mock()
        first.json.return_value = {"results": []}
        second = Mock()
        second.json.return_value = {"results": [
            {"url": "https://cleaning.example", "title": "Empresa de limpeza em Guarulhos",
             "content": "Serviços em Guarulhos, telefone (11) 91234-5678, contato@cleaning.example"},
            {"url": "https://second.example", "title": "Empresa de limpeza em Guarulhos",
             "content": "Serviços em Guarulhos, telefone (11) 91234-5678, contato@second.example"},
        ]}
        post.side_effect = [first, second]
        with patch.dict("os.environ", {"TAVILY_API_KEY": "test-key"}):
            agent_crm.collect()
        self.assertEqual(post.call_count, 2)
        self.assertNotEqual(post.call_args_list[0].kwargs["json"]["query"],
                            post.call_args_list[1].kwargs["json"]["query"])
        add.assert_called_once()

    @patch.object(agent_crm, "leads_today", return_value=[])
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "cities_for_day", return_value=["Guarulhos"])
    @patch.object(agent_crm.requests, "post", side_effect=requests.ConnectionError("unavailable"))
    def test_collection_fails_visibly_if_every_search_fails(self, post, cities, limits, today):
        with patch.dict("os.environ", {"TAVILY_API_KEY": "test-key"}):
            with self.assertRaisesRegex(RuntimeError, "All Tavily searches failed"):
                agent_crm.collect()

    @patch.object(agent_crm, "resend", return_value={"id": "resend-message-id"})
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "campaign_leads")
    def test_campaign_sends_complete_unsuppressed_contacts_regardless_of_category(self, leads, limits, attempts, update, send):
        category = agent_crm.fld("category")
        suppressed = agent_crm.fld("suppressed")
        leads.return_value = [
            {"leadid": "eligible", "companyname": "Cleaning Co", "emailaddress1": "comercial@cleaning.example", "telephone1": "11912345678", category: "limpeza"},
            {"leadid": "personal", "companyname": "Person", "emailaddress1": "person@gmail.com", "telephone1": "11912345678", category: "limpeza"},
            {"leadid": "suppressed", "companyname": "Suppressed Co", "emailaddress1": "info@suppressed.example", "telephone1": "11912345678", category: "limpeza", suppressed: True},
            {"leadid": "unknown", "companyname": "Unknown Co", "emailaddress1": "contact@unknown.example", "telephone1": "11912345678", category: "não verificada"},
            {"leadid": "no-phone", "companyname": "No Phone Co", "emailaddress1": "info@nophone.example", category: "limpeza"},
        ]
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key", "EMAIL_FROM": "ServiceApp <sender@example.com>"}):
            self.assertEqual(agent_crm.send_campaign(), 3)
        leads.assert_called_once_with("new")
        limits.assert_called_once_with()
        attempts.assert_called_once_with(20)
        self.assertEqual(send.call_count, 3)
        self.assertEqual(
            {call.args[0] for call in send.call_args_list},
            {"comercial@cleaning.example", "person@gmail.com", "contact@unknown.example"},
        )
        self.assertEqual(send.call_args_list[0].kwargs["headers_extra"]["List-Unsubscribe"], "<mailto:sender@example.com?subject=Remover%20meu%20email>")
        self.assertEqual(update.call_count, 6)
        self.assertEqual(update.call_args_list[-1].args[1][agent_crm.fld("status")], "sent")

    @patch.object(agent_crm, "resend")
    @patch.object(agent_crm, "attempts_today", return_value=agent_crm.MAX_SEND)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "campaign_leads")
    def test_campaign_respects_daily_send_cap(self, leads, limits, attempts, send):
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key", "EMAIL_FROM": "sender@example.com"}):
            self.assertEqual(agent_crm.send_campaign(), 0)
        leads.assert_not_called()
        limits.assert_called_once_with()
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

    @patch.object(agent_crm, "api")
    def test_companyname_with_emojis_fits_dataverse_utf16_limit(self, api):
        # 98 ASCII chars + 2 emojis = 100 Python chars, but 102 UTF-16 code units
        emoji_title = "A" * 98 + "🔧⚡"
        agent_crm.add({
            "company": emoji_title, "email": "comercial@cleaning.example", "phone": "11912345678",
            "city": "Guarulhos", "category": "limpeza", "source": "https://cleaning.example",
            "whatsapp": False, "confidence": 0.65,
        })
        payload = api.call_args.args[2]
        utf16_len = len(payload["companyname"].encode("utf-16-le")) // 2
        self.assertLessEqual(utf16_len, 100)
        self.assertEqual(payload["companyname"], "A" * 98 + "🔧")

    @patch.object(agent_crm, "add")
    @patch.object(agent_crm, "get_email", return_value=[])
    @patch.object(agent_crm, "get_source", return_value=[])
    @patch.object(agent_crm, "leads_today", return_value=[])
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "cities_for_day", return_value=["Guarulhos"])
    @patch.object(agent_crm.requests, "post")
    def test_collection_skips_single_dataverse_400_and_continues(
        self, post, cities, limits, today, source, email, add
    ):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [
            {
                "url": "https://first.example/contato",
                "title": "Empresa Limpeza Um",
                "content": "Serviços de limpeza em Guarulhos (11) 91234-5678 um@first.example",
            },
            {
                "url": "https://second.example/contato",
                "title": "Empresa Limpeza Dois",
                "content": "Serviços de limpeza em Guarulhos (11) 98765-4321 dois@second.example",
            },
        ]}
        post.return_value = response
        add.side_effect = [
            RuntimeError('Dataverse HTTP 400: {"error":{"code":"0x80044331","message":"validation error"}}'),
            None,
            None,
            None,
        ]
        with patch.dict("os.environ", {"TAVILY_API_KEY": "test-key"}):
            with patch("sys.stdout", new_callable=StringIO) as out:
                agent_crm.collect()
        self.assertIn("CRM validation skip:", out.getvalue())
        self.assertIn("crm_skipped=1", out.getvalue())
        self.assertGreaterEqual(add.call_count, 2)

