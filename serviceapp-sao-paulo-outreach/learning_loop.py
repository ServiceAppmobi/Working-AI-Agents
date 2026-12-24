"""Deterministic learning loop for the São Paulo company outreach agent.

State mechanism: the existing Dataverse CRM campaign contacts. Every
contact already persists its source URL, category, discovery date, send
timestamp, Resend id and last delivery status; the collector additionally
records the discovery query template in the contact description. This
module derives run outcomes, rolling 7/28-day baselines and bounded
adaptations from those records on every run -- no extra database, no AI
calls, no new external service.

Adaptations are deliberately conservative and reversible:
- source/query/category weights are bounded to [0.25, 2.0] and only move
  on enough evidence (>= 3 found or >= 3 sent in 28 days);
- downweighted items keep an exploration slot, so a source that recovers
  is noticed instead of being starved forever;
- address verification tightens as the recent bounce rate rises, but a
  personal address (Gmail etc.) is never rejected for being personal --
  small entrepreneurs often have no company domain;
- nothing here can raise the daily send cap, override the delivery
  pause policy, or resurrect a suppressed/bounced/complained address.

Replies are explicitly unavailable: Resend's ``last_event`` has no reply
event and no inbound mailbox is connected to this agent, so the journal
reports ``replies: unavailable`` instead of inventing a zero.
"""
import datetime
import html
import json
from urllib.parse import urlsplit

SAO_PAULO_TZ = datetime.timezone(datetime.timedelta(hours=-3))
MIN_WEIGHT = 0.25
MAX_WEIGHT = 2.0
EXPLORATION_EVERY = 5  # 1 in 5 slots explores a downweighted item
REPLIES_STATUS = (
    "unavailable (Resend last_event has no reply event and no inbound "
    "mailbox is connected to this agent)"
)
QUERY_MARKER = "Discovery query: "


def _day(value):
    """Calendar day (São Paulo) of a CRM date/datetime value, or None."""
    if not value:
        return None
    text = str(value).strip()
    try:
        return datetime.date.fromisoformat(text[:10]) if len(text) == 10 else \
            datetime.datetime.fromisoformat(text.replace("Z", "+00:00")) \
            .astimezone(SAO_PAULO_TZ).date()
    except ValueError:
        return None


def source_key(row, field):
    """Hostname of the page a contact was found on (its source)."""
    description = str(row.get("description") or "")
    url = ""
    if "Original source URL: " in description:
        lines = description.split("Original source URL: ", 1)[1].splitlines()
        url = lines[0] if lines else ""
    url = url or row.get(field("sourceurl")) or row.get("websiteurl") or ""
    try:
        host = (urlsplit(str(url)).hostname or "").lower().removeprefix("www.")
    except ValueError:
        host = ""
    return host or "unknown"


def query_key(row):
    """Discovery query template recorded at collection time."""
    for line in str(row.get("description") or "").splitlines():
        if line.startswith(QUERY_MARKER):
            return line[len(QUERY_MARKER):].strip() or "unknown"
    return "unknown (collected before query attribution)"


def category_key(row, field):
    return str(row.get(field("category")) or "não verificada")


def _is_sent(row, field):
    return bool(row.get(field("resendid"))) or row.get(field("status")) in ("sent", "sending")


def _verification_rejected(row, field):
    return str(row.get(field("suppressionreason")) or "").startswith("email.verification:")


def _empty():
    return {"found": 0, "verified": 0, "sent": 0, "delivered": 0, "opened": 0,
            "clicked": 0, "bounced": 0, "complained": 0, "suppressed": 0}


