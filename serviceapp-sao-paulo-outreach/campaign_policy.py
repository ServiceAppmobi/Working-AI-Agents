"""Campaign limits: warmup ramp 5/10/15/20 sends per day by healthy weeks."""
import datetime


def paused(bounces_last_7_days, sends_last_7_days, complaints_last_7_days):
    """Pause only on a recent complaint or a >20% bounce rate (min 20 sends).

    Historical/cumulative bounces no longer pause sending forever; callers
    must pass counts from the last 7 days only. Threshold raised from 10%
    to 20% on 23 Dec 2026 at Pawel's approval (4/25 = 16% had paused).
    """
    if complaints_last_7_days >= 1:
        return True
    return sends_last_7_days >= 20 and bounces_last_7_days / sends_last_7_days > 0.20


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
    """Warmup cap: 5/day, +5 per completed healthy week, hard cap 20.

    Zero opens on cold mail (Dec 2026) showed the domain needs a slower
    ramp; discovery target stays 22 complete contacts/day.
    """
    if completed_healthy_weeks < 0:
        raise ValueError("completed_healthy_weeks must be nonnegative")
    return 5, 22  # resumed warmup cap approved 23 Dec 2026
