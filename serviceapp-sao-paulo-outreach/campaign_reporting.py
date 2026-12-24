import datetime
import html
from urllib.parse import urlsplit
from uuid import UUID


CAMPAIGN_SUBJECT = "ServiceApp São Paulo prospect"
SAO_PAULO_TZ = datetime.timezone(datetime.timedelta(hours=-3))


def campaign_contacts(api, field, crm_base):
    select = [
        "leadid", "companyname", "emailaddress1", "telephone1", "websiteurl", "description",
        *[field(name) for name in (
            "city", "category", "discoveredat", "status", "lastsentat", "resendid",
            "deliverystatus", "sourceurl", "suppressed", "suppressionreason",
        )],
    ]
    params = {
        "$filter": f"subject eq '{CAMPAIGN_SUBJECT}'",
        "$select": ",".join(select),
        "$orderby": field("discoveredat") + " desc,leadid asc",
    }
    path = "/leads"
    seen = set()
    contacts = []
    while True:
        page = api("GET", path, params=params)
        if not isinstance(page, dict) or not isinstance(page.get("value"), list):
            raise RuntimeError("Unexpected Dynamics contact response")
        contacts.extend(page["value"])
        next_link = page.get("@odata.nextLink")
        if not next_link:
            break
        if not isinstance(next_link, str) or next_link in seen:
            raise RuntimeError("Invalid or repeated Dynamics pagination link")
        seen.add(next_link)
        expected = urlsplit(crm_base)
        target = urlsplit(next_link)
        if (
            target.scheme != expected.scheme or target.netloc != expected.netloc
            or target.path != expected.path.rstrip("/") + "/leads" or target.fragment
        ):
            raise RuntimeError("Dynamics pagination link points outside the campaign API")
        path = "/leads" + ("?" + target.query if target.query else "")
        params = None
    return contacts


def _text(value):
    return html.escape(str(value or ""), quote=True)


def _source_url(value):
    try:
        parsed = urlsplit(str(value or ""))
        if parsed.scheme in ("https", "http") and parsed.hostname and not parsed.username and not parsed.password:
            return str(value)
    except ValueError:
        pass
    return ""


def _sent(row, field):
    return bool(row.get(field("resendid"))) or row.get(field("status")) == "sent"


def _found_day(row, field):
    return str(row.get(field("discoveredat")) or "")[:10]


def _sent_day(row, field):
    value = row.get(field("lastsentat"))
    if not value:
        return ""
    try:
        timestamp = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            return ""
        return timestamp.astimezone(SAO_PAULO_TZ).date().isoformat()
    except ValueError:
        return ""


def _reason(row, field):
    return str(row.get(field("suppressionreason")) or "")


def campaign_stats(contacts, field, day):
    sent_total = sum(_sent(row, field) for row in contacts)
    bounced = sum(
        row.get(field("deliverystatus")) in ("bounced", "soft_bounced")
        or _reason(row, field).startswith("email.bounced")
        for row in contacts
    )
    try:
        end_day = datetime.date.fromisoformat(day)
    except ValueError:
        end_day = None
    def _in_last_7_days(row):
        if end_day is None:
            return False
        sent_day = _sent_day(row, field)
        if not sent_day:
            return False
        try:
            sent_date = datetime.date.fromisoformat(sent_day)
        except ValueError:
            return False
        return end_day - datetime.timedelta(days=6) <= sent_date <= end_day
    recent = [row for row in contacts if _sent(row, field) and _in_last_7_days(row)]
    rejected_by_reason = {}
    for row in contacts:
        reason = _reason(row, field)
        if reason.startswith("email.verification:"):
            key = reason.split(":", 1)[1].split(" ")[0].split(";")[0] or "unknown"
            rejected_by_reason[key] = rejected_by_reason.get(key, 0) + 1
    return {
        "total": len(contacts),
        "new_today": sum(_found_day(row, field) == day for row in contacts),
        "sent_total": sent_total,
        "sent_today": sum(_sent(row, field) and _sent_day(row, field) == day for row in contacts),
        "with_email": sum(bool(row.get("emailaddress1")) for row in contacts),
        # Suppression list: addresses that must never receive mail again
        # (hard bounce, mailbox full, user unknown, complaint, Resend
        # suppression, or definitive pre-send verification failure).
        "suppressed": sum(bool(row.get(field("suppressed"))) for row in contacts),
        "pre_send_rejected": sum(rejected_by_reason.values()),
        "pre_send_rejected_by_reason": rejected_by_reason,
        "soft_bounce_paused": sum(_reason(row, field).startswith("soft_bounce:") for row in contacts),
        "bounced": bounced,
        "complained": sum(row.get(field("deliverystatus")) == "complained" for row in contacts),
        "bounce_rate": (bounced / sent_total) if sent_total else 0.0,
        "sent_last_7_days": len(recent),
        "bounced_last_7_days": sum(
            row.get(field("deliverystatus")) in ("bounced", "soft_bounced")
            or _reason(row, field).startswith("email.bounced")
            for row in recent
        ),
        "complained_last_7_days": sum(
            row.get(field("deliverystatus")) == "complained" for row in recent
        ),
    }


def _email_link(row, field):
    message_id = row.get(field("resendid"))
    if not message_id:
        return "Unavailable (no message ID)"
    try:
        message_id = str(UUID(str(message_id)))
    except ValueError:
        return "Unavailable (invalid message ID)"
    return (
        f'<a href="https://resend.com/emails/{message_id}">View email in Resend</a>'
        f'<br><small>Message ID: {message_id}</small>'
    )


