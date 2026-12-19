import os
from odoo.tools import config
from . import models, controllers
from .settings import workspace_settings

for key, value in workspace_settings(os.environ).items():
    config[key] = value
