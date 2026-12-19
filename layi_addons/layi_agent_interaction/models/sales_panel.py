# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import api, models
from odoo.exceptions import AccessDenied

from .broker import text


class SalesPanel(models.AbstractModel):
    _inherit = 'layi.agent.interaction'

    @api.private
    def _sales_panel(self, mapping, record, form):
        """Only the verified direct workspace controller supplies the mapping."""
        user = self._validate_staff()
        intent = form.get('intent')
        reference = {'intent', 'conversation_id', 'agent_uid'}
        expected = {
            'catalog': {'intent'}, 'open': {'intent', 'agent_uid', 'prompt'},
            'history': reference, 'current': reference,
            'send': reference | {'prompt', 'input_id', 'generation'},
        }
        if (type(record) is not int or not 1 <= record <= 2147483647
                or set(form) != expected.get(intent) or mapping.env != self.env):
            raise AccessDenied('Invalid Sales interaction')
        company, project, application = self._target()
        if project or self._mapping(company, project, application) != mapping:
            raise AccessDenied('Direct Sales membership required')
        # Repeat the exact registry, role, database and open-opportunity checks
        # on every POST. Never pass the elevated overview reader to the broker.
        overview = mapping._sales_overview(record=record)
        if not overview.get('worker_panel') or overview['record']['id'] != record:
            raise AccessDenied('Sales interaction unavailable')
        recording = {'model': 'crm.lead', 'id': record}
        binding = {'company': company, 'project': None, 'application': application,
                   'mapping': mapping, 'record': self.env['crm.lead'].browse(record)}
        if intent == 'catalog':
            rows = self.env['layi.worker.interaction.conversation'].search([
                ('owner_id', '=', user.id), ('record_model', '=', 'crm.lead'), ('record_id', '=', record),
            ], limit=2)
            if rows:
                rows._check_owner_scope(mapping, binding['record'])
                return {'existing': {'conversation_id': rows.conversation_id, 'agent_uid': rows.agent_uid}}
            return self.env['layi.worker.catalog']._workers(binding)

        raw = {key: value for key, value in form.items() if key not in ('input_id', 'generation')}
        if intent != 'current':
            raw['recording'] = recording
        if intent == 'history':
            raw.update(prompt='', since_seq=0)
        if intent in ('open', 'send'):
            raw['prompt'] = text(raw['prompt'], 4096).strip()
            if not raw['prompt']:
                raise AccessDenied('A question or reply is required')
        _, data = self._input(raw)
        if intent == 'open':
            workers = self.env['layi.worker.catalog']._workers(binding)['workers']
            if not any(worker['agent_uid'] == data['agent_uid'] for worker in workers):
                raise AccessDenied('Select an assigned Sales worker')
            return self._open_bound(binding, recording, data['agent_uid'], data['prompt'])

        row = self._owned(binding, data['conversation_id'], data['agent_uid'])
        if intent == 'send':
            # A stale tab must not answer a newly requested input, even for the
            # same worker and opportunity. Re-observe under the conversation lock.
            current = self._invoke('current', binding, row, {'since_seq': 0})
            pending = current['pending_input']
            if (not pending or pending['id'] != form['input_id']
                    or str(pending['generation']) != form['generation']):
                raise AccessDenied('Refresh the worker request before replying')
            return self._invoke('send', binding, row, {'prompt': data['prompt']})
        return self._invoke(intent, binding, row, {'since_seq': 0})
