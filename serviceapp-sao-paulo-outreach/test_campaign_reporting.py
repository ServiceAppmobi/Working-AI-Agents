import base64
import unittest
from unittest.mock import Mock, patch

import agent_crm
from campaign_reporting import campaign_contacts, campaign_stats, render_campaign_report


FIELD = lambda name: "test_" + name
CONTACT_ID = "12345678-1234-1234-1234-123456789abc"
MESSAGE_ID = "12345678-1234-1234-1234-123456789def"


def contact(**values):
    row = {
        "leadid": CONTACT_ID, "companyname": "Example Cleaning", "emailaddress1": "contact@example.com",
        "telephone1": "+55 11 0000-0000", FIELD("city"): "Guarulhos",
        FIELD("category"): "limpeza", FIELD("discoveredat"): "2026-12-03",
        FIELD("status"): "new",
    }
    row.update(values)
    return row


class ReportTests(unittest.TestCase):
    def test_reads_all_pages_and_filters_only_this_campaign(self):
        api = Mock(side_effect=[
            {"value": [contact(leadid=str(i)) for i in range(100)],
             "@odata.nextLink": "https://crm.example/api/data/v9.2/leads?$skiptoken=next"},
            {"value": [contact(leadid=str(i)) for i in range(100, 137)]},
        ])
        rows = campaign_contacts(api, FIELD, "https://crm.example/api/data/v9.2")
        self.assertEqual(len(rows), 137)
        self.assertEqual(campaign_stats(rows, FIELD, "2026-12-03")["total"], 137)
        first = api.call_args_list[0].kwargs["params"]
        self.assertEqual(first["$filter"], "subject eq 'ServiceApp São Paulo prospect'")
        self.assertIn(FIELD("discoveredat"), first["$select"])
        self.assertEqual(api.call_args_list[1].args, ("GET", "/leads?$skiptoken=next"))
        self.assertIsNone(api.call_args_list[1].kwargs["params"])

    def test_rejects_external_and_repeated_pagination_instead_of_partial_total(self):
        api = Mock(return_value={
            "value": [], "@odata.nextLink": "https://attacker.example/api/data/v9.2/leads",
        })
        with self.assertRaises(RuntimeError):
            campaign_contacts(api, FIELD, "https://crm.example/api/data/v9.2")
        self.assertEqual(api.call_count, 1)

        link = "https://crm.example/api/data/v9.2/leads?$skiptoken=next"
        api = Mock(return_value={"value": [], "@odata.nextLink": link})
        with self.assertRaises(RuntimeError):
            campaign_contacts(api, FIELD, "https://crm.example/api/data/v9.2")
        self.assertEqual(api.call_count, 2)

    def test_counts_new_and_total_with_local_send_date_without_assuming_delivery(self):
        rows = [
            contact(**{FIELD("resendid"): "message", FIELD("lastsentat"): "2026-12-04T01:00:00Z"}),
            contact(**{FIELD("discoveredat"): "2026-12-02", FIELD("status"): "sent"}),
            contact(**{FIELD("status"): "sending", FIELD("lastsentat"): "2026-12-03T14:00:00Z"}),
        ]
        self.assertEqual(campaign_stats(rows, FIELD, "2026-12-03"), {
            "total": 3, "new_today": 2, "sent_total": 2, "sent_today": 1, "with_email": 3,
        })

    def test_full_report_contains_contacts_history_and_safe_email_links(self):
        rows = [
            contact(companyname="<script>alert(1)</script>", **{
                FIELD("resendid"): MESSAGE_ID, FIELD("sourceurl"): "javascript:alert(1)",
                FIELD("lastsentat"): "2026-12-03T15:00:00Z",
            }),
            contact(companyname="Earlier Provider", **{FIELD("discoveredat"): "2026-12-02"}),
        ]
        body = render_campaign_report(rows, FIELD, "2026-12-03")
        self.assertIn("New contacts today: 1", body)
        self.assertIn("Total campaign contacts: 2", body)
        self.assertIn("Earlier Provider", body)
        self.assertIn("contact@example.com", body)
        self.assertIn("+55 11 0000-0000", body)
        self.assertIn("https://resend.com/emails/" + MESSAGE_ID, body)
        self.assertIn("Message ID: " + MESSAGE_ID, body)
        self.assertIn("Unavailable (no message ID)", body)
        self.assertIn("&lt;script&gt;", body)
        self.assertNotIn("<script>", body)
        self.assertNotIn('href="javascript:', body)

    def test_invalid_message_id_is_not_used_as_a_link(self):
        body = render_campaign_report(
            [contact(**{FIELD("resendid"): '"><script>alert(1)</script>'})],
            FIELD, "2026-12-03",
        )
        self.assertIn("Unavailable (invalid message ID)", body)
        self.assertNotIn("https://resend.com/emails/", body)
        self.assertNotIn("<script>", body)

    @patch.object(agent_crm, "resend")
    @patch.object(agent_crm, "base", return_value="https://crm.example/api/data/v9.2")
    @patch.object(agent_crm, "api")
    def test_owner_report_uses_campaign_total_not_only_today(self, api, base, send):
        api.return_value = {"value": [
            {"leadid": CONTACT_ID, "companyname": "Today", agent_crm.fld("discoveredat"): agent_crm.TODAY},
            {"leadid": CONTACT_ID, "companyname": "Old", agent_crm.fld("discoveredat"): "2020-01-01"},
        ]}
        with patch.dict("os.environ", {"ADMIN_EMAIL": "owner@example.com"}):
            agent_crm.propose()
        self.assertEqual(send.call_args.args[0], "owner@example.com")
        self.assertIn("1 new / 2 total", send.call_args.args[1])
        self.assertIn("Old", send.call_args.args[2])
        self.assertIn("This report needs no hosting", send.call_args.args[2])
        self.assertIn("Current daily limits: 20 sends / 22 complete contacts", send.call_args.args[2])
        attachment = send.call_args.kwargs["attachments"][0]
        self.assertEqual(attachment["filename"], f"serviceapp-campaign-{agent_crm.TODAY}.html")
        self.assertEqual(base64.b64decode(attachment["content"]).decode(), send.call_args.args[2])


if __name__ == "__main__":
    unittest.main()