def _accumulate(bucket, row, field, found_in_window, sent_in_window):
    if found_in_window:
        bucket["found"] += 1
        # Verified = survived the pre-send gate (not definitively rejected
        # by syntax/MX/SMTP evidence). Contacts not yet attempted count as
        # verified-so-far; the sent cohort below carries the hard outcomes.
        if not _verification_rejected(row, field):
            bucket["verified"] += 1
    if sent_in_window:
        bucket["sent"] += 1
        status = str(row.get(field("deliverystatus")) or "").lower()
        reason = str(row.get(field("suppressionreason")) or "")
        if status == "clicked":
            bucket["clicked"] += 1
        elif status == "opened":
            bucket["opened"] += 1
        elif status == "delivered":
            bucket["delivered"] += 1
        if status in ("bounced", "soft_bounced") or reason.startswith("email.bounced"):
            bucket["bounced"] += 1
        if status == "complained":
            bucket["complained"] += 1
    if row.get(field("suppressed")):
        bucket["suppressed"] += 1


def _rates(bucket):
    sent = bucket["sent"]
    positive = bucket["delivered"] + bucket["opened"] + bucket["clicked"]
    return {
        **bucket,
        "positive": positive,
        "bounce_rate": round(bucket["bounced"] / sent, 4) if sent else 0.0,
        "complaint_rate": round(bucket["complained"] / sent, 4) if sent else 0.0,
        # Resend last_event is the latest event only, so opened/clicked
        # rows are not also counted as delivered; rates use the union.
        "engagement_rate": round((bucket["opened"] + bucket["clicked"]) / sent, 4) if sent else 0.0,
        "replies": None,
        "replies_status": REPLIES_STATUS,
    }


def window_stats(contacts, field, today, days):
    """Outcomes for the rolling ``days``-day window ending ``today``.

    Found/verified are attributed to the discovery day; sent and delivery
    outcomes to the send day, so a bounce is charged to the cohort that
    was mailed, not to the day Resend reported it.
    """
    start = today - datetime.timedelta(days=days - 1)
    totals = _empty()
    by = {"source": {}, "query": {}, "category": {}}
    keys = {"source": lambda r: source_key(r, field),
            "query": query_key,
            "category": lambda r: category_key(r, field)}
    for row in contacts:
        found_day = _day(row.get(field("discoveredat")))
        sent_day = _day(row.get(field("lastsentat")))
        found_in = bool(found_day and start <= found_day <= today)
        sent_in = bool(_is_sent(row, field) and sent_day and start <= sent_day <= today)
        if not found_in and not sent_in:
            continue
        _accumulate(totals, row, field, found_in, sent_in)
        for dimension, key_fn in keys.items():
            bucket = by[dimension].setdefault(key_fn(row), _empty())
            _accumulate(bucket, row, field, found_in, sent_in)
    return {
        "days": days,
        "from": start.isoformat(),
        "to": today.isoformat(),
        "totals": _rates(totals),
        **{dimension: {key: _rates(bucket) for key, bucket in sorted(buckets.items())}
           for dimension, buckets in by.items()},
    }


def baseline(contacts, field, today):
    """Rolling 7-day and 28-day baselines from CRM outcomes."""
    return {"7d": window_stats(contacts, field, today, 7),
            "28d": window_stats(contacts, field, today, 28)}


def weight_for(stats):
    """Bounded weight for one source/query/category from its 28d stats.

    Returns (weight, reason). Insufficient evidence keeps weight 1.0 so
    new sources are explored at full rate until they prove themselves
    either way.
    """
    found, verified, sent = stats["found"], stats["verified"], stats["sent"]
    positive, bounced, complained = stats["positive"], stats["bounced"], stats["complained"]
    if found >= 5 and verified == 0:
        return MIN_WEIGHT, f"zero verified yield: {verified}/{found} found passed verification in 28d"
    if found < 3 and sent < 3:
        return 1.0, f"insufficient evidence: found={found}, sent={sent} in 28d; exploring at full weight"
    if sent >= 3:
        conversion = (positive + 0.5) / (sent + 2)  # Laplace-smoothed
        basis = f"positive {positive}/{sent} sent in 28d"
    else:
        conversion = 0.5 * verified / max(found, 1)
        basis = f"verified {verified}/{found} found in 28d, only {sent} sent"
    weight = 0.5 + conversion + 0.25 * stats["engagement_rate"]
    if sent:
        weight *= 1.0 - min(0.9, (bounced + 2 * complained) / sent)
        basis += f", bounced={bounced}, complained={complained}"
    weight = round(max(MIN_WEIGHT, min(MAX_WEIGHT, weight)), 2)
    direction = "upweighted" if weight > 1.0 else "downweighted" if weight < 1.0 else "unchanged"
    return weight, f"{direction}: {basis}"


