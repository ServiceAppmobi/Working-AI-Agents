"""Pre-send e-mail verification for the ServiceApp outreach agent.

Goal: never spend a send (and domain reputation) on an address that is
syntactically invalid, has no MX, is known not to exist, or whose mailbox
is full / not accepting mail -- while never rejecting a good address just
because verification could not be completed.

Layers, cheapest first:
1. Syntax validation (strict, RFC-flavoured).
2. MX lookup over DNS-over-HTTPS (dns.google), cached in-process.
3. SMTP probe: EHLO + MAIL FROM + RCPT TO against the best MX host,
   then RSET/QUIT -- no message is ever sent. A second RCPT with a
   random local part detects catch-all domains.

Important limitation: GitHub-hosted Actions runners frequently cannot
open outbound TCP port 25 (blocked/throttled by the platform and by many
receiving servers), and large providers (Gmail, Outlook, Yahoo...) often
refuse, greylist or answer RCPT probes unreliably. Every such case is
reported as ``unverified`` and the address stays sendable with lower
confidence -- it is never rejected on probe failure alone. Catch-all
domains are held because RCPT acceptance cannot validate a specific mailbox.
Only definitive SMTP evidence (user unknown / mailbox full) is permanently rejected.

Personal addresses (Gmail etc.) are welcome by design: ServiceApp targets
small entrepreneurs and private individuals. Role addresses (info@, contato@, ...) remain eligible with lower confidence.
Catch-all domains are held from sending because mailbox existence is unprovable.

Configuration (environment):
- EMAIL_SMTP_PROBE=0        disable the SMTP probe (syntax + MX only)
- EMAIL_SMTP_TIMEOUT=5      per-connection SMTP timeout, seconds
- EMAIL_PROBE_FROM=...      MAIL FROM used by the probe
                            (default: EMAIL_FROM address, else
                            postmaster@serviceapp.mobi)
- EMAIL_PROBE_HELO=...      EHLO hostname (default serviceapp.mobi)
"""
import os
import re
import secrets
import smtplib
import time
from email.utils import parseaddr

import requests

ROLE_LOCALS = {
    "contato", "contact", "comercial", "atendimento", "vendas", "info",
    "orcamento", "orçamento", "servicos", "service", "administrativo",
    "office", "hello", "suporte", "support", "sales", "admin",
}
PERSONAL_DOMAINS = {
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.com.br",
    "outlook.com", "outlook.com.br", "yahoo.com", "yahoo.com.br",
    "icloud.com", "me.com", "live.com", "live.com.br", "msn.com",
    "aol.com", "proton.me", "protonmail.com", "bol.com.br", "uol.com.br",
    "terra.com.br", "ig.com.br", "globo.com", "r7.com", "zipmail.com.br",
}

_LOCAL_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")
_LABEL_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")

# In-process caches: one daily run verifies each address/domain once.
_MX_CACHE = {}        # domain -> (expires_at, [mx hosts] | [] | None)
_PROBE_CACHE = {}     # email -> result dict
_CATCH_ALL_CACHE = {}  # domain -> True/False/None
_MX_TTL_SECONDS = 3600


def normalize(email):
    return (email or "").strip().lower()


def syntax_ok(email):
    """Strict syntax check; returns True/False."""
    email = (email or "").strip()
    if not email or len(email) > 254 or email.count("@") != 1:
        return False
    local, domain = email.rsplit("@", 1)
    if not local or len(local) > 64 or not _LOCAL_RE.match(local):
        return False
    domain = domain.lower()
    if len(domain) > 253 or "." not in domain:
        return False
    labels = domain.split(".")
    if any(not _LABEL_RE.match(label) for label in labels):
        return False
    tld = labels[-1]
    return len(tld) >= 2 and tld.isalpha()


def email_domain(email):
    email = normalize(email)
    return email.rsplit("@", 1)[1] if "@" in email else ""


def is_personal(email):
    return email_domain(email) in PERSONAL_DOMAINS


def is_role(email):
    email = normalize(email)
    if "@" not in email or is_personal(email):
        return False
    local = email.split("@", 1)[0]
    squashed = re.sub(r"[^a-zà-ÿ]", "", local)
    return local in ROLE_LOCALS or squashed in ROLE_LOCALS


