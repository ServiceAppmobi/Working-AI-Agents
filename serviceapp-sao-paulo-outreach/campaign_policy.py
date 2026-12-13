"""Campaign limits: a hard cap of 20 sends per day, with no weekly ramp."""
import datetime


def paused(bounces, complaints, opt_outs, evidence_complete):
    return not evidence_complete or complaints >= 1 or bounces >= 2 or opt_outs >= 2


def completed_healthy_weeks(contacts, field, start_date, today):
    sent_by_day = {}
    for contact in contacts:
        value = contact.get(field("lastsentat"))
        if not value:
            continue
        try:
            timestamp = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                continue
            day = timestamp.astimezone(
                datetime.timezone(datetime.timedelta(hours=-3))
            ).date()
        except ValueError:
            continue
        if start_date <= day < today:
            sent_by_day.setdefault(day, []).append(contact)
    if not sent_by_day:
        return 0
    ramp_start = min(sent_by_day)
    complete_weeks = max(0, (today - ramp_start).days // 7)
    healthy_weeks = 0
    for week in range(complete_weeks):
        week_start = ramp_start + datetime.timedelta(days=week * 7)
        week_end = week_start + datetime.timedelta(days=7)
        sent = [contact for day, rows in sent_by_day.items() if week_start <= day < week_end for contact in rows]
        if not sent or any(
            contact.get(field("deliverystatus")) != "delivered"
            or contact.get(field("suppressed"))
            for contact in sent
        ):
            break
        healthy_weeks += 1
    return healthy_weeks


def limits(completed_healthy_weeks=0):
    """Return the fixed (send, discovery) daily limits.

    The send limit is a hard cap of 20 emails per day: it never rises
    above 20, however many healthy weeks have completed. The discovery
    target is likewise fixed at 22 complete contacts per day. The
    healthy-week count is accepted (and validated) only so existing
    callers/reporting can keep passing it; it does not affect limits.
    """
    if completed_healthy_weeks < 0:
        raise ValueError("completed_healthy_weeks must be nonnegative")
    return 20, 22
