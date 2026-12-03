import hashlib
import hmac
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("GITHUB_DISPATCH_TOKEN", "test")
os.environ.setdefault("APPROVAL_SIGNING_SECRET", "test")
os.environ["UNSUBSCRIBE_SIGNING_SECRET"] = "unsubscribe-test"
import app


class UnsubscribeTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        self.lead_id = "12345678-1234-1234-1234-123456789abc"
        signature = hmac.new(
            b"unsubscribe-test", self.lead_id.encode(), hashlib.sha256
        ).hexdigest()
        self.token = self.lead_id + "." + signature

    @patch.object(app, "suppress_lead")
    def test_scanner_get_does_not_change_crm(self, suppress):
        self.assertEqual(self.client.get("/unsubscribe", query_string={"token": self.token}).status_code, 200)
        suppress.assert_not_called()
        self.assertEqual(self.client.post("/unsubscribe", data={"token": self.token}).status_code, 200)
        suppress.assert_called_once_with(self.lead_id)

    @patch.object(app, "suppress_lead")
    def test_invalid_token_is_rejected(self, suppress):
        self.assertEqual(self.client.post("/unsubscribe", data={"token": self.token + "x"}).status_code, 400)
        suppress.assert_not_called()

    @patch.object(app, "suppress_lead", side_effect=RuntimeError("CRM unavailable"))
    def test_crm_failure_is_not_reported_as_success(self, suppress):
        self.assertEqual(self.client.post("/unsubscribe", data={"token": self.token}).status_code, 503)


if __name__ == "__main__":
    unittest.main()
