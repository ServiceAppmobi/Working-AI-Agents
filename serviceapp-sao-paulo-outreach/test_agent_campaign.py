import unittest
from unittest.mock import patch

import agent_crm


class CampaignGuardTests(unittest.TestCase):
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
