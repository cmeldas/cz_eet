# -*- coding: utf-8 -*-
from odoo import _, api, models
from odoo.exceptions import ValidationError


class AccountJournal(models.Model):
    """Deník hotovosti nebo banky jako pokladní zařízení EET pro platby zákazníků v účetnictví.

    Tržbou je přijatá platba (úhrada faktury hotově nebo kartou), ne faktura. Platby z pokladny
    (uzávěrka relace) eviduje pokladna, deník je přeskočí.
    """

    _name = "account.journal"
    _inherit = ["account.journal", "eet.settings.mixin"]

    def _eet_link_values(self):
        self.ensure_one()
        return {"journal_id": self.id}

    @api.constrains("eet_enabled", "type")
    def _check_eet_journal_type(self):
        for journal in self.filtered("eet_enabled"):
            if journal.type not in ("cash", "bank"):
                raise ValidationError(_("EET (%s): evidovat tržby jde jen na deníku hotovosti nebo banky.", journal.name))