def weights_and_journal(contacts, field, today):
    """Weights per dimension plus journal entries for every adaptation.

    Each journal entry carries the reason and the numbers behind it, so
    the weekly report can explain exactly why the agent changed course.
    """
    base = baseline(contacts, field, today)
    weights = {"source": {}, "query": {}, "category": {}}
    journal = []
    for dimension in weights:
        for key, stats in base["28d"][dimension].items():
            weight, reason = weight_for(stats)
            weights[dimension][key] = weight
            if weight != 1.0:
                journal.append({
                    "date": today.isoformat(), "type": "weight",
                    "dimension": dimension, "key": key, "weight": weight,
                    "reason": reason,
                    "found_28d": stats["found"], "verified_28d": stats["verified"],
                    "sent_28d": stats["sent"], "positive_28d": stats["positive"],
                    "bounced_28d": stats["bounced"], "complained_28d": stats["complained"],
                })
    tier, tier_reason = verification_tier(base)
    if tier:
        journal.append({"date": today.isoformat(), "type": "verification_tier",
                        "tier": tier, "reason": tier_reason,
                        "sent_7d": base["7d"]["totals"]["sent"],
                        "bounced_7d": base["7d"]["totals"]["bounced"],
                        "sent_28d": base["28d"]["totals"]["sent"],
                        "bounced_28d": base["28d"]["totals"]["bounced"]})
    return weights, journal, base


def verification_tier(base):
    """How strict pre-send verification must be, from recent bounces.

    Tier 0 normal; tier 1 at >=5% bounces (min 10 sends in 7d or 28d);
    tier 2 at >=10%. The hard pause (>20% with >=20 sends/7d or any
    complaint) stays in campaign_policy.paused and is not weakened here.
    """
    worst = 0.0
    evidence = []
    for label in ("7d", "28d"):
        totals = base[label]["totals"]
        if totals["sent"] >= 10:
            worst = max(worst, totals["bounce_rate"])
            evidence.append(f"{label}: {totals['bounced']}/{totals['sent']} bounced "
                            f"({totals['bounce_rate']:.1%})")
    tier = 2 if worst >= 0.10 else 1 if worst >= 0.05 else 0
    reason = ("bounce rate " + "; ".join(evidence) +
              f" -> verification tier {tier}") if evidence else \
        "fewer than 10 sends in 7d and 28d -> verification tier 0"
    return tier, reason


def verification_gate(result, tier):
    """Apply the learning tier on top of email_verification's verdict.

    Returns (allowed, reason). A hold is not a suppression: the contact
    stays ``new`` and is reconsidered when the bounce rate recovers.
    Personal addresses are never held for being personal.
    """
    if not result.get("sendable"):
        return False, result.get("reason") or "not_sendable"
    if tier <= 0:
        return True, "ok"
    status = result.get("status")
    if tier >= 1 and result.get("role") and status == "unverified":
        return False, "learning_hold_role_unverified"
    if tier >= 1 and float(result.get("confidence") or 0) < 0.65 and not result.get("personal"):
        return False, "learning_hold_low_confidence"
    if tier >= 2 and not result.get("personal") and status not in ("valid", "role"):
        # SMTP probe could not prove this company mailbox exists; while
        # bounces are high, do not spend domain reputation on it.
        return False, "learning_hold_unverified_company"
    if tier >= 2 and result.get("role"):
        return False, "learning_hold_role_high_bounce"
    return True, "ok"


def min_send_delay_seconds(tier):
    """Spacing floor between sends; wider while bounces are elevated."""
    return 60 + 30 * max(0, tier)


