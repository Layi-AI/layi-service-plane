# SPDX-License-Identifier: LGPL-3.0-or-later
from collections import defaultdict


def daily_outcomes(mailings, grouped):
    """Do not report partial totals when any send lacks production evidence."""
    totals = defaultdict(lambda: [0, 0])
    evidenced = set()
    for mailing, status, count in grouped:
        if status not in ('sent', 'open', 'reply', 'bounce', 'error'):
            continue
        evidenced.add(mailing.id)
        row = totals[mailing.sent_date.date().isoformat()]
        if status != 'error':
            row[int(status == 'bounce')] += count
    for mailing in mailings:
        if mailing.id not in evidenced:
            totals[mailing.sent_date.date().isoformat()] = [None, None]
    return [(day, *totals[day]) for day in sorted(totals, reverse=True)]


def period_totals(days, cutoff):
    def totals(rows):
        if not rows or any(delivered is None for _, delivered, _ in rows):
            return None
        return sum(row[1] for row in rows), sum(row[2] for row in rows)

    return totals([row for row in days if row[0] >= cutoff]), totals([row for row in days if row[0] < cutoff])