def mx_hosts(domain):
    """MX hostnames sorted by preference.

    Returns a list (possibly empty = definitively no MX), or None when
    the DNS-over-HTTPS lookup itself failed (unknown, not "no MX").
    """
    domain = (domain or "").strip().lower()
    if not domain:
        return []
    cached = _MX_CACHE.get(domain)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    try:
        response = requests.get(
            "https://dns.google/resolve",
            params={"name": domain, "type": "MX"},
            timeout=8,
        )
        if response.status_code != 200:
            return None
        payload = response.json()
        answers = payload.get("Answer") or []
        dns_status = payload.get("Status")
    except Exception:
        return None
    hosts = []
    null_mx = False
    for answer in answers:
        if answer.get("type") != 15:
            continue
        data = str(answer.get("data", "")).strip()
        parts = data.split()
        if len(parts) != 2:
            continue
        preference, host = parts
        host = host.rstrip(".").lower()
        # "0 ." is an explicit null MX (RFC 7505): no mail accepted.
        if host in ("", "."):
            null_mx = True
            break
        try:
            hosts.append((int(preference), host))
        except ValueError:
            continue
    if null_mx or dns_status == 3:  # explicit no-mail / NXDOMAIN
        result = []
    elif hosts:
        result = [host for _, host in sorted(hosts)]
    else:
        # RFC 5321 implicit MX: if no MX exists, an address record for
        # the domain itself may still identify its SMTP host.
        result = []
        for record_type in ("A", "AAAA"):
            try:
                fallback = requests.get(
                    "https://dns.google/resolve",
                    params={"name": domain, "type": record_type},
                    timeout=8,
                )
                if fallback.status_code != 200:
                    return None
                data = fallback.json()
                if data.get("Status") == 3:
                    continue
                if data.get("Answer"):
                    result = [domain]
                    break
            except Exception:
                return None
    _MX_CACHE[domain] = (time.monotonic() + _MX_TTL_SECONDS, result)
    return result


def has_mx(domain):
    """True/False when DNS answers, None when the lookup itself fails."""
    hosts = mx_hosts(domain)
    return None if hosts is None else bool(hosts)


_MAILBOX_FULL_HINTS = (
    "mailbox full", "mailbox is full", "quota exceeded", "over quota",
    "insufficient storage", "storage full", "mailbox unavailable",
    "caixa de entrada cheia", "caixa postal cheia", "quota excedida",
)
_USER_UNKNOWN_HINTS = (
    "user unknown", "no such user", "no such mailbox", "mailbox not found",
    "recipient not found", "address not found", "does not exist",
    "unknown recipient", "invalid recipient", "no mailbox",
    "usuário desconhecido", "usuario desconhecido", "caixa postal inexistente",
    "destinatário não encontrado", "destinatario nao encontrado",
)


def classify_smtp_reply(code, message):
    """Map an RCPT TO reply to a verdict.

    Returns one of: accepted, user_unknown, mailbox_full, temporary,
    rejected (definitive 5xx that is neither unknown-user nor full --
    treated as unverified by callers, because policy rejections of the
    probe itself say nothing reliable about the mailbox).
    """
    text = (message or b"").decode("utf-8", "replace").lower() \
        if isinstance(message, (bytes, bytearray)) else str(message or "").lower()
    if code in (250, 251):
        return "accepted"
    if any(hint in text for hint in _MAILBOX_FULL_HINTS) or code == 552:
        return "mailbox_full"
    if any(hint in text for hint in _USER_UNKNOWN_HINTS):
        return "user_unknown"
    if 400 <= code < 500:
        # Greylisting, rate limits, temporary local problems.
        return "temporary"
    # A bare 550/551/553 is not proof that the mailbox is absent:
    # providers also use these codes for sender/IP/reputation policy.
    # Reject only when the reply explicitly identifies a missing recipient
    # (enhanced status 5.1.1 or a known unknown-user phrase).
    if code in (550, 551, 553) and re.search(r"\b5\.1\.1\b", text):
        return "user_unknown"
    return "rejected"


