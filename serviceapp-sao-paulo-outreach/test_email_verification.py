import os
import unittest
from unittest.mock import Mock, patch

import email_verification as ev


def ok_probe(verdict="accepted", catch_all=False):
    return {"verdict": verdict, "catch_all": catch_all, "smtp_code": 250, "detail": ""}


class FakeSMTP:
    """Scripted SMTP server: rcpt_replies maps address -> (code, message);
    default_reply applies to everything else (e.g. catch-all probe)."""

    def __init__(self, rcpt_replies=None, default_reply=(550, b"5.1.1 User unknown"),
                 mail_reply=(250, b"OK"), fail_connect=False):
        self.rcpt_replies = rcpt_replies or {}
        self.default_reply = default_reply
        self.mail_reply = mail_reply
        self.fail_connect = fail_connect
        self.rcpt_calls = []
        self.quit_called = False

    def factory(self, host, port, timeout=None):
        if self.fail_connect:
            raise OSError("Network is unreachable")  # e.g. port 25 blocked
        self.host, self.port = host, port
        return self

    def ehlo(self, name):
        return 250, b"Hello"

    def mail(self, sender):
        return self.mail_reply

    def rcpt(self, address):
        self.rcpt_calls.append(address)
        return self.rcpt_replies.get(address, self.default_reply)

    def rset(self):
        return 250, b"OK"

    def quit(self):
        self.quit_called = True
        return 221, b"Bye"

    def close(self):
        pass


class SyntaxTests(unittest.TestCase):
    def test_valid_addresses(self):
        for email in ("contato@empresa.com.br", "dono@gmail.com",
                      "maria.silva+tag@bol.com.br", "a@b.co"):
            self.assertTrue(ev.syntax_ok(email), email)

    def test_invalid_addresses(self):
        for email in ("", "sem-arroba.com", "a@@empresa.com", "a..b@empresa.com",
                      ".a@empresa.com", "a.@empresa.com", "a@empresa",
                      "a@-empresa.com", "a@empresa-.com", "a@empresa.c",
                      "a b@empresa.com", "a@empresa..com",
                      "x" * 65 + "@empresa.com"):
            self.assertFalse(ev.syntax_ok(email), email)


class MxTests(unittest.TestCase):
    def setUp(self):
        ev._MX_CACHE.clear()

    def _doh(self, answers, status=200):
        response = Mock(status_code=status)
        response.json.return_value = {"Answer": answers}
        return patch.object(ev.requests, "get", return_value=response)

    def test_mx_hosts_sorted_by_preference_and_cached(self):
        answers = [
            {"type": 15, "data": "20 mx2.empresa.com.br."},
            {"type": 15, "data": "10 mx1.empresa.com.br."},
            {"type": 1, "data": "192.0.2.1"},
        ]
        with self._doh(answers) as get:
            self.assertEqual(ev.mx_hosts("empresa.com.br"),
                             ["mx1.empresa.com.br", "mx2.empresa.com.br"])
            self.assertEqual(ev.mx_hosts("empresa.com.br"),
                             ["mx1.empresa.com.br", "mx2.empresa.com.br"])
            self.assertEqual(get.call_count, 1)  # cached
            self.assertTrue(ev.has_mx("empresa.com.br"))

    def test_no_mx_and_null_mx(self):
        with self._doh([]):
            self.assertEqual(ev.mx_hosts("sem-mx.example"), [])
            self.assertFalse(ev.has_mx("sem-mx.example"))
        ev._MX_CACHE.clear()
        with self._doh([{"type": 15, "data": "0 ."}]):
            self.assertEqual(ev.mx_hosts("null-mx.example"), [])

    def test_implicit_mx_fallback_uses_domain_a_record(self):
        mx = Mock(status_code=200)
        mx.json.return_value = {"Status": 0}
        a = Mock(status_code=200)
        a.json.return_value = {"Status": 0, "Answer": [
            {"type": 1, "data": "192.0.2.10"}
        ]}
        with patch.object(ev.requests, "get", side_effect=[mx, a]) as get:
            self.assertEqual(ev.mx_hosts("implicit-mx.example"), ["implicit-mx.example"])
            self.assertEqual(get.call_count, 2)
            self.assertEqual(get.call_args_list[0].kwargs["params"]["type"], "MX")
            self.assertEqual(get.call_args_list[1].kwargs["params"]["type"], "A")

    def test_implicit_mx_fallback_uses_domain_aaaa_record(self):
        mx = Mock(status_code=200)
        mx.json.return_value = {"Status": 0}
        a = Mock(status_code=200)
        a.json.return_value = {"Status": 0, "Answer": []}
        aaaa = Mock(status_code=200)
        aaaa.json.return_value = {"Status": 0, "Answer": [
            {"type": 28, "data": "2001:db8::10"}
        ]}
        with patch.object(ev.requests, "get", side_effect=[mx, a, aaaa]) as get:
            self.assertEqual(ev.mx_hosts("implicit-v6.example"), ["implicit-v6.example"])
            self.assertEqual(get.call_count, 3)

    def test_lookup_failure_is_unknown_not_no_mx(self):
        with patch.object(ev.requests, "get", side_effect=Exception("down")):
            self.assertIsNone(ev.mx_hosts("empresa.com.br"))
            self.assertIsNone(ev.has_mx("empresa.com.br"))


