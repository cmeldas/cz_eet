# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

from . import eet_soap
from .eet_trzba import STATES


class AccountPayment(models.Model):
    """Evidence tržeb z plateb zákazníků v účetnictví (úhrada faktury hotově nebo kartou).

    Tržbou je přijatá platba na deníku se zapnutou evidencí, ne faktura. Potvrzení platby
    zaeviduje její částku, vrácení do konceptu nebo zrušení pošle storno se zápornou částkou,
    nové potvrzení zase kladnou tržbu. Platby z uzávěrky pokladny eviduje pokladna.
    """

    _inherit = "account.payment"

    eet_required = fields.Boolean(related="journal_id.eet_enabled", string="Podléhá EET")
    eet_trzba_ids = fields.One2many("eet.trzba", "payment_id", string="Tržby EET")
    eet_state = fields.Selection(STATES, string="Stav EET", compute="_compute_eet_state", store=True)
    eet_pok = fields.Char(string="POK", compute="_compute_eet_state", store=True)

    @api.depends("eet_trzba_ids.state", "eet_trzba_ids.pok")
    def _compute_eet_state(self):
        for payment in self:
            trzba = payment.eet_trzba_ids.filtered(lambda trzba: trzba.state != "replaced")[:1]
            payment.eet_state = trzba.state or False
            payment.eet_pok = trzba.pok or False

    def _eet_applies(self):
        """Nově evidovat: platba zákazníka na deníku s evidencí, ne z pokladny."""
        self.ensure_one()
        return (
            self.journal_id.eet_enabled
            and self.partner_type == "customer"
            and not self.pos_session_id
            and not self.pos_payment_method_id
        )

    def _eet_evidenced_amount(self):
        """Součet tržeb, které k platbě patří (oprava nahrazuje původní, nepočítá se dvakrát)."""
        self.ensure_one()
        return sum(self.eet_trzba_ids.filtered(lambda trzba: trzba.state != "replaced").mapped("celk_trzba"))

    def _eet_porad_cis(self):
        """Číslo platby; další tržba téže platby (storno, nové potvrzení) dostane příponu ``-2``, ``-3``…"""
        self.ensure_one()
        count = len(self.eet_trzba_ids.filtered(lambda trzba: not trzba.correction_of_id))
        suffix = f"-{count + 1}" if count else ""
        base = eet_soap.sanitize_identifier(self.name or "", 25 - len(suffix)) or f"PAY-{self.id}"
        return base + suffix

    def _eet_sync(self, target):
        """Doeviduje rozdíl mezi ``target(platba)`` a už evidovanou částkou a odešle ho po commitu.

        Potvrzení: cíl je částka platby, vrácení do konceptu a zrušení: nula (storno). Opakované
        volání nic nezdvojí, protože se eviduje jen rozdíl.
        """
        trzby = self.env["eet.trzba"]
        for payment in self:
            currency = payment.company_id.currency_id
            delta = currency.round(target(payment) - payment._eet_evidenced_amount())
            if currency.is_zero(delta):
                continue
            trzby |= self.env["eet.trzba"].create({
                **payment.journal_id._eet_trzba_values(),
                "payment_id": payment.id,
                "porad_cis": payment._eet_porad_cis(),
                "dat_trzby": fields.Datetime.now(),
                "celk_trzba": delta,
            })
        if trzby:
            trzby._send_after_commit()
        return trzby

    def action_post(self):
        result = super().action_post()
        self.filtered(
            lambda payment: payment.state in ("paid", "reconciled") and payment._eet_applies()
        )._eet_sync(lambda payment: payment.amount_company_currency_signed)
        return result

    def action_draft(self):
        evidenced = self.filtered(lambda payment: payment.eet_trzba_ids)
        result = super().action_draft()
        evidenced._eet_sync(lambda payment: 0.0)
        return result

    def action_cancel(self):
        evidenced = self.filtered(lambda payment: payment.eet_trzba_ids)
        result = super().action_cancel()
        evidenced._eet_sync(lambda payment: 0.0)
        return result

    def action_eet_send(self):
        """Tlačítko na platbě: doevidovat chybějící částku a odeslat čekající nebo chybové tržby."""
        self.filtered(
            lambda payment: payment.state in ("paid", "reconciled") and payment._eet_applies()
        )._eet_sync(lambda payment: payment.amount_company_currency_signed)
        self.eet_trzba_ids.filtered(lambda trzba: trzba.state in ("to_send", "error")).action_send()
        return True

    def action_eet_view_trzby(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Tržby EET"),
            "res_model": "eet.trzba",
            "view_mode": "list,form",
            "domain": [("payment_id", "=", self.id)],
            "context": {"default_payment_id": self.id},
        }
