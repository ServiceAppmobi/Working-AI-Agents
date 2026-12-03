import unittest
from unittest.mock import patch

import agent_crm


class CampaignGuardTests(unittest.TestCase):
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

    def test_public_candidate_does_not_imply_marketing_approval(self):
        candidates = agent_crm.parse(
            "", "https://cleaning.example", "Empresa de limpeza em Guarulhos",
            "Serviços de limpeza em Guarulhos",
        )
        self.assertEqual(len(candidates), 1)
        self.assertIsNone(candidates[0]["email"])
        self.assertEqual(candidates[0]["category"], "limpeza")

    @patch.object(agent_crm, "resend")
    def test_campaign_is_blocked_even_with_ids(self, send):
        with self.assertRaises(RuntimeError):
            agent_crm.send_campaign(["123"])
        send.assert_not_called()