def _probe_sender():
    configured = os.getenv("EMAIL_PROBE_FROM", "").strip()
    if configured:
        return parseaddr(configured)[1] or configured
    sender = parseaddr(os.getenv("EMAIL_FROM", ""))[1]
    return sender or "postmaster@serviceapp.mobi"


def smtp_probe(email, hosts, smtp_factory=None):
    """RCPT TO probe against the best MX host; never sends a message.

    Returns a dict: verdict in {accepted, user_unknown, mailbox_full,
    unverified}, plus catch_all (True/False/None), smtp_code and detail.
    Any connection/protocol failure (including blocked port 25 in
    GitHub Actions) yields ``unverified``.
    """
    email = normalize(email)
    domain = email_domain(email)
    if domain in _CATCH_ALL_CACHE and email in _PROBE_CACHE:
        return dict(_PROBE_CACHE[email])
    result = {"verdict": "unverified", "catch_all": _CATCH_ALL_CACHE.get(domain),
              "smtp_code": None, "detail": ""}
    if os.getenv("EMAIL_SMTP_PROBE", "1").strip() == "0":
        result["detail"] = "probe_disabled"
        return result
    if not hosts:
        result["detail"] = "no_mx_host"
        return result
    try:
        timeout = float(os.getenv("EMAIL_SMTP_TIMEOUT", "5"))
    except ValueError:
        timeout = 5.0
    timeout = min(max(timeout, 1.0), 15.0)
    factory = smtp_factory or smtplib.SMTP
    helo = os.getenv("EMAIL_PROBE_HELO", "").strip() or "serviceapp.mobi"
    # Try at most two MX hosts so a dead primary cannot stall the run.
    for host in hosts[:2]:
        smtp = None
        try:
            smtp = factory(host, 25, timeout=timeout)
            smtp.ehlo(helo)
            code, message = smtp.mail(_probe_sender())
            if code >= 400:
                result["detail"] = f"mail_from_rejected_{code}"
                continue
            code, message = smtp.rcpt(email)
            result["smtp_code"] = code
            verdict = classify_smtp_reply(code, message)
            if verdict == "accepted":
                result["verdict"] = "accepted"
                if result["catch_all"] is None:
                    random_local = "serviceapp-verify-" + secrets.token_hex(8)
                    try:
                        probe_code, _ = smtp.rcpt(f"{random_local}@{domain}")
                        result["catch_all"] = probe_code in (250, 251)
                    except Exception:
                        result["catch_all"] = None
                    _CATCH_ALL_CACHE[domain] = result["catch_all"]
            elif verdict in ("user_unknown", "mailbox_full"):
                result["verdict"] = verdict
                result["detail"] = verdict
            else:
                # temporary / policy rejection of the probe: not evidence
                # against the mailbox.
                result["detail"] = f"smtp_{verdict}_{code}"
            break
        except Exception as exc:
            # Blocked port 25, timeout, TLS-only, banner refusal, ...
            result["detail"] = f"smtp_unreachable:{type(exc).__name__}"
            continue
        finally:
            if smtp is not None:
                try:
                    smtp.rset()
                except Exception:
                    pass
                try:
                    smtp.quit()
                except Exception:
                    try:
                        smtp.close()
                    except Exception:
                        pass
    _PROBE_CACHE[email] = dict(result)
    return result


