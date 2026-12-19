from datetime import datetime, timezone
from uuid import uuid4

from odoo.tests import TransactionCase
from ..context import present


class TestWorkbenchProjection(TransactionCase):
    def test_goal_budget_and_activity_render_with_company_links(self):
        now = datetime.now(timezone.utc).isoformat()
        goal_id, task_id = str(uuid4()), str(uuid4())
        context = present({
            'workspaceOrigin': 'https://board.example.invalid', 'issuePrefix': 'SPA',
            'goals': [{'id': goal_id, 'title': 'Confirmed bookings', 'currentValue': 0,
                       'targetValue': 30, 'unit': 'bookings', 'updatedAt': now}],
            'budgetMonthlyCents': 15000, 'spentMonthlyCents': 0,
            'interactions': [{'taskId': task_id, 'status': 'waiting_on_user', 'updatedAt': now}], 'asOf': now,
        })
        html = str(self.env['ir.ui.view']._render_template('layi_workbench_context.panel', {'desk': context}))
        for target in [f'goals/{goal_id}', 'company/knowledge', 'activity/budgets', f'issues/{task_id}']:
            self.assertIn(f'https://board.example.invalid/SPA/{target}', html)
        self.assertIn('Confirmed bookings', html)
        self.assertIn('Waiting on user', html)
        self.assertIn('150.00', html)
        sales = self.env['ir.ui.view']._render_template('layi_workspace_auth.sales_overview', {
            'company': 'Spa', 'overview': {'desk': context, 'available': False, 'refreshed': now}, 'stage': None,
        })
        self.assertIn('https://board.example.invalid/SPA/company/knowledge', str(sales))
        self.assertIn('data-widget="activity"', str(sales))
        self.assertNotIn('data-widget="delivery"', str(sales))

    def test_refuses_unscoped_or_stale_context(self):
        for data in [{'workspaceOrigin': 'javascript:alert(1)'}, {'issuePrefix': '../other'},
                     {'asOf': '2000-01-01T00:00:00Z'}]:
            with self.assertRaises(ValueError):
                present({'workspaceOrigin': 'https://board.example.invalid', 'issuePrefix': 'SPA',
                         'goals': [], 'interactions': [], 'budgetMonthlyCents': None, 'spentMonthlyCents': None,
                         'asOf': datetime.now(timezone.utc).isoformat(), **data})