def order_queries(queries, query_weights):
    """Best-yielding queries first, with one exploration slot kept.

    The lowest-weighted query is moved into the first few positions so a
    downweighted query still runs regularly and can earn its weight back.
    """
    ordered = sorted(queries, key=lambda q: -query_weights.get(q, 1.0))
    if len(ordered) > EXPLORATION_EVERY and query_weights.get(ordered[-1], 1.0) < 1.0:
        ordered.insert(2, ordered.pop())
    return ordered


def order_candidates(rows, field, weights, is_personal, is_role):
    """Send order: learned category x source weight, personal first on ties.

    Every EXPLORATION_EVERY-th slot goes to the lowest-scored remaining
    candidate, bounding how long a downweighted category/source waits.
    """
    def score(row):
        return (weights.get("category", {}).get(category_key(row, field), 1.0)
                * weights.get("source", {}).get(source_key(row, field), 1.0))

    def rank(row):
        email = row.get("emailaddress1")
        return 2 if is_role(email) else 0 if is_personal(email) else 1

    ordered = sorted(rows, key=lambda r: (-score(r), rank(r),
                                          (r.get("emailaddress1") or "").lower()))
    if len(ordered) >= EXPLORATION_EVERY and score(ordered[-1]) < score(ordered[0]):
        ordered.insert(EXPLORATION_EVERY - 1, ordered.pop())
    return ordered


def journal_lines(journal):
    return ["LEARNING_JOURNAL " + json.dumps(entry, ensure_ascii=False, sort_keys=True)
            for entry in journal]


def _totals_line(label, totals):
    return (f"{label}: found={totals['found']}, verified={totals['verified']}, "
            f"sent={totals['sent']}, delivered={totals['delivered']}, "
            f"opened={totals['opened']}, clicked={totals['clicked']}, "
            f"bounced={totals['bounced']} ({totals['bounce_rate']:.1%}), "
            f"complained={totals['complained']}, replies={REPLIES_STATUS}")


def render_learning_text(contacts, field, today):
    """Plain-text learning report (weekly email + stdout dry-run)."""
    weights, journal, base = weights_and_journal(contacts, field, today)
    tier, tier_reason = verification_tier(base)
    lines = [
        f"ServiceApp company agent — learning report {today.isoformat()} (America/Sao_Paulo)",
        _totals_line("Last 7 days", base["7d"]["totals"]),
        _totals_line("Last 28 days", base["28d"]["totals"]),
        f"Verification tier: {tier} ({tier_reason})",
        f"Minimum spacing between sends: {min_send_delay_seconds(tier)}s",
        "",
        "Adaptations (learning journal):",
    ]
    if journal:
        for entry in journal:
            lines.append("- " + json.dumps(entry, ensure_ascii=False, sort_keys=True))
    else:
        lines.append("- none: every source/query/category is at weight 1.0 "
                     "(insufficient evidence or neutral yield) and verification is tier 0")
    for dimension in ("category", "source", "query"):
        lines += ["", f"Yield by {dimension} (28d):"]
        stats_by_key = base["28d"][dimension]
        if not stats_by_key:
            lines.append("- no contacts in window")
        for key, stats in sorted(stats_by_key.items(),
                                 key=lambda item: -weights[dimension].get(item[0], 1.0)):
            lines.append(
                f"- {key}: weight={weights[dimension].get(key, 1.0)}, "
                f"found={stats['found']}, verified={stats['verified']}, sent={stats['sent']}, "
                f"positive={stats['positive']}, bounced={stats['bounced']}, "
                f"complained={stats['complained']}")
    return "\n".join(lines) + "\n"


def render_learning_html(contacts, field, today):
    """Learning section embedded in the daily campaign report email."""
    text = render_learning_text(contacts, field, today)
    return ("<h2>Learning loop (7/28-day baselines &amp; adaptations)</h2>"
            "<pre style=\"white-space:pre-wrap;font-size:12px\">"
            + html.escape(text) + "</pre>")