def verify_email(email, smtp_factory=None):
    """Full pre-send verification.

    Returns a dict:
      sendable   bool -- False for definitive failures and catch-all domains
      reason     ok | invalid_syntax | no_mx | mx_unverified | catch_all |
                 user_unknown | mailbox_full
      status     valid | catch_all | role | unverified | invalid
      confidence 0..1 (role/catch-all/personal/unverified score lower)
      role, personal, catch_all flags; smtp_code/detail for logging
    """
    email = normalize(email)
    base = {"sendable": False, "reason": "invalid_syntax", "status": "invalid",
            "confidence": 0.0, "role": is_role(email),
            "personal": is_personal(email), "catch_all": None,
            "smtp_code": None, "detail": ""}
    if not syntax_ok(email):
        return base
    hosts = mx_hosts(email_domain(email))
    if hosts is None:
        # DNS lookup failed: skip this run, retry later; do not suppress.
        return {**base, "reason": "mx_unverified", "status": "unverified",
                "confidence": 0.3}
    if not hosts:
        return {**base, "reason": "no_mx"}
    probe = smtp_probe(email, hosts, smtp_factory=smtp_factory)
    base.update({"catch_all": probe.get("catch_all"),
                 "smtp_code": probe.get("smtp_code"),
                 "detail": probe.get("detail", "")})
    if probe["verdict"] in ("user_unknown", "mailbox_full"):
        return {**base, "reason": probe["verdict"]}
    if probe["verdict"] == "accepted" and probe.get("catch_all"):
        # Catch-all accepts arbitrary random recipients, so RCPT success
        # cannot validate this particular mailbox. Hold it rather than
        # spending a send on an unverified recipient.
        return {**base, "sendable": False, "reason": "catch_all",
                "status": "catch_all", "confidence": 0.25}
    elif probe["verdict"] == "accepted":
        status, confidence = "valid", 0.95
    else:
        status, confidence = "unverified", 0.65
    if base["role"]:
        confidence = min(confidence, 0.65)
        if status == "valid":
            status = "role"
    if base["personal"]:
        # Welcome, never rejected for being personal; slightly lower
        # confidence because the mailbox owner is an individual.
        confidence = min(confidence, 0.75)
    return {**base, "sendable": True, "reason": "ok", "status": status,
            "confidence": round(confidence, 2)}


# --- Bounce classification (Resend events) --------------------------------
# Permanent: the address must never receive mail again (suppression list).
# Soft: pause a few days, retry at most SOFT_BOUNCE_MAX_ATTEMPTS times in
# total, then suppress.
SOFT_BOUNCE_MAX_ATTEMPTS = 3
SOFT_BOUNCE_PAUSE_DAYS = (3, 7)  # after 1st, 2nd soft bounce

_PERMANENT_SUBTYPES = {
    "noemail", "suppressed", "onaccountsuppressionlist", "mailboxfull",
    "messagetoolarge", "contentrejected", "attachmentrejected",
}
_SOFT_HINTS = (
    "temporary", "temporarily", "greylist", "graylist", "try again",
    "rate limit", "throttl", "connection", "timed out", "timeout",
    "service unavailable", "server busy", "deferred", "421", "450",
    "451", "452", "temporário", "temporario", "tente novamente",
)


def classify_bounce(event, bounce):
    """Classify a Resend delivery event.

    ``event`` is Resend's last_event (bounced/complained/suppressed/...),
    ``bounce`` the optional bounce object/dict or message string.
    Returns "permanent", "soft" or None (not a bounce-like event).
    Unknown bounces with no type/message evidence are permanent: resending
    to a possibly-dead address is exactly what damages domain quality.
    """
    event = (event or "").lower()
    if event in ("complained", "suppressed"):
        return "permanent"
    if event != "bounced":
        return None
    bounce_type = subtype = message = ""
    if isinstance(bounce, dict):
        bounce_type = str(bounce.get("type") or "").lower()
        subtype = re.sub(r"[^a-z]", "", str(bounce.get("subType") or bounce.get("subtype") or "").lower())
        message = str(bounce.get("message") or "")
    elif bounce:
        message = str(bounce)
    text = message.lower()
    if subtype in _PERMANENT_SUBTYPES:
        return "permanent"
    if any(hint in text for hint in _MAILBOX_FULL_HINTS + _USER_UNKNOWN_HINTS):
        return "permanent"
    if bounce_type == "permanent":
        return "permanent"
    if bounce_type in ("transient", "undetermined") and subtype not in _PERMANENT_SUBTYPES:
        # Undetermined with a soft-looking message is soft; without any
        # evidence stay conservative only for plain "bounced" (below).
        if bounce_type == "transient" or any(hint in text for hint in _SOFT_HINTS):
            return "soft"
    if any(hint in text for hint in _SOFT_HINTS):
        return "soft"
    return "permanent"
