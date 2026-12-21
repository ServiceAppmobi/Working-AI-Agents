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


    @patch.object(agent_crm, "resend")
    def test_preview_requires_email_from_secret(self, send):
        # No code default sender: EMAIL_FROM secret is required (previous
        # verified address until mobile.serviceapp.mobi is authenticated
        # in Resend, then ServiceApp <info@mobile.serviceapp.mobi>).
        self.assertFalse(hasattr(agent_crm, "DEFAULT_EMAIL_FROM"))
        with patch.dict("os.environ", {"ADMIN_EMAIL": "admin@example.com"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "EMAIL_FROM"):
                agent_crm.send_test_email()
        send.assert_not_called()

    def test_render_email_falls_back_when_app_secrets_are_empty(self):
        with patch.dict("os.environ", {"LANDING_PAGE_URL": "", "APP_PLAY_URL": "", "APP_APPLE_URL": ""}):
            body = agent_crm.render_email("A", "limpeza", "mailto:sender@example.com?subject=Remover")
        self.assertIn("https://mobile.serviceapp.mobi", body)
        self.assertNotIn("play.google.com", body)
        self.assertNotIn("apps.apple.com", body)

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
            "company": "Cleaning Co", "email": "comercial@cleaning.example", "phone": "+5511912345678", "city": "Guarulhos",
            "category": "limpeza", "source": source, "whatsapp": False, "confidence": 0.65,
        })
        payload = api.call_args.args[2]
        self.assertEqual(payload[agent_crm.fld("sourceurl")], "https://cleaning.example/contact")
        self.assertLessEqual(len(payload[agent_crm.fld("sourceurl")]), 100)
        self.assertEqual(payload["description"].split("Original source URL: ", 1)[1], source)
        self.assertEqual(payload["websiteurl"], "https://cleaning.example/contact")

    @patch.object(agent_crm, "api")
    def test_new_brazilian_mobile_is_saved_in_mobilephone_and_telephone1(self, api):
        agent_crm.add({
            "company": "Cleaning Co", "email": "comercial@cleaning.example",
            "phone": "+5511912345678", "city": "Guarulhos", "category": "limpeza",
            "source": "https://cleaning.example/contact", "whatsapp": False, "confidence": 0.65,
        })
        payload = api.call_args.args[2]
        self.assertEqual(payload["telephone1"], "+5511912345678")
        self.assertEqual(payload["mobilephone"], "+5511912345678")

    def test_mobile_classifier_requires_brazilian_mobile_ninth_digit(self):
        self.assertTrue(agent_crm.is_mobile_phone("+5511912345678"))
        self.assertFalse(agent_crm.is_mobile_phone("+5511812345678"))
        self.assertFalse(agent_crm.is_mobile_phone("+551132345678"))

    @patch.object(agent_crm, "api")
    def test_brazilian_landline_is_not_misclassified_as_mobile(self, api):
        agent_crm.add({
            "company": "Cleaning Co", "email": "comercial@cleaning.example",
            "phone": "+551132345678", "city": "Guarulhos", "category": "limpeza",
            "source": "https://cleaning.example/contact", "whatsapp": False, "confidence": 0.65,
        })
        payload = api.call_args.args[2]
        self.assertEqual(payload["telephone1"], "+551132345678")
        self.assertNotIn("mobilephone", payload)

    @patch.object(agent_crm, "api")
    def test_new_contact_with_long_source_path_uses_origin_and_keeps_full_link(self, api):
        source = "https://cleaning.example/" + "a" * 100 + "?utm_source=directory"
        agent_crm.add({
            "company": "Cleaning Co", "email": "comercial@cleaning.example", "phone": "+5511912345678",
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
        self.assertEqual(candidates[0]["phone"], "+5511912345678")
        self.assertEqual(candidates[0]["category"], "limpeza")

    def test_candidate_without_phone_or_email_is_not_added(self):
        candidates = agent_crm.parse(
            "", "https://cleaning.example", "Empresa de limpeza em Guarulhos",
            "Serviços de limpeza em Guarulhos",
        )
        self.assertEqual(candidates, [])

    @patch.object(agent_crm, "getpage", return_value="")
    @patch.object(agent_crm, "add")
    @patch.object(agent_crm, "get_email", return_value=[])
    @patch.object(agent_crm, "get_source", return_value=[])
    @patch.object(agent_crm, "leads_today", return_value=[])
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "cities_for_day", return_value=["Guarulhos"])
    @patch.object(agent_crm, "web_search")
    def test_collection_counts_only_contacts_with_all_required_fields(
        self, search, cities, limits, today, source, email, add, getpage
    ):
        search.side_effect = [
            [
                {"url": "https://[invalid", "title": "Empresa inválida Guarulhos",
                 "content": "Serviços em Guarulhos, telefone (11) 91234-5678, contato@example.com"},
                {"url": "https://directory.example/incomplete", "title": "Empresa A Guarulhos",
                 "content": "Serviços em Guarulhos, comercial@empresa.example"},
                {"url": "https://directory.example/" + "a" * 100, "title": "Empresa B Guarulhos",
                 "content": "Serviços em Guarulhos",
                 "raw_content": "telefone (11) 91234-5678, comercial@empresa.example"},
            ],
            [],
        ]
        with patch("sys.stdout", new_callable=StringIO) as output:
            agent_crm.collect()
        add.assert_called_once()
        self.assertIn("invalid_source=1", output.getvalue())
        self.assertIn("incomplete_or_unrelated=1", output.getvalue())
        self.assertEqual(add.call_args.args[0]["company"], "Empresa B Guarulhos")
        self.assertEqual(add.call_args.args[0]["phone"], "+5511912345678")
        self.assertEqual(add.call_args.args[0]["source"], "https://directory.example/" + "a" * 100)
        self.assertEqual(add.call_args.args[0]["email"], "comercial@empresa.example")

    @patch.object(agent_crm, "getpage", return_value="")
    @patch.object(agent_crm, "add")
    @patch.object(agent_crm, "get_email", return_value=[])
    @patch.object(agent_crm, "get_source", return_value=[])
    @patch.object(agent_crm, "leads_today")
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "cities_for_day", return_value=["Guarulhos"])
    @patch.object(agent_crm, "web_search")
    def test_second_pass_uses_a_different_query_and_stops_at_target(
        self, search, cities, limits, today, source, email, add, getpage
    ):
        today.return_value = [
            {"companyname": "Existing", "emailaddress1": "existing@example.com", "telephone1": "+5511912345678"}
        ] * 21
        search.side_effect = [
            [],
            [
                {"url": "https://cleaning.example", "title": "Empresa de limpeza em Guarulhos",
                 "content": "Serviços em Guarulhos, telefone (11) 91234-5678, contato@cleaning.example"},
                {"url": "https://second.example", "title": "Empresa de limpeza em Guarulhos",
                 "content": "Serviços em Guarulhos, telefone (11) 91234-5678, contato@second.example"},
            ],
        ]
        agent_crm.collect()
        self.assertEqual(search.call_count, 2)
        self.assertNotEqual(search.call_args_list[0].args[0], search.call_args_list[1].args[0])
        add.assert_called_once()

    @patch.object(agent_crm, "leads_today", return_value=[])
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "cities_for_day", return_value=["Guarulhos"])
    @patch.object(agent_crm, "web_search", side_effect=RuntimeError("unavailable"))
    def test_collection_fails_visibly_if_every_search_fails(self, search, cities, limits, today):
        with self.assertRaisesRegex(RuntimeError, "All web searches failed"):
            agent_crm.collect()

    @patch.object(agent_crm.time, "sleep")
    @patch.object(agent_crm, "verify_email", side_effect=lambda email: (
        {"sendable": False, "reason": "user_unknown", "status": "invalid", "confidence": 0.0,
         "role": True, "personal": False, "catch_all": None, "smtp_code": 550, "detail": "user_unknown"}
        if email.startswith("info@other.") else
        {"sendable": True, "reason": "ok", "status": "unverified", "confidence": 0.65,
         "role": False, "personal": False, "catch_all": None, "smtp_code": None, "detail": ""}))
    @patch.object(agent_crm, "resend", return_value={"id": "resend-message-id"})
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_campaign_sends_deliverable_contacts_including_personal(self, leads, base, limits, attempts, update, send, verify, sleep):
        category = agent_crm.fld("category")
        suppressed = agent_crm.fld("suppressed")
        status = agent_crm.fld("status")
        leads.return_value = [
            {"leadid": "eligible", status: "new", "companyname": "Cleaning Co", "emailaddress1": "comercial@cleaning.example", "telephone1": "+5511912345678", "websiteurl": "https://cleaning.example", category: "limpeza"},
            {"leadid": "personal", status: "new", "companyname": "Person", "emailaddress1": "person@gmail.com", "telephone1": "+5511912345678", "websiteurl": "https://person.example", category: "limpeza"},
            {"leadid": "mismatch", status: "new", "companyname": "Mismatch Co", "emailaddress1": "info@other.example", "telephone1": "+5511912345678", "websiteurl": "https://mismatch.example", category: "limpeza"},
            {"leadid": "suppressed", status: "new", "companyname": "Suppressed Co", "emailaddress1": "info@suppressed.example", "telephone1": "+5511912345678", "websiteurl": "https://suppressed.example", category: "limpeza", suppressed: True},
            {"leadid": "unknown", status: "new", "companyname": "Unknown Co", "emailaddress1": "contact@unknown.example", "telephone1": "+5511912345678", "websiteurl": "https://unknown.example", category: "não verificada"},
            {"leadid": "no-phone", status: "new", "companyname": "No Phone Co", "emailaddress1": "info@nophone.example", category: "limpeza"},
        ]
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key", "EMAIL_FROM": "ServiceApp <sender@example.com>"}):
            self.assertEqual(agent_crm.send_campaign(), 3)
        leads.assert_called_once_with(agent_crm.api, agent_crm.fld, "https://crm.example/api/data/v9.2")
        limits.assert_called_once_with()
        attempts.assert_called_once_with(20)
        self.assertEqual(send.call_count, 3)
        self.assertEqual(
            {call.args[0] for call in send.call_args_list},
            {"comercial@cleaning.example", "person@gmail.com", "contact@unknown.example"},
        )
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(send.call_args_list[0].kwargs["headers_extra"]["List-Unsubscribe"], "<mailto:sender@example.com?subject=Remover%20meu%20email>")
        # 3 sends x (sending + sent) + 1 permanent suppression of the
        # user-unknown address rejected before send.
        self.assertEqual(update.call_count, 7)
        suppression = [c for c in update.call_args_list if c.args[0] == "mismatch"]
        self.assertEqual(len(suppression), 1)
        self.assertTrue(suppression[0].args[1][suppressed])
        self.assertIn("email.verification:user_unknown",
                      suppression[0].args[1][agent_crm.fld("suppressionreason")])
        self.assertEqual(update.call_args_list[-1].args[1][agent_crm.fld("status")], "sent")

    @patch.object(agent_crm, "resend")
    @patch.object(agent_crm, "attempts_today", return_value=20)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "campaign_contacts")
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
            "company": emoji_title, "email": "comercial@cleaning.example", "phone": "+5511912345678",
            "city": "Guarulhos", "category": "limpeza", "source": "https://cleaning.example",
            "whatsapp": False, "confidence": 0.65,
        })
        payload = api.call_args.args[2]
        utf16_len = len(payload["companyname"].encode("utf-16-le")) // 2
        self.assertLessEqual(utf16_len, 100)
        self.assertEqual(payload["companyname"], "A" * 98 + "🔧")

    @patch.object(agent_crm, "getpage", return_value="")
    @patch.object(agent_crm, "add")
    @patch.object(agent_crm, "get_email", return_value=[])
    @patch.object(agent_crm, "get_source", return_value=[])
    @patch.object(agent_crm, "leads_today", return_value=[])
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "cities_for_day", return_value=["Guarulhos"])
    @patch.object(agent_crm, "web_search")
    def test_collection_skips_single_dataverse_400_and_continues(
        self, search, cities, limits, today, source, email, add, getpage
    ):
        search.return_value = [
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
        ]
        add.side_effect = [
            RuntimeError('Dataverse HTTP 400: {"error":{"code":"0x80044331","message":"validation error"}}'),
            None,
            None,
            None,
        ]
        with patch("sys.stdout", new_callable=StringIO) as out:
            agent_crm.collect()
        self.assertIn("CRM validation skip:", out.getvalue())
        self.assertIn("crm_skipped=1", out.getvalue())
        self.assertGreaterEqual(add.call_count, 2)

    def test_junk_and_directory_emails_are_filtered_and_domain_email_preferred(self):
        candidates = agent_crm.parse(
            "noreply@hidraulicasilva.com.br contato@guiamais.com.br logo@2x.png "
            "atendimento@hidraulicasilva.com.br a.random@gmail.com (11) 91234-5678",
            "https://www.hidraulicasilva.com.br/contato",
            "Hidráulica Silva - Encanador 24h | GuiaMais",
            "Serviços de hidráulica em São Paulo",
        )
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["email"], "a.random@gmail.com")
        self.assertEqual(candidates[0]["company"], "Hidráulica Silva")

    def test_sendable_email_gate(self):
        unverified = {"verdict": "unverified", "catch_all": None,
                      "smtp_code": None, "detail": "smtp_unreachable:OSError"}
        with patch.object(agent_crm.email_verification, "mx_hosts", return_value=["mx.empresa.com.br"]), \
                patch.object(agent_crm.email_verification, "smtp_probe", return_value=unverified):
            # SMTP probe unverified (e.g. port 25 blocked in Actions) must
            # not reject an otherwise good address.
            self.assertEqual(agent_crm.sendable_email("contato@empresa.com.br", "https://www.empresa.com.br"), (True, "ok"))
            # Personal addresses are welcome (small entrepreneurs / private
            # individuals) and need no domain match with the source site.
            self.assertEqual(agent_crm.sendable_email("dono@gmail.com", "https://empresa.com.br"), (True, "ok"))
            self.assertEqual(agent_crm.sendable_email("maria@bol.com.br", "https://empresa.com.br"), (True, "ok"))
            self.assertEqual(agent_crm.sendable_email("noreply@empresa.com.br", "https://empresa.com.br")[1], "invalid")
            # No domain-must-match-website requirement (directory listings,
            # small entrepreneurs): another business domain is fine.
            self.assertEqual(agent_crm.sendable_email("contato@outra.com.br", "https://empresa.com.br"), (True, "ok"))
        with patch.object(agent_crm.email_verification, "mx_hosts", return_value=[]):
            self.assertEqual(agent_crm.sendable_email("contato@empresa.com.br", "https://empresa.com.br")[1], "no_mx")
            self.assertEqual(agent_crm.sendable_email("dono@gmail.com", "https://empresa.com.br")[1], "no_mx")
        with patch.object(agent_crm.email_verification, "mx_hosts", return_value=None):
            self.assertEqual(agent_crm.sendable_email("contato@empresa.com.br", "https://empresa.com.br"),
                             (False, "mx_unverified"))
        for verdict in ("user_unknown", "mailbox_full"):
            probe = {"verdict": verdict, "catch_all": None, "smtp_code": 550, "detail": verdict}
            with patch.object(agent_crm.email_verification, "mx_hosts", return_value=["mx.empresa.com.br"]), \
                    patch.object(agent_crm.email_verification, "smtp_probe", return_value=probe):
                self.assertEqual(agent_crm.sendable_email("x@empresa.com.br", "https://empresa.com.br"),
                                 (False, verdict))

    def test_personal_email_only_produces_candidate_with_personal_priority_score(self):
        candidates = agent_crm.parse(
            "eletricista autonomo joao.silva@gmail.com (11) 91234-5678",
            "https://www.eletricistajoao.com.br/contato",
            "Eletricista João Silva",
            "Serviços de elétrica em São Paulo",
        )
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["email"], "joao.silva@gmail.com")
        self.assertEqual(candidates[0]["confidence"], 0.9)

    def test_only_junk_emails_produces_no_candidate(self):
        candidates = agent_crm.parse(
            "noreply@empresa.com.br privacidade@empresa.com.br contato@getninjas.com.br (11) 91234-5678",
            "https://empresa.com.br",
            "Empresa de Limpeza",
            "Serviços de limpeza em São Paulo",
        )
        self.assertEqual(candidates, [])


    def _sync_with(self, items, lead):
        resp = Mock(status_code=200, ok=True)
        resp.json.return_value = {"data": items, "has_more": False}
        with patch.object(agent_crm.requests, "get", return_value=resp), \
                patch.object(agent_crm, "api", return_value={"value": [lead]}), \
                patch.object(agent_crm, "update") as update, \
                patch.dict("os.environ", {"RESEND_API_KEY": "test-key"}):
            agent_crm.sync()
        return update

    def test_resend_sync_hard_bounce_and_complaint_suppress_permanently(self):
        for item in (
            {"id": "msg-1", "last_event": "bounced",
             "bounce": {"type": "Permanent", "subType": "NoEmail", "message": "User unknown"}},
            {"id": "msg-1", "last_event": "bounced",
             "bounce": {"type": "Transient", "subType": "MailboxFull", "message": "Mailbox full"}},
            {"id": "msg-1", "last_event": "complained"},
            {"id": "msg-1", "last_event": "suppressed"},
        ):
            update = self._sync_with([item], {"leadid": "lead-1"})
            payload = update.call_args.args[1]
            self.assertTrue(payload[agent_crm.fld("suppressed")], item)
            self.assertEqual(payload[agent_crm.fld("status")], "suppressed", item)

    def test_resend_sync_soft_bounce_pauses_then_suppresses_after_max_attempts(self):
        item = {"id": "msg-soft", "last_event": "bounced",
                "bounce": {"type": "Transient", "message": "421 try again later"}}
        update = self._sync_with([item], {"leadid": "lead-1"})
        payload = update.call_args.args[1]
        self.assertFalse(payload[agent_crm.fld("suppressed")])
        self.assertEqual(payload[agent_crm.fld("status")], "new")
        self.assertEqual(payload[agent_crm.fld("deliverystatus")], "soft_bounced")
        count, next_retry, last_id = agent_crm.soft_bounce_state(
            {agent_crm.fld("suppressionreason"): payload[agent_crm.fld("suppressionreason")]})
        self.assertEqual(count, 1)
        self.assertEqual(last_id, "msg-soft")
        self.assertGreater(next_retry.isoformat(), agent_crm.TODAY)
        # Re-syncing the same bounce must not count it twice.
        update = self._sync_with([item], {
            "leadid": "lead-1",
            agent_crm.fld("suppressionreason"): payload[agent_crm.fld("suppressionreason")]})
        update.assert_not_called()
        # Third soft bounce exhausts retries and suppresses permanently.
        exhausted = {"leadid": "lead-1", agent_crm.fld("suppressionreason"):
                     "soft_bounce:count=2;next_retry=2020-01-01;resendid=msg-old;reason=x"}
        update = self._sync_with([item], exhausted)
        payload = update.call_args.args[1]
        self.assertTrue(payload[agent_crm.fld("suppressed")])
        self.assertIn("soft_bounce_exhausted", payload[agent_crm.fld("suppressionreason")])

    @patch.object(agent_crm.time, "sleep")
    @patch.object(agent_crm, "verify_email", return_value={
        "sendable": True, "reason": "ok", "status": "valid", "confidence": 0.95,
        "role": False, "personal": False, "catch_all": False, "smtp_code": 250, "detail": ""})
    @patch.object(agent_crm, "resend", return_value={"id": "retry-id"})
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_send_skips_suppressed_elsewhere_and_soft_bounce_pause(
            self, contacts, base, limits, attempts, update, send, verify, sleep):
        status, suppressed = agent_crm.fld("status"), agent_crm.fld("suppressed")
        reason = agent_crm.fld("suppressionreason")
        row = lambda leadid, email, **extra: {
            "leadid": leadid, "companyname": "Co", "emailaddress1": email,
            "telephone1": "+5511912345678", "websiteurl": "https://empresa.example",
            agent_crm.fld("category"): "limpeza", status: "new", **extra}
        contacts.return_value = [
            # Same address suppressed on another CRM row: never mail again.
            row("dup", "contato@empresa.example"),
            row("old", "contato@empresa.example", **{status: "suppressed", suppressed: True}),
            # Soft bounce still in its pause window.
            row("paused", "pausado@empresa.example", **{
                "websiteurl": "https://empresa.example",
                reason: "soft_bounce:count=1;next_retry=2999-01-01;resendid=m1;reason=x"}),
            # Soft bounce pause over: retry with a fresh idempotency key.
            row("retry", "retry@empresa.example", **{
                reason: "soft_bounce:count=1;next_retry=2020-01-01;resendid=m2;reason=x"}),
        ]
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key",
                                       "EMAIL_FROM": "ServiceApp <sender@example.com>"}):
            self.assertEqual(agent_crm.send_campaign(), 1)
        self.assertEqual(send.call_args.args[0], "retry@empresa.example")
        self.assertEqual(send.call_args.kwargs["idempotency_key"],
                         "serviceapp-prospect-retry-retry1")

    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "api", return_value={"value": [{"leadid": "lead-1"}]})
    @patch.object(agent_crm.requests, "get")
    def test_resend_sync_preserves_opened_and_clicked_events(self, get, api, update):
        resp = Mock(status_code=200, ok=True)
        resp.json.return_value = {
            "data": [
                {"id": "msg-1", "last_event": "opened"},
                {"id": "msg-2", "last_event": "clicked"},
            ],
            "has_more": False,
        }
        get.return_value = resp
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key"}):
            agent_crm.sync()
        self.assertEqual(update.call_count, 2)
        self.assertEqual(
            [call.args[1][agent_crm.fld("deliverystatus")] for call in update.call_args_list],
            ["opened", "clicked"],
        )

    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "api", return_value={"value": [{
        "leadid": "lead-1", agent_crm.fld("deliverystatus"): "opened"}]})
    @patch.object(agent_crm.requests, "get")
    def test_resend_sync_does_not_downgrade_opened_to_delivered(self, get, api, update):
        resp = Mock(status_code=200, ok=True)
        resp.json.return_value = {
            "data": [{"id": "msg-1", "last_event": "delivered"}],
            "has_more": False,
        }
        get.return_value = resp
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key"}):
            agent_crm.sync()
        update.assert_not_called()


    @patch.object(agent_crm.requests, "post")
    def test_resend_error_reports_provider_reason_and_sender_domain(self, post):
        response = Mock(status_code=403, ok=False)
        response.json.return_value = {
            "name": "validation_error",
            "message": "The mobile.serviceapp.mobi domain is not verified. "
                       "Please, add and verify your domain.",
        }
        post.return_value = response
        with patch.dict("os.environ", {
                "RESEND_API_KEY": "test-key",
                "EMAIL_FROM": ' "ServiceApp <info@mobile.serviceapp.mobi>" '}):
            with self.assertRaises(agent_crm.ResendError) as ctx:
                agent_crm.resend("empresa@example.com", "Subject", "<p>Body</p>")
        self.assertEqual(ctx.exception.status, 403)
        self.assertEqual(ctx.exception.name, "validation_error")
        self.assertIn("mobile.serviceapp.mobi domain is not verified", str(ctx.exception))
        self.assertIn("sender domain: mobile.serviceapp.mobi", str(ctx.exception))
        self.assertNotIn("test-key", str(ctx.exception))
        # Surrounding whitespace/quotes copied into the secret are stripped.
        self.assertEqual(post.call_args.kwargs["json"]["from"],
                         "Pawel da ServiceApp <info@mobile.serviceapp.mobi>")

    def _campaign_leads(self, specs):
        status = agent_crm.fld("status")
        delivery = agent_crm.fld("deliverystatus")
        category = agent_crm.fld("category")
        return [{"leadid": lead_id, status: state, delivery: delivered,
                 "companyname": "Empresa " + lead_id,
                 "emailaddress1": lead_id + "@empresa.example",
                 "telephone1": "+5511912345678",
                 "websiteurl": "https://empresa.example", category: "limpeza"}
                for lead_id, state, delivered in specs]

    @patch.object(agent_crm.time, "sleep")
    @patch.object(agent_crm, "verify_email", return_value={
        "sendable": True, "reason": "ok", "status": "unverified",
        "confidence": 0.65, "role": False, "personal": False,
        "catch_all": None, "smtp_code": None, "detail": ""})
    @patch.object(agent_crm, "resend", side_effect=agent_crm.ResendError(
        403, "validation_error",
        "Resend POST /emails failed (HTTP 403 validation_error): "
        "The example.com domain is not verified. [sender domain: example.com]"))
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_campaign_aborts_on_provider_403_without_burning_contacts(
            self, leads, base, limits, attempts, update, send, verify, sleep):
        leads.return_value = self._campaign_leads(
            [("one", "new", "discovered"), ("two", "new", "discovered"),
             ("three", "new", "discovered")])
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key",
                                       "EMAIL_FROM": "ServiceApp <sender@example.com>"}):
            self.assertEqual(agent_crm.send_campaign(), 0)
        # One attempt only: no 60s delays spent failing the whole batch.
        self.assertEqual(send.call_count, 1)
        sleep.assert_not_called()
        # The attempted contact stays retryable and does not consume the cap.
        last = update.call_args_list[-1]
        self.assertEqual(last.args[0], "one")
        self.assertEqual(last.args[1][agent_crm.fld("status")], "new")
        self.assertIsNone(last.args[1][agent_crm.fld("lastsentat")])

    @patch.object(agent_crm.time, "sleep")
    @patch.object(agent_crm, "verify_email", return_value={
        "sendable": True, "reason": "ok", "status": "unverified",
        "confidence": 0.65, "role": False, "personal": False,
        "catch_all": None, "smtp_code": None, "detail": ""})
    @patch.object(agent_crm, "resend", return_value={"id": "resend-message-id"})
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_campaign_retries_failed_before_new_and_skips_unknown_delivery(
            self, leads, base, limits, attempts, update, send, verify, sleep):
        leads.return_value = self._campaign_leads(
            [("new-one", "new", "discovered"),
             ("failed-one", "failed", "failed"),
             ("unknown-one", "failed", "unknown")])
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key",
                                       "EMAIL_FROM": "ServiceApp <sender@example.com>"}):
            self.assertEqual(agent_crm.send_campaign(), 2)
        self.assertEqual([call.args[0] for call in send.call_args_list],
                         ["failed-one@empresa.example", "new-one@empresa.example"])

    @patch.object(agent_crm.time, "sleep")
    @patch.object(agent_crm, "verify_email", return_value={
        "sendable": True, "reason": "ok", "status": "unverified",
        "confidence": 0.65, "role": False, "personal": False,
        "catch_all": None, "smtp_code": None, "detail": ""})
    @patch.object(agent_crm, "resend", return_value={"id": "resend-message-id"})
    @patch.object(agent_crm, "update")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_campaign_defers_sends_beyond_time_budget(
            self, leads, base, limits, attempts, update, send, verify, sleep):
        leads.return_value = self._campaign_leads(
            [("one", "new", "discovered"), ("two", "new", "discovered"),
             ("three", "new", "discovered")])
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key",
                                       "EMAIL_FROM": "ServiceApp <sender@example.com>",
                                       "SEND_TIME_BUDGET_SECONDS": "10"}):
            self.assertEqual(agent_crm.send_campaign(), 1)
        self.assertEqual(send.call_count, 1)
        sleep.assert_not_called()

    @patch.object(agent_crm.requests, "post")
    def test_dataverse_token_is_reused_until_near_expiry(self, post):
        agent_crm._TOKEN_CACHE.update({"identity": None, "value": None, "expires_at": 0.0})
        response = Mock()
        response.json.return_value = {"access_token": "cached-test-token", "expires_in": 3600}
        post.return_value = response
        env = {"DATAVERSE_TENANT_ID": "tenant", "DATAVERSE_CLIENT_ID": "client",
               "DATAVERSE_CLIENT_SECRET": "secret", "DATAVERSE_URL": "https://org.example"}
        with patch.dict("os.environ", env, clear=False), patch.object(agent_crm.time, "monotonic", side_effect=[100.0, 101.0]):
            self.assertEqual(agent_crm.token(), "cached-test-token")
            self.assertEqual(agent_crm.token(), "cached-test-token")
        post.assert_called_once()
        agent_crm._TOKEN_CACHE.update({"identity": None, "value": None, "expires_at": 0.0})