def _table(contacts, field):
    rows = []
    for row in contacts:
        description = str(row.get("description") or "")
        source = row.get(field("sourceurl")) or row.get("websiteurl") or ""
        if "Original source URL: " in description:
            original = description.split("Original source URL: ", 1)[1].splitlines()
            source = original[0] if original else source
        source = _source_url(source)
        source_html = f'<a href="{_text(source)}" rel="noreferrer">Source</a>' if source else "Unavailable"
        status = "Recorded sent" if _sent(row, field) else "No confirmed send"
        if row.get(field("suppressed")):
            status += " / do not contact"
        cells = [
            "<strong>" + _text(row.get("companyname") or "Unnamed contact") + "</strong><br>"
            + _text(row.get("emailaddress1") or "No email recorded") + "<br>"
            + _text(row.get("telephone1") or "No phone recorded"),
            _text(row.get(field("city")) or "Unknown city") + "<br>"
            + _text(row.get(field("category")) or "Unknown category"),
            "Found: " + _text(row.get(field("discoveredat")) or "Unknown") + "<br>"
            + "Last send timestamp (CRM): " + _text(row.get(field("lastsentat")) or "None recorded"),
            "<strong>" + _text(status) + "</strong><br>"
            + "CRM status: " + _text(row.get(field("status")) or "Unknown") + "<br>"
            + "Delivery (CRM): " + _text(row.get(field("deliverystatus")) or "Unknown"),
            _email_link(row, field) + "<br><br>" + source_html,
        ]
        rows.append("<tr>" + "".join(
            '<td style="vertical-align:top;overflow-wrap:anywhere;padding:12px">' + value + "</td>"
            for value in cells
        ) + "</tr>")
    headers = ("Contact", "City / category", "Dates", "Email status", "Email / source")
    return (
        '<table border="1" cellpadding="8" cellspacing="0"><thead><tr>'
        + "".join("<th>" + value + "</th>" for value in headers)
        + "</tr></thead><tbody>" + "".join(rows)
        + ("<tr><td colspan=\"5\">No contacts in this group.</td></tr>" if not rows else "")
        + "</tbody></table>"
    )


def render_campaign_report(contacts, field, day, send_limit=20, discovery_limit=22, healthy_weeks=0, learning_html=""):
    stats = campaign_stats(contacts, field, day)
    today = [row for row in contacts if _found_day(row, field) == day]
    previous = [row for row in contacts if _found_day(row, field) != day]
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>ServiceApp campaign report</title>'
        '<style>body{font-family:Arial,sans-serif;background:#f3f6fb;color:#14243a;margin:24px}'
        'main{background:white;border-radius:12px;padding:24px;max-width:1200px;margin:auto}th{background:#eaf2ff}'
        'td,th{text-align:left;vertical-align:top}table{border-collapse:collapse;font-size:13px}'
        'a{color:#1454c4}.table-wrap{overflow-x:auto}h1{color:#1454c4}</style></head><body><main>'
        '<h1>ServiceApp Email Campaign Agent</h1>'
        f'<p>Report date: {_text(day)} (America/Sao_Paulo)</p>'
        f'<p><strong>New contacts today: {stats["new_today"]}</strong> | '
        f'<strong>Total campaign contacts: {stats["total"]}</strong> | '
        f'With email: {stats["with_email"]}</p>'
        f'<p>Recorded sent today: {stats["sent_today"]} | Recorded sent total: {stats["sent_total"]}</p>'
        '<h2>Email verification &amp; suppression</h2>'
        f'<p>Suppressed, never mail again: {stats["suppressed"]} | '
        f'Rejected before send by verification: {stats["pre_send_rejected"]}'
        + (" (" + ", ".join(
            f"{_text(reason)}: {count}"
            for reason, count in sorted(stats["pre_send_rejected_by_reason"].items())
        ) + ")" if stats["pre_send_rejected_by_reason"] else "")
        + f' | Soft-bounce paused, retry later: {stats["soft_bounce_paused"]}</p>'
        f'<p>Bounced: {stats["bounced"]} | Bounce rate: {stats["bounce_rate"]:.1%} '
        f'of recorded sends | Complaints: {stats["complained"]}</p>'
        '<p>Pre-send verification checks syntax, MX records and, where the '
        'network allows it, an SMTP RCPT probe (no message sent). Addresses '
        'that cannot be probed stay sendable as unverified; only definitive '
        'failures (no MX, user unknown, mailbox full) are suppressed. '
        'Bounce figures come from the last delivery status stored in CRM '
        'and can be stale.</p>'
        f'<p>Current daily limits: {send_limit} sends / {discovery_limit} complete contacts; '
        f'completed healthy weeks: {healthy_weeks}</p>'
        '<p>This report covers contact collection and campaign sending. Counts include only this campaign. '
        'CRM send records are not proof of delivery. Blank or unavailable delivery information means unknown, '
        'not zero bounces or complaints. A send timestamp alone does not confirm a send. '
        'New today counts contacts saved in CRM today, not raw search results or additions in the last run.</p>'
        '<p>This report needs no hosting. Email links open your Resend dashboard and require your '
        'Resend account login and access to the sending team. They refer to the recorded message ID, '
        'not a newly generated template. If a message is no longer available, use the displayed ID '
        'to check it in Resend; the report does not download or verify message contents.</p>'
        + '<h2>New contacts today</h2><div class="table-wrap">' + _table(today, field)
        + '</div><h2>Earlier campaign contacts</h2><div class="table-wrap">'
        + _table(previous, field)
        + '</div>' + learning_html
        + '<p>The full report is also attached as an HTML file for local viewing. '
        'Keep this report private: it contains contact data.</p></main></body></html>'
    )
