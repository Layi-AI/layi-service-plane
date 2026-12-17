"""Check packaged runtime sources without reading any host fixture or mount."""
import json
from pathlib import Path

roots = ('layi_crm_scope', 'layi_workspace_auth', 'layi_workspace_brand',
         'layi_marketing_workspace', 'layi_agent_interaction')
for name in roots:
    assert (Path('/mnt/extra-addons') / name / '__manifest__.py').is_file()
    assert (Path('/app/layi_addons') / name / '__manifest__.py').is_file()
assert Path('/app/odoo-bin').is_file()
assert not list(Path('/mnt/extra-addons').glob('*/tests'))
assert not list(Path('/mnt/extra-addons').glob('*/tests_root'))
assert not list(Path('/mnt/extra-addons').glob('*/.fixture_addons'))
assert not list(Path('/mnt/extra-addons').rglob('__pycache__'))
assert (Path('/mnt/extra-addons/layi_workspace_brand/static/img/logo.svg')).is_file()
assert (Path('/mnt/extra-addons/layi_workspace_brand/static/img/favicon.svg')).is_file()
print(json.dumps({'status': 'packaged', 'addon_roots': roots, 'source_builtin_assets': True,
                  'pycache_excluded': True, 'fixtures_excluded': True}))
