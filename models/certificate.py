# -*- coding: utf-8 -*-
from odoo import fields, models


class CertificateCertificate(models.Model):
    # Aktivity „Obnovit pokladní certifikát EET“ visí přímo na certifikátu (mail.thread kvůli
    # záznamu o splnění aktivity).
    _name = "certificate.certificate"
    _inherit = ["certificate.certificate", "mail.thread", "mail.activity.mixin"]

    scope = fields.Selection(selection_add=[("eet", "EET – pokladní certifikát")])
