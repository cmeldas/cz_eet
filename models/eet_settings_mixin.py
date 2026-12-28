# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import eet_soap
from .eet_trzba import ENVIRONMENTS, ENVIRONMENT_URLS


class EetSettingsMixin(models.AbstractModel):
    """Nastavení evidence tržeb pro pokladní zařízení: pokladnu (``pos.config``) nebo deník (``account.journal``).

    Model, který mixin používá, musí mít ``name`` a ``company_id`` a vracet v ``_eet_link_values``
    vazbu záznamu fronty ``eet.trzba`` na sebe.
    """

    _name = "eet.settings.mixin"
    _description = "EET – nastavení pokladního zařízení"

    eet_enabled = fields.Boolean(
        string="Evidence tržeb (EET)",
        help="Po přijetí platby odeslat datovou zprávu evidované tržby správci daně.",
    )
    eet_environment = fields.Selection(
        ENVIRONMENTS,
        string="Prostředí EET",
        default="playground",
        required=True,
        help="Playground je testovací prostředí Finanční správy: vrací fiktivní POK (končí „-ff“) "
        "a tržby neeviduje. Produkce je ostrý provoz.",
    )
    eet_overeni = fields.Boolean(
        string="Ověřovací mód",
        help="Zprávy se posílají s příznakem overeni=true: server je jen zvaliduje a nic nezaeviduje "
        "(vhodné pro zkoušku nastavení; na produkci povoleno od 1. 11. 2026).",
    )
    eet_certificate_id = fields.Many2one(
        "certificate.certificate",
        string="Pokladní certifikát",
        check_company=True,
        domain="[('scope', 'in', ['eet', 'general'])]",
        help="Certifikát z CA EET (PKCS#12 z portálu MOJE daně / DIS+). Pro playground použij "
        "testovací certifikát Finanční správy, který modul instaluje.",
    )
    eet_certificate_valid_until = fields.Datetime(related="eet_certificate_id.date_end", string="Certifikát platí do")
    eet_certificate_issuer = fields.Selection(
        [*ENVIRONMENTS, ("unknown", "Jiný vydavatel (ne CA EET)")],
        string="Certifikát vydala CA EET",
        compute="_compute_eet_certificate_issuer",
        help="Ověřeno podle certifikátů CA EET Finanční správy (produkční a playground) přibalených k modulu.",
    )
    eet_certificate_warning = fields.Char(string="Upozornění k certifikátu", compute="_compute_eet_certificate_issuer")
    eet_eic = fields.Char(
        string="EIČ poplatníka",
        size=12,
        compute="_compute_eet_eic",
        store=True,
        readonly=False,
        help="Evidenční identifikační číslo ve tvaru CZ + 8–10 číslic. Musí se shodovat "
        "s certifikátem (jeho CN), proto se z něj předvyplňuje.",
    )
    eet_id_jednotky = fields.Integer(
        string="Evidenční jednotka",
        help="Číslo evidenční jednotky přidělené v DIS+ (1–999 999 999). Prodej mimo provozovnu "
        "(trhy, akce) má vlastní jednotku druhu M – mobilní provozovna.",
    )
    eet_id_pokl = fields.Char(
        string="Označení pokladny",
        size=20,
        compute="_compute_eet_id_pokl",
        store=True,
        readonly=False,
        help="Označení pokladního zařízení (id_pokl), max. 20 znaků bez diakritiky; "
        "unikátní v rámci evidenční jednotky.",
    )
    eet_url = fields.Char(string="Adresa služby EET", compute="_compute_eet_url")

    @api.depends("eet_certificate_id.subject_common_name")
    def _compute_eet_eic(self):
        for record in self:
            common_name = (record.eet_certificate_id.subject_common_name or "").strip()
            if eet_soap.RE_EIC.match(common_name):
                record.eet_eic = common_name
            elif not record.eet_eic:
                record.eet_eic = False

    def _eet_certificate_issuer(self):
        """Prostředí CA EET, která certifikát vydala, ``unknown``, nebo ``False`` bez certifikátu."""
        self.ensure_one()
        certificate = self.eet_certificate_id.sudo()
        if not certificate:
            return False
        try:
            certificate_der = certificate._get_der_certificate_bytes(formatting=None)
        except (AttributeError, TypeError, ValueError):
            # PKCS#12 se nepodařilo načíst (špatné heslo, poškozený soubor): pem_certificate je prázdný
            certificate_der = b""
        return eet_soap.certificate_environment(certificate_der) or "unknown"

    @api.depends("eet_certificate_id.pem_certificate", "eet_environment")
    def _compute_eet_certificate_issuer(self):
        environments = dict(ENVIRONMENTS)
        for record in self:
            issuer = record._eet_certificate_issuer()
            record.eet_certificate_issuer = issuer
            if issuer == "unknown":
                record.eet_certificate_warning = _(
                    "Certifikát nevydala certifikační autorita EET, správce daně s ním podepsané zprávy odmítne."
                )
            elif issuer and issuer != record.eet_environment:
                record.eet_certificate_warning = _(
                    "Certifikát je pro %(issuer)s, nastavené je ale prostředí %(environment)s. "
                    "Správce daně zprávy odmítne.",
                    issuer=environments[issuer],
                    environment=environments[record.eet_environment],
                )
            else:
                record.eet_certificate_warning = False

    @api.depends("name")
    def _compute_eet_id_pokl(self):
        for record in self:
            if not record.eet_id_pokl:
                record.eet_id_pokl = eet_soap.sanitize_identifier(record.name, 20) or False

    @api.depends("eet_environment")
    def _compute_eet_url(self):
        for record in self:
            record.eet_url = ENVIRONMENT_URLS.get(record.eet_environment, False)

    @api.constrains("eet_enabled", "eet_certificate_id", "eet_environment", "eet_overeni", "eet_eic", "eet_id_jednotky", "eet_id_pokl")
    def _check_eet_settings(self):
        environments = dict(ENVIRONMENTS)
        neutralized = self.env["eet.trzba"]._is_neutralized_database()
        for record in self.filtered("eet_enabled"):
            if not record.eet_certificate_id:
                raise ValidationError(_("EET (%s): chybí pokladní certifikát.", record.name))
            if not eet_soap.RE_EIC.match(record.eet_eic or ""):
                raise ValidationError(_("EET (%s): EIČ musí mít tvar CZ + 8 až 10 číslic.", record.name))
            if not 1 <= (record.eet_id_jednotky or 0) <= 999_999_999:
                raise ValidationError(_("EET (%s): evidenční jednotka musí být číslo 1–999 999 999.", record.name))
            if not eet_soap.RE_ID_POKL.match(record.eet_id_pokl or ""):
                raise ValidationError(
                    _("EET (%s): označení pokladny smí mít 1–20 znaků a–z, A–Z, 0–9 . , : ; / # - _ mezera.", record.name)
                )
            # Neznámého vydavatele jen varujeme (nová SubCA CA EET, kterou modul ještě nezná),
            # jasný nesoulad produkce a playgroundu správce daně vždy odmítne.
            issuer = record._eet_certificate_issuer()
            if issuer in environments and issuer != record.eet_environment:
                raise ValidationError(_(
                    "EET (%(name)s): certifikát je pro %(issuer)s, nastavené je prostředí %(environment)s. "
                    "Vyber certifikát pro toto prostředí nebo prostředí změň.",
                    name=record.name, issuer=environments[issuer], environment=environments[record.eet_environment],
                ))
            if neutralized and record.eet_environment == "production" and not record.eet_overeni:
                raise ValidationError(_(
                    "EET (%s): tohle je neutralizovaná kopie databáze, do produkce smí posílat jen v ověřovacím módu. "
                    "Pro zkoušky použij playground.", record.name,
                ))

    def _eet_link_values(self):
        """Vazba záznamu fronty na pokladní zařízení, např. ``{"config_id": id}``."""
        raise NotImplementedError()

    def _eet_trzba_values(self):
        """Snímek nastavení pro nový záznam fronty (prostředí a mód se mohou později změnit)."""
        self.ensure_one()
        return {
            **self._eet_link_values(),
            "company_id": self.company_id.id,
            "environment": self.eet_environment,
            "overeni": self.eet_overeni,
            "eic_popl": self.eet_eic,
            "id_jednotky": self.eet_id_jednotky,
            "id_pokl": self.eet_id_pokl,
        }

    def action_eet_test_connection(self):
        """Pošle zkušební tržbu 0,00 Kč v ověřovacím módu a ukáže výsledek.

        Nic se neeviduje ani na produkci (overeni=true). Záznam zůstane v seznamu tržeb
        jako protokol se stavem „Ověřeno“ nebo „Chyba“; nepovedená zkouška se sama neopakuje
        (``is_test``), ani když server jen neodpověděl.
        """
        self.ensure_one()
        if not self.eet_certificate_id:
            raise UserError(_("Nejdřív vyber pokladní certifikát."))
        now = fields.Datetime.now()
        trzba = self.env["eet.trzba"].create({
            **self._eet_trzba_values(),
            "is_test": True,
            "overeni": True,
            "porad_cis": eet_soap.sanitize_identifier("TEST-" + now.strftime("%Y%m%d-%H%M%S"), 25),
            "dat_trzby": now,
            "celk_trzba": 0.0,
        })
        trzba._send()
        if trzba.state == "verified":
            message = _("Spojení funguje (%s). Server zprávu přijal v ověřovacím módu.", dict(ENVIRONMENTS)[self.eet_environment])
            if trzba.warnings:
                message += "\n" + _("Varování: %s", trzba.warnings)
            notification_type = "success" if not trzba.warnings else "warning"
        else:
            message = _("Test selhal: %s", trzba.error_text or trzba.state)
            notification_type = "danger"
        if self.eet_certificate_warning:
            message += "\n" + self.eet_certificate_warning
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Test EET"), "message": message, "type": notification_type, "sticky": True},
        }
