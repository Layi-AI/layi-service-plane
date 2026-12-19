# SPDX-License-Identifier: LGPL-3.0-or-later
"""Run with python -B; no server, registry or database."""
import runpy
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ADDONS = Path(__file__).resolve().parents[3]


class OverviewTests(unittest.TestCase):
    def test_open_pipeline_domain_requires_all_scope_tags(self):
        sales = runpy.run_path(str(ADDONS / 'layi_workspace_auth/pipeline.py'))
        domain = sales['pipeline_domain'](7, 'company', 'registry')
        self.assertTrue({('company_id', '=', 7), ('layi_company_uuid', '=', 'company'),
                         ('layi_registry_ref', '=', 'registry'), ('layi_customer_project_id', '=', False),
                         ('layi_binding_type', '=', 'direct_company'), ('active', '=', True),
                         ('type', '=', 'opportunity'), ('won_status', '=', 'pending')}.issubset(domain))

    def test_comparison_does_not_fill_missing_days_with_zero(self):
        stats = runpy.run_path(str(ADDONS / 'layi_marketing_workspace/outcomes.py'))
        rows = [('2026-12-02', 0, 1), ('2026-11-18', None, None)]
        self.assertEqual(stats['period_totals'](rows, '2026-11-19'), ((0, 1), None))
        self.assertEqual(stats['period_totals']([], '2026-11-19'), (None, None))

    def test_mailing_trace_outcomes_by_day_and_missing_evidence(self):
        stats = runpy.run_path(str(ADDONS / 'layi_marketing_workspace/outcomes.py'))
        first, second, third = [SimpleNamespace(id=i, sent_date=datetime(2026, 12, day))
                                for i, day in enumerate((1, 1, 2), 1)]
        grouped = [(first, 'sent', 2), (first, 'open', 3), (first, 'reply', 1),
                   (second, 'bounce', 4), (second, 'error', 1)]
        rows = stats['daily_outcomes']([first, second, third], grouped)
        self.assertEqual(rows, [('2026-12-02', None, None), ('2026-12-01', 6, 4)])
        self.assertEqual(stats['daily_outcomes']([second], [(second, 'bounce', 4)]),
                         [('2026-12-01', 0, 4)])
        self.assertEqual(stats['daily_outcomes']([first, second], [(first, 'sent', 1)]),
                         [('2026-12-01', None, None)])
        self.assertEqual(stats['daily_outcomes']([], []), [])


if __name__ == '__main__':
    unittest.main()
