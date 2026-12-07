# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    eet_responsible_user_id = fields.Many2one(
        "res.users",
        string="Odpovědná osoba za EET",
        help="Dostává aktivity: končící pokladní certifikát, tržby v chybě nebo dlouho neodeslané, "
        "nesouhlasící podpis odpovědi. Bez vyplnění je dostane administrátor.",
    )
    eet_check_response_signature = fields.Boolean(
        string="Kontrolovat podpis odpovědi",
        help="U každého potvrzení s POK ověřit elektronický podpis správce daně (certifikát GFŘ od I.CA). "
        "POK se uloží vždy; když podpis nesouhlasí, dostane odpovědná osoba aktivitu.",
    )
