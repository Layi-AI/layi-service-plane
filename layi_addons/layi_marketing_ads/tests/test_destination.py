import ast
import json
from xml.etree import ElementTree
import runpy
import unittest
from pathlib import Path
from uuid import uuid4

resolve = runpy.run_path(str(Path(__file__).parents[1] / 'destination.py'))['resolve']


class TestPanel(unittest.TestCase):
    def test_overview_context_independent_of_ads(self):
        addon = Path(__file__).parents[2] / 'layi_marketing_workspace'
        manifest = ast.literal_eval((addon / '__manifest__.py').read_text())
        self.assertIn('layi_workbench_context', manifest['depends'])
        views = ElementTree.parse(addon / 'templates/marketing_workspace.xml')
        calls = views.findall("./template[@id='overview']//t[@t-call='layi_workbench_context.panel']")
        self.assertEqual(len(calls), 1)


class TestDestination(unittest.TestCase):
    def setUp(self):
        self.scope = {key: str(uuid4()) for key in ('database', 'application', 'company', 'binding')}
        self.config = dict(self.scope, origin='https://agency.example.test', customer=str(uuid4()),
                           verified=True, evidence=str(uuid4()), expires=2000)

    def test_exact(self):
        self.assertEqual(resolve(json.dumps(self.config), self.scope, 1000),
                         'https://agency.example.test/portal/advertising?customer=' + self.config['customer'])

    def test_fail_closed(self):
        for value in ['', None, '[]', '{', 'null', '{"verified":false,' + json.dumps(self.config)[1:]]:
            self.assertIsNone(resolve(value, self.scope, 1000))
        for key in self.config:
            partial = self.config.copy()
            del partial[key]
            self.assertIsNone(resolve(json.dumps(partial), self.scope, 1000), key)
        for key in self.scope:
            self.assertIsNone(resolve(json.dumps(self.config), {**self.scope, key: str(uuid4())}, 1000))
        for change in [dict(verified=1), dict(expires=1000), dict(expires='never'), dict(evidence=''),
                       dict(customer='not-a-uuid'), dict(customer=self.config['customer'] + '&other=x'),
                       dict(token='unexpected'), dict(customer=None)]:
            self.assertIsNone(resolve(json.dumps({**self.config, **change}), self.scope, 1000))

    def test_origin_only(self):
        for origin in ['http://agency.test', 'https://user@agency.test', 'https://agency.test/path',
                       'https://agency.test?x', 'https://agency.test#x', 'https://agency.test\\@host',
                       'https://agency.test\n', '//agency.test', None]:
            self.assertIsNone(resolve(json.dumps(dict(self.config, origin=origin)), self.scope, 1000))