class SmtpProbeTests(unittest.TestCase):
    def setUp(self):
        ev._PROBE_CACHE.clear()
        ev._CATCH_ALL_CACHE.clear()
        ev._MX_CACHE.clear()

    def test_accepted_and_not_catch_all(self):
        fake = FakeSMTP({"contato@empresa.com.br": (250, b"OK")})
        result = ev.smtp_probe("contato@empresa.com.br", ["mx.empresa.com.br"],
                               smtp_factory=fake.factory)
        self.assertEqual(result["verdict"], "accepted")
        self.assertFalse(result["catch_all"])
        self.assertTrue(fake.quit_called)
        # Target + one random catch-all probe, and no DATA ever sent.
        self.assertEqual(len(fake.rcpt_calls), 2)
        self.assertIn("serviceapp-verify-", fake.rcpt_calls[1])

    def test_catch_all_detected_and_cached_per_domain(self):
        fake = FakeSMTP(default_reply=(250, b"OK"))
        result = ev.smtp_probe("qualquer@empresa.com.br", ["mx.empresa.com.br"],
                               smtp_factory=fake.factory)
        self.assertEqual(result["verdict"], "accepted")
        self.assertTrue(result["catch_all"])

    def test_user_unknown_and_mailbox_full_are_definitive(self):
        fake = FakeSMTP({"sumiu@empresa.com.br": (550, b"5.1.1 User unknown")})
        self.assertEqual(
            ev.smtp_probe("sumiu@empresa.com.br", ["mx"], smtp_factory=fake.factory)["verdict"],
            "user_unknown")
        ev._PROBE_CACHE.clear()
        fake = FakeSMTP({"cheia@empresa.com.br": (552, b"Mailbox full")})
        self.assertEqual(
            ev.smtp_probe("cheia@empresa.com.br", ["mx"], smtp_factory=fake.factory)["verdict"],
            "mailbox_full")
        ev._PROBE_CACHE.clear()
        fake = FakeSMTP({"cheia@empresa.com.br": (450, b"Mailbox full, quota exceeded")})
        self.assertEqual(
            ev.smtp_probe("cheia@empresa.com.br", ["mx"], smtp_factory=fake.factory)["verdict"],
            "mailbox_full")

    def test_temporary_and_policy_replies_are_unverified(self):
        for reply in ((450, b"Greylisted, try again"), (554, b"Policy rejection"),
                      (550, b"5.7.1 Sender IP blocked by policy"),
                      (421, b"Service unavailable")):
            ev._PROBE_CACHE.clear()
            fake = FakeSMTP({"contato@empresa.com.br": reply})
            result = ev.smtp_probe("contato@empresa.com.br", ["mx"],
                                   smtp_factory=fake.factory)
            self.assertEqual(result["verdict"], "unverified", reply)

    def test_blocked_port_25_is_unverified_never_rejected(self):
        fake = FakeSMTP(fail_connect=True)
        result = ev.smtp_probe("contato@empresa.com.br", ["mx1", "mx2"],
                               smtp_factory=fake.factory)
        self.assertEqual(result["verdict"], "unverified")
        self.assertIn("smtp_unreachable", result["detail"])

    def test_probe_can_be_disabled(self):
        with patch.dict(os.environ, {"EMAIL_SMTP_PROBE": "0"}):
            result = ev.smtp_probe("contato@empresa.com.br", ["mx"])
        self.assertEqual(result["verdict"], "unverified")
        self.assertEqual(result["detail"], "probe_disabled")