class CampaignBounceCircuitBreakerTests(unittest.TestCase):
    @patch.object(agent_crm, "verify_contact_email")
    @patch.object(agent_crm, "resend")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_campaign_pauses_before_sending_when_two_bounces_are_recorded(
        self, contacts, base, limits, attempts, send, verify
    ):
        status = agent_crm.fld("status")
        resend_id = agent_crm.fld("resendid")
        delivery = agent_crm.fld("deliverystatus")
        suppressed = agent_crm.fld("suppressed")
        reason = agent_crm.fld("suppressionreason")
        contacts.return_value = [
            {"leadid": "bounce-1", status: "suppressed", resend_id: "msg-1",
             delivery: "bounced", suppressed: True, reason: "email.bounced: unknown user"},
            {"leadid": "bounce-2", status: "suppressed", resend_id: "msg-2",
             delivery: "bounced", suppressed: True, reason: "email.bounced: unknown user"},
            {"leadid": "delivered-1", status: "sent", resend_id: "msg-3",
             delivery: "delivered", suppressed: False},
        ]
        with patch.dict("os.environ", {
            "RESEND_API_KEY": "test-key",
            "EMAIL_FROM": "ServiceApp <sender@example.com>",
        }):
            self.assertEqual(agent_crm.send_campaign(), 0)
        send.assert_not_called()
        verify.assert_not_called()

    @patch.object(agent_crm, "verify_contact_email")
    @patch.object(agent_crm, "resend")
    @patch.object(agent_crm, "attempts_today", return_value=0)
    @patch.object(agent_crm, "campaign_limits", return_value=(20, 22, 0))
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "campaign_contacts")
    def test_campaign_pauses_when_prior_delivery_evidence_is_incomplete(
        self, contacts, base, limits, attempts, send, verify
    ):
        status = agent_crm.fld("status")
        resend_id = agent_crm.fld("resendid")
        delivery = agent_crm.fld("deliverystatus")
        contacts.return_value = [
            {"leadid": "pending", status: "sent", resend_id: "msg-pending",
             delivery: "sent"},
        ]
        with patch.dict("os.environ", {
            "RESEND_API_KEY": "test-key",
            "EMAIL_FROM": "ServiceApp <sender@example.com>",
        }):
            self.assertEqual(agent_crm.send_campaign(), 0)
        send.assert_not_called()
        verify.assert_not_called()
