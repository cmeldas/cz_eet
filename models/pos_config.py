# -*- coding: utf-8 -*-
from odoo import models


class PosConfig(models.Model):
    """Pokladna jako pokladní zařízení EET; pole a kontroly jsou v ``eet.settings.mixin``."""

    _name = "pos.config"
    _inherit = ["pos.config", "eet.settings.mixin"]

    def _eet_link_values(self):
        self.ensure_one()
        return {"config_id": self.id}