class VerifyEmailTests(unittest.TestCase):
    def setUp(self):
        ev._PROBE_CACHE.clear()
        ev._CATCH_ALL_CACHE.clear()
        ev._MX_CACHE.clear()

    def _verify(self, email, hosts=("mx.empresa.com.br",), probe=None):
        with patch.object(ev, "mx_hosts", return_value=list(hosts) if hosts is not None else None), \
                patch.object(ev, "smtp_probe", return_value=probe or ok_probe()):
            return ev.verify_email(email)

    def test_valid_business_address(self):
        result = self._verify("dono@empresa.com.br")
        self.assertTrue(result["sendable"])
        self.assertEqual(result["status"], "valid")
        self.assertEqual(result["confidence"], 0.95)

    def test_role_remains_eligible_but_catch_all_is_held(self):
        result = self._verify("contato@empresa.com.br")
        self.assertTrue(result["sendable"])
        self.assertTrue(result["role"])
        self.assertEqual(result["status"], "role")
        self.assertLessEqual(result["confidence"], 0.65)
        result = self._verify("info@empresa.com.br", probe=ok_probe(catch_all=True))
        self.assertFalse(result["sendable"])
        self.assertEqual(result["reason"], "catch_all")
        self.assertEqual(result["status"], "catch_all")
        self.assertEqual(result["confidence"], 0.25)

    def test_personal_address_never_rejected_for_being_personal(self):
        result = self._verify("joao.silva@gmail.com", hosts=("gmail-smtp-in.l.google.com",))
        self.assertTrue(result["sendable"])
        self.assertTrue(result["personal"])
        self.assertLessEqual(result["confidence"], 0.75)
        # Even when the probe cannot verify it (common for Gmail).
        result = self._verify("joao.silva@gmail.com",
                              probe={"verdict": "unverified", "catch_all": None,
                                     "smtp_code": None, "detail": "smtp_unreachable:OSError"})
        self.assertTrue(result["sendable"])
        self.assertEqual(result["status"], "unverified")

    def test_definitive_failures_reject(self):
        self.assertEqual(self._verify("nao-e-email")["reason"], "invalid_syntax")
        self.assertFalse(self._verify("nao-e-email")["sendable"])
        result = self._verify("contato@sem-mx.example", hosts=())
        self.assertEqual((result["sendable"], result["reason"]), (False, "no_mx"))
        for verdict in ("user_unknown", "mailbox_full"):
            result = self._verify("x@empresa.com.br",
                                  probe={"verdict": verdict, "catch_all": None,
                                         "smtp_code": 550, "detail": verdict})
            self.assertEqual((result["sendable"], result["reason"]), (False, verdict))

    def test_mx_lookup_failure_skips_without_suppressing(self):
        result = self._verify("contato@empresa.com.br", hosts=None)
        self.assertFalse(result["sendable"])
        self.assertEqual(result["reason"], "mx_unverified")
        self.assertEqual(result["status"], "unverified")


class BounceClassificationTests(unittest.TestCase):
    def test_permanent_events(self):
        self.assertEqual(ev.classify_bounce("complained", ""), "permanent")
        self.assertEqual(ev.classify_bounce("suppressed", ""), "permanent")
        self.assertEqual(ev.classify_bounce(
            "bounced", {"type": "Permanent", "subType": "NoEmail"}), "permanent")
        self.assertEqual(ev.classify_bounce(
            "bounced", {"type": "Transient", "subType": "MailboxFull"}), "permanent")
        self.assertEqual(ev.classify_bounce(
            "bounced", {"message": "550 5.1.1 User unknown"}), "permanent")
        self.assertEqual(ev.classify_bounce(
            "bounced", {"message": "Mailbox full"}), "permanent")
        # No evidence at all: conservative, do not resend.
        self.assertEqual(ev.classify_bounce("bounced", ""), "permanent")

    def test_soft_bounces(self):
        self.assertEqual(ev.classify_bounce(
            "bounced", {"type": "Transient", "subType": "General",
                        "message": "421 temporary failure, try again"}), "soft")
        self.assertEqual(ev.classify_bounce(
            "bounced", {"message": "Greylisted, please try again later"}), "soft")

    def test_non_bounce_events(self):
        for event in ("delivered", "opened", "clicked", "sent", "delivery_delayed"):
            self.assertIsNone(ev.classify_bounce(event, ""), event)


if __name__ == "__main__":
    unittest.main()
