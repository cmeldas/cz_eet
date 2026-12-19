# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

PAYMENT_PROGRAM_TYPES = ("gift_card", "ewallet")


class LoyaltyProgram(models.Model):
    _inherit = "loyalty.program"

    eet_free = fields.Boolean(
        string="Darované poukazy (bez úhrady)",
        help="Poukazy z tohoto programu se rozdávají zdarma (tombola, dárek, kompenzace). Jejich uplatnění "
        "je sleva, ne platba: do evidence tržeb jde jen to, co zákazník doplatí. Program proto nesmí mít "
        "produkt k prodeji; prodávané poukazy patří do běžného programu.",
    )

    @api.onchange("eet_free")
    def _onchange_eet_free(self):
        # Nový program dostane od Odoo výchozí produkt k prodeji; darované poukazy se neprodávají.
        if self.eet_free and self.program_type in PAYMENT_PROGRAM_TYPES:
            self.trigger_product_ids = False

    # Kontrola je až po zápisu, ne v @api.constrains: formulář posílá označení i vyprázdněné
    # produkty najednou a omezení na eet_free by se vyhodnotilo dřív, než se produkty
    # (related pole přes pravidlo) opravdu odeberou.
    @api.model_create_multi
    def create(self, vals_list):
        programs = super().create(vals_list)
        programs.rule_ids._check_eet_free_program()
        return programs

    def write(self, vals):
        result = super().write(vals)
        if {"eet_free", "rule_ids", "trigger_product_ids", "program_type"} & set(vals):
            self.rule_ids._check_eet_free_program()
        return result


class LoyaltyRule(models.Model):
    _inherit = "loyalty.rule"

    @api.constrains("product_ids", "program_id")
    def _check_eet_free_program(self):
        """Program darovaných poukazů nejde prodávat: prodaný poukaz je platba a eviduje se."""
        for rule in self:
            program = rule.program_id
            if program.eet_free and program.program_type in PAYMENT_PROGRAM_TYPES and rule.product_ids:
                raise ValidationError(_(
                    "Program „%(program)s“ je označený jako darované poukazy (bez úhrady), a přitom má produkt "
                    "k prodeji (%(products)s). Produkt z programu odeber, nebo zruš označení: prodávané poukazy "
                    "patří do běžného programu, aby se jejich prodej i uplatnění evidovaly.",
                    program=program.name, products=", ".join(rule.product_ids.mapped("display_name")),
                ))


class LoyaltyCard(models.Model):
    _inherit = "loyalty.card"

    eet_free = fields.Boolean(
        string="Darovaný poukaz (bez úhrady)",
        tracking=True,
        copy=False,
        help="Poukaz nikdo nezaplatil (dárek, tombola, kompenzace). Jeho uplatnění je sleva, ne platba: "
        "do evidence tržeb jde jen to, co zákazník doplatí. Poukaz prodaný v pokladně takhle označit nejde.",
    )
    eet_program_free = fields.Boolean(related="program_id.eet_free", string="Program darovaných poukazů")

    @api.constrains("eet_free")
    def _check_eet_free_not_sold(self):
        for card in self:
            if card.eet_free and card._has_source_order():
                raise ValidationError(_(
                    "Tenhle poukaz byl prodán, nejde ho označit jako darovaný: jeho uplatnění je čerpání "
                    "zaplacené částky a eviduje se."
                ))

    def _eet_is_free(self):
        """Darovaný poukaz: nikdo ho nezaplatil, uplatnění je sleva a neeviduje se.

        Poukaz s prodejkou darovaný není nikdy, ani kdyby ho někdo označil dřív, než se prodal:
        za zaplacený poukaz se čerpání eviduje vždy.
        """
        self.ensure_one()
        return bool(self.eet_free or self.program_id.eet_free) and not self._has_source_order()
