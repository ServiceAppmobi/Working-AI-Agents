"""Conservative campaign policy; live activation requires durable delivery evidence."""
def paused(bounces, complaints, opt_outs, evidence_complete):
    return not evidence_complete or complaints >= 1 or bounces >= 2 or opt_outs >= 2


def limits(completed_healthy_weeks):
    if completed_healthy_weeks < 0:
        raise ValueError("completed_healthy_weeks must be nonnegative")
    send = 20
    for _ in range(completed_healthy_weeks):
        send = (send * 11 + 9) // 10
    return send, (send * 11 + 9) // 10
