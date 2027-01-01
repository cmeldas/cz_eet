# -*- coding: utf-8 -*-
import logging
from collections import defaultdict
from datetime import timedelta

import requests
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.modules import module as odoo_module
from odoo.tools import SQL, format_date

from . import eet_soap

_logger = logging.getLogger(__name__)

ENVIRONMENTS = [
    ("playground", "Playground (testovací prostředí)"),
    ("production", "Produkce (ostrý provoz)"),
]

STATES = [
    ("to_send", "Čeká na odeslání"),
    ("sent", "Zaevidováno (POK)"),
    ("verified", "Ověřeno (ověřovací mód, bez evidence)"),
    ("error", "Chyba"),
    ("replaced", "Nahrazeno opravou"),
]

SIGNATURE_STATES = [
    ("not_checked", "Nekontrolováno"),
    ("valid", "Platný"),
    ("invalid", "Neplatný"),
    ("missing", "Chybí"),
]

ENVIRONMENT_URLS = {
    "playground": eet_soap.URL_PLAYGROUND,
    "production": eet_soap.URL_PRODUCTION,
}

ACTIVITY_CERTIFICATE = "cz_eet.mail_activity_type_eet_certificate"
ACTIVITY_PROBLEM = "cz_eet.mail_activity_type_eet_problem"
ACTIVITY_SIGNATURE = "cz_eet.mail_activity_type_eet_signature"
CERTIFICATE_WARNING_DAYS = 30
DEFAULT_ALERT_HOURS = 12


class EetTrzba(models.Model):
    """Fronta a protokol datových zpráv evidovaných tržeb (EET 2.0).

    Jeden záznam = jedna tržba z pokladny (``config_id``) nebo z deníku účetnictví (``journal_id``).
    Opakované zaslání (výpadek, dočasná chyba ``-1``) mění jen ``uuid_zpravy``, ``dat_odesl``
    a ``prvni_zaslani``; údaje tržby zůstávají, takže server pozná tutéž tržbu. Zamítnutou tržbu
    nahradí oprava (``action_correct``) s aktuálním nastavením, původní zůstane jako „Nahrazeno“.
    """

    _name = "eet.trzba"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "EET – evidovaná tržba"
    _order = "id desc"
    _rec_name = "porad_cis"

    company_id = fields.Many2one(
        "res.company", string="Firma", required=True, default=lambda self: self.env.company, index=True
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    config_id = fields.Many2one("pos.config", string="Pokladna", ondelete="restrict", index="btree_not_null")
    journal_id = fields.Many2one("account.journal", string="Deník", ondelete="restrict", index="btree_not_null")
    pos_order_id = fields.Many2one("pos.order", string="Objednávka", ondelete="set null", index=True)
    payment_id = fields.Many2one("account.payment", string="Platba", ondelete="set null", index="btree_not_null")
    correction_of_id = fields.Many2one(
        "eet.trzba", string="Oprava tržby", readonly=True, index="btree_not_null",
        help="Zamítnutá tržba, kterou tahle nahradila s opraveným nastavením.",
    )
    correction_ids = fields.One2many("eet.trzba", "correction_of_id", string="Opravy")
    is_test = fields.Boolean(
        string="Zkouška spojení", readonly=True, copy=False,
        help="Zkušební zpráva 0,00 Kč z tlačítka Otestovat spojení. Je jednorázová: když se nepovede, "
        "skončí ve stavu Chyba a sama se znovu neodesílá.",
    )

    environment = fields.Selection(ENVIRONMENTS, string="Prostředí", required=True, readonly=True)
    overeni = fields.Boolean(string="Ověřovací mód", readonly=True)
    eic_popl = fields.Char(string="EIČ poplatníka", required=True, readonly=True)
    id_jednotky = fields.Integer(string="Evidenční jednotka", required=True, readonly=True)
    id_pokl = fields.Char(string="Označení pokladny", required=True, readonly=True)
    porad_cis = fields.Char(string="Pořadové číslo tržby", required=True, readonly=True, index=True)
    dat_trzby = fields.Datetime(string="Datum a čas tržby", required=True, readonly=True)
    celk_trzba = fields.Monetary(string="Celková částka", required=True, readonly=True, currency_field="currency_id")
    urceno_cerp_zuct = fields.Monetary(
        string="Určeno k čerpání", readonly=True, currency_field="currency_id",
        help="Prodej dárkového poukazu nebo dobití e-peněženky (urceno_cerp_zuct); je součástí celkové částky.",
    )
    cerp_zuct = fields.Monetary(
        string="Čerpání", readonly=True, currency_field="currency_id",
        help="Placeno dárkovým poukazem nebo z e-peněženky (cerp_zuct); je součástí celkové částky.",
    )

    state = fields.Selection(STATES, string="Stav", default="to_send", required=True, index=True, copy=False)
    pok = fields.Char(string="POK", readonly=True, copy=False, help="Potvrzovací kód přidělený správcem daně.")
    test = fields.Boolean(string="Odpověď z neprodukčního prostředí", readonly=True, copy=False)
    uuid_zpravy = fields.Char(string="UUID poslední zprávy", readonly=True, copy=False)
    attempts = fields.Integer(string="Počet pokusů", default=0, readonly=True, copy=False)
    dat_odesl = fields.Datetime(string="Poslední odeslání", readonly=True, copy=False)
    dat_prij = fields.Datetime(string="Přijetí správcem daně", readonly=True, copy=False)
    response_code = fields.Char(string="Kód odpovědi", readonly=True, copy=False, help="Kód chyby ze zprávy Chyba; 0 = ověřovací mód proběhl bez formálních chyb.")
    error_text = fields.Char(string="Poslední chyba", readonly=True, copy=False)
    warnings = fields.Text(string="Varování", readonly=True, copy=False)
    transaction_id = fields.Char(string="X-Global-Transaction-Id", readonly=True, copy=False)
    request_xml = fields.Text(string="Poslední odeslaná zpráva", readonly=True, copy=False)
    response_xml = fields.Text(string="Poslední odpověď", readonly=True, copy=False)
    response_signature = fields.Selection(
        SIGNATURE_STATES, string="Podpis odpovědi", default="not_checked", required=True, readonly=True, copy=False,
        help="Elektronický podpis potvrzení správce daně (certifikát GFŘ od I.CA). Kontroluje se jen u odpovědí "
        "s POK a jen se zapnutou kontrolou v nastavení; chybové odpovědi a ověřovací mód podepsané nejsou.",
    )
    response_signature_note = fields.Char(string="Kontrola podpisu", readonly=True, copy=False)

    @api.depends("porad_cis", "config_id.name", "journal_id.name")
    def _compute_display_name(self):
        for trzba in self:
            trzba.display_name = f"{trzba.porad_cis} ({trzba._settings().name})"

    @api.constrains("config_id", "journal_id")
    def _check_source(self):
        for trzba in self:
            if bool(trzba.config_id) == bool(trzba.journal_id):
                raise ValidationError(_("Tržba EET patří buď pokladně, nebo deníku účetnictví (%s).", trzba.porad_cis))

    @api.model_create_multi
    def create(self, vals_list):
        # Fronta je velká a nepotřebuje sledující ani zprávu „vytvořeno“; chatter slouží
        # jen pro aktivity a poznámky k opravám.
        return super(EetTrzba, self.with_context(mail_create_nosubscribe=True, mail_create_nolog=True)).create(vals_list)

    def _settings(self):
        """Pokladní zařízení, z něhož tržba je: ``pos.config`` nebo ``account.journal``."""
        self.ensure_one()
        return self.config_id or self.journal_id

    # ------------------------------------------------------------------
    # Sestavení zprávy
    # ------------------------------------------------------------------

    def _get_url(self):
        self.ensure_one()
        return ENVIRONMENT_URLS[self.environment]

    def _get_timeout(self):
        # Odoo 20: get_param() nahradily typové gettery; neplatná hodnota vrací výchozí.
        value = self.env["ir.config_parameter"].sudo().get_float("cz_eet.timeout", eet_soap.DEFAULT_TIMEOUT)
        return max(value, 2.0)

    @api.model
    def _is_neutralized_database(self):
        """Kopie databáze po ``odoo neutralize`` (nebo staging na odoo.sh)."""
        return self.env["ir.config_parameter"].sudo().get_bool("database.is_neutralized")

    def _was_sent_before(self):
        """Odešla už tahle tržba (nebo tržba, kterou opravuje)? Pak ``prvni_zaslani="false"``."""
        self.ensure_one()
        trzba = self
        while trzba:
            if trzba.attempts:
                return True
            trzba = trzba.correction_of_id
        return False

    def _prepare_message_values(self, uuid_zpravy, first_attempt, sent_at):
        self.ensure_one()
        values = {
            "uuid_zpravy": uuid_zpravy,
            "dat_odesl": eet_soap.format_datetime(sent_at),
            "prvni_zaslani": first_attempt,
            "overeni": self.overeni,
            "eic_popl": self.eic_popl,
            "id_jednotky": self.id_jednotky,
            "id_pokl": self.id_pokl,
            "porad_cis": self.porad_cis,
            "dat_trzby": eet_soap.format_datetime(self.dat_trzby),
            "celk_trzba": eet_soap.format_amount(self.celk_trzba),
        }
        # Nerelevantní položky se do zprávy neuvádějí vůbec, ani s nulou (metodika FS, kap. 1).
        for key in ("urceno_cerp_zuct", "cerp_zuct"):
            if not self.currency_id.is_zero(self[key]):
                values[key] = eet_soap.format_amount(self[key])
        return values

    def _build_envelope(self, uuid_zpravy, first_attempt, sent_at):
        """Podepsaná obálka; při chybě konfigurace nebo XSD vyhodí UserError."""
        self.ensure_one()
        settings = self._settings()
        certificate = settings.eet_certificate_id.sudo()
        if not certificate:
            raise UserError(_("%s nemá nastavený pokladní certifikát EET.", settings.display_name))
        if self.environment == "production" and not self.overeni and self._is_neutralized_database():
            raise UserError(_(
                "Neutralizovaná kopie databáze neposílá ostré tržby do produkce. "
                "Pro zkoušky použij playground nebo ověřovací mód."
            ))
        errors = eet_soap.identifier_errors(self.id_pokl, self.porad_cis)
        if errors:
            raise UserError(_("Neplatné označení: %s", "; ".join(errors)))
        trzba = eet_soap.build_trzba(self._prepare_message_values(uuid_zpravy, first_attempt, sent_at))
        errors = eet_soap.xsd_errors(trzba)
        if errors:
            raise UserError(_("Zpráva neodpovídá XSD: %s", "; ".join(errors)))

        def sign(data):
            return certificate._sign(data, hashing_algorithm="sha256", formatting=None)

        try:
            envelope = eet_soap.build_signed_envelope(
                trzba, certificate._get_der_certificate_bytes(formatting=None), sign
            )
        except ValueError as error:
            raise UserError(str(error)) from error
        if len(envelope) > eet_soap.MAX_MESSAGE_BYTES:
            raise UserError(_("Zpráva je příliš velká (%s B, limit 12 kB).", len(envelope)))
        return envelope

    # ------------------------------------------------------------------
    # Odesílání
    # ------------------------------------------------------------------

    def _lock(self, skip_locked=False):
        """Zamkne záznamy ve stavu „čeká na odeslání" proti souběžnému odeslání.

        Pokladna volá odeslání hned po synchronizaci objednávky a zároveň může běžet cron;
        ``skip_locked`` (cron) zamčené záznamy přeskočí, pokladna na zámek počká a po jeho
        uvolnění vidí už čerstvý stav.
        """
        if not self:
            return self
        self.flush_recordset(["state"])
        rows = self.env.execute_query(SQL(
            "SELECT id FROM eet_trzba WHERE id IN %s AND state = 'to_send' FOR UPDATE%s",
            tuple(self.ids),
            SQL(" SKIP LOCKED") if skip_locked else SQL(),
        ))
        ids = [row[0] for row in rows]
        locked = self.browse(ids)
        locked.invalidate_recordset()
        return locked

    def _send(self, skip_locked=False):
        """Odešle všechny čekající záznamy; chyby zapisuje do záznamů, nevyhazuje."""
        for trzba in self._lock(skip_locked=skip_locked):
            trzba._send_one()
        return True

    def _send_after_commit(self):
        """Odeslat hned po uložení dokladu (platby v účetnictví), ne uvnitř jeho transakce.

        Kdyby se transakce potvrzení platby vrátila, správce daně by měl tržbu, ke které v Odoo
        nic není. Proto se odesílá až po commitu (POK je vidět po obnovení formuláře) a cron
        za minutu je záloha pro případ, že odeslání po commitu neproběhne.
        """
        ids = self.ids
        registry, uid, context = self.env.registry, self.env.uid, dict(self.env.context)

        @self.env.cr.postcommit.add
        def send():
            try:
                with registry.cursor() as cr:
                    api.Environment(cr, uid, context)["eet.trzba"].browse(ids).exists()._send()
            except Exception:  # noqa: BLE001 – odeslání dožene cron
                _logger.exception("cz_eet: odeslání tržeb %s po uložení dokladu selhalo", ids)

        cron = self.env.ref("cz_eet.ir_cron_eet_send_pending", raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger(fields.Datetime.now() + timedelta(minutes=1))

    def _send_one(self):
        self.ensure_one()
        result = self._send_message()
        if self.is_test and self.state == "to_send":
            # Skutečná tržba po výpadku čeká ve frontě a cron ji doposílá (zákon: do 48 h).
            # Zkouška spojení ne: jinak by se po nepovedeném testu posílala každých 5 minut
            # pořád, i s vypnutou evidencí.
            self.state = "error"
        return result

    def _send_message(self):
        """Jeden pokus o odeslání; výsledek zapíše do záznamu."""
        self.ensure_one()
        first_attempt = not self._was_sent_before()
        uuid_zpravy = eet_soap.new_uuid()
        sent_at = fields.Datetime.now()
        try:
            envelope = self._build_envelope(uuid_zpravy, first_attempt, sent_at)
        except UserError as error:
            # Nic neodešlo, takže se to nepočítá jako pokus: první skutečné odeslání musí mít
            # prvni_zaslani="true".
            self.write({"state": "error", "error_text": str(error)})
            _logger.warning("cz_eet: tržba %s nejde sestavit: %s", self.display_name, error)
            return False

        self.write({
            "uuid_zpravy": uuid_zpravy,
            "dat_odesl": sent_at,
            "attempts": self.attempts + 1,
            "request_xml": envelope.decode("utf-8"),
            "response_xml": False,
            "transaction_id": False,
        })
        try:
            response = eet_soap.post_envelope(self._get_url(), envelope, self._get_timeout())
        except requests.RequestException as error:
            self.write({"error_text": _("Spojení se nezdařilo: %s", " ".join(str(error).split())[:500])})
            _logger.info("cz_eet: tržba %s neodeslána (síť): %s", self.display_name, error)
            return False

        self.write({
            "response_xml": response.text,
            "transaction_id": response.headers.get("X-Global-Transaction-Id"),
        })
        try:
            parsed = eet_soap.parse_response(response.content)
        except (ValueError, SyntaxError) as error:
            temporary = response.status_code >= 500
            self.write({
                "state": "to_send" if temporary else "error",
                "error_text": _("Nesrozumitelná odpověď (HTTP %s): %s", response.status_code, error),
            })
            return False
        if parsed["pok"]:
            self._check_response_signature(response.content, parsed)
        return self._apply_response(parsed, response.status_code)

    def _check_response_signature(self, content, parsed):
        """Volitelná kontrola podpisu potvrzení; POK nezahazuje, při chybě jen upozorní."""
        self.ensure_one()
        if not self.company_id.eet_check_response_signature:
            return
        state, note = eet_soap.verify_response(content, self.environment, parsed["dat_prij"])
        self.write({"response_signature": state, "response_signature_note": note})
        if state != "valid":
            _logger.warning("cz_eet: tržba %s, podpis odpovědi %s: %s", self.display_name, state, note)
            self._notify_signature_problem()

    def _apply_response(self, parsed, status_code):
        self.ensure_one()
        warnings = "\n".join(f"{code}: {text}" for code, text in parsed["varovani"]) or False
        if parsed["fault"]:
            # SOAP Fault: server zprávu vůbec nezpracoval. 5xx bereme jako dočasné.
            self.write({
                "state": "to_send" if status_code >= 500 else "error",
                "error_text": _("SOAP Fault (HTTP %s): %s", status_code, parsed["fault"][:400]),
            })
            return False
        if parsed["pok"]:
            self.write({
                "state": "sent",
                "pok": parsed["pok"],
                "test": parsed["test"],
                "dat_prij": parsed["dat_prij"],
                "response_code": False,
                "error_text": False,
                "warnings": warnings,
            })
            return True
        code = parsed["kod"]
        values = {
            "response_code": code,
            "test": parsed["test"],
            "warnings": warnings,
            "error_text": f"{code}: {parsed['chyba']}" if parsed["chyba"] else code,
        }
        if code == "0":
            values.update({"state": "verified", "dat_prij": parsed["dat_odmit"] or parsed["dat_prij"], "error_text": False})
            self.write(values)
            return True
        values["state"] = "to_send" if code == "-1" else "error"
        self.write(values)
        _logger.warning("cz_eet: tržba %s odmítnuta, kód %s: %s", self.display_name, code, parsed["chyba"])
        return False

    # ------------------------------------------------------------------
    # Akce a cron
    # ------------------------------------------------------------------

    def action_send(self):
        """Tlačítko „Odeslat" – čekající záznamy odešle, chybové vrátí do fronty a odešle."""
        self.filtered(lambda t: t.state == "error").write({"state": "to_send", "error_text": False})
        return self._send()

    def action_correct(self):
        """Zamítnutou tržbu nahradí novou s aktuálním nastavením pokladny nebo deníku a odešle ji.

        Údaje tržby (číslo, datum, částky) zůstávají, z nastavení se vezme znovu prostředí,
        ověřovací mód, EIČ, evidenční jednotka a označení pokladny. Původní záznam zůstane
        se svou zprávou a chybou ve stavu „Nahrazeno opravou“.
        """
        corrections = self.browse()
        for trzba in self:
            if trzba.state != "error":
                raise UserError(_("Opravit jde jen tržbu ve stavu Chyba (%s).", trzba.display_name))
            correction = trzba.copy({**trzba._settings()._eet_trzba_values(), "correction_of_id": trzba.id})
            trzba.write({"state": "replaced"})
            trzba.message_post(body=_("Nahrazeno opravou s aktuálním nastavením: %s", correction.display_name))
            corrections |= correction
        corrections._send()
        if len(corrections) == 1:
            return {
                "type": "ir.actions.act_window",
                "res_model": "eet.trzba",
                "res_id": corrections.id,
                "view_mode": "form",
            }
        return {
            "type": "ir.actions.act_window",
            "name": _("Opravené tržby"),
            "res_model": "eet.trzba",
            "view_mode": "list,form",
            "domain": [("id", "in", corrections.ids)],
        }

    def action_view_correction(self):
        """Tlačítko „Oprava“ na nahrazené tržbě: otevře tržbu, která ji nahradila."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "eet.trzba",
            "res_id": self.correction_ids[:1].id,
            "view_mode": "form",
        }

    @api.model
    def _cron_send_pending(self, limit=200):
        pending = self.search([("state", "=", "to_send")], order="id", limit=limit)
        # V testech se commitovat nesmí (stejný vzor jako fronta e-mailů v modulu mail).
        auto_commit = not odoo_module.current_test
        for trzba in pending:
            # Zámek i odeslání po jednom: commit uvolní zámky, a tak každý záznam
            # potřebuje svůj vlastní (souběh s odesláním z pokladny řeší SKIP LOCKED).
            try:
                with self.env.cr.savepoint():
                    if trzba._lock(skip_locked=True):
                        trzba._send_one()
            except Exception:  # noqa: BLE001 – jedna vadná tržba nesmí zastavit ostatní
                _logger.exception("cz_eet: odeslání tržby %s selhalo", trzba.display_name)
                continue
            if auto_commit:
                self.env.cr.commit()
        return True

    # ------------------------------------------------------------------
    # Upozornění (aktivity pro odpovědnou osobu)
    # ------------------------------------------------------------------

    @api.model
    def _eet_responsible_user(self, company):
        return (
            company.eet_responsible_user_id
            or self.env.ref("base.user_admin", raise_if_not_found=False)
            or self.env.user
        )

    @api.model
    def _cron_check(self):
        """Hodinová kontrola: končící certifikáty a tržby, které se nedaří zaevidovat."""
        self._check_certificates()
        self._check_queue()
        return True

    @api.model
    def _check_certificates(self):
        """Aktivita na certifikátu 30 dní před koncem platnosti, pokud ho používá zapnutá evidence."""
        activity_type = self.env.ref(ACTIVITY_CERTIFICATE)
        limit = fields.Datetime.now() + timedelta(days=CERTIFICATE_WARNING_DAYS)
        usage = defaultdict(list)
        for model in ("pos.config", "account.journal"):
            sources = self.env[model].sudo().search([("eet_enabled", "=", True), ("eet_certificate_id", "!=", False)])
            for source in sources:
                usage[source.eet_certificate_id].append(source.name)
        expiring = {
            certificate: names
            for certificate, names in usage.items()
            if certificate.date_end and certificate.date_end <= limit
        }
        # Vyměněný nebo už nepoužívaný certifikát: upozornění je vyřízené.
        open_activities = self.env["mail.activity"].sudo().search([
            ("activity_type_id", "=", activity_type.id), ("res_model", "=", "certificate.certificate"),
        ])
        expiring_ids = {certificate.id for certificate in expiring}
        open_activities.filtered(lambda activity: activity.res_id not in expiring_ids).action_feedback(
            feedback=_("Certifikát už evidence tržeb nepoužívá.")
        )
        for certificate, names in expiring.items():
            if certificate.activity_ids.filtered(lambda activity: activity.activity_type_id == activity_type):
                continue
            valid_until = format_date(self.env, certificate.date_end)
            certificate.activity_schedule(
                ACTIVITY_CERTIFICATE,
                date_deadline=max(fields.Date.context_today(self), certificate.date_end.date()),
                summary=_("Obnovit pokladní certifikát EET (platí do %s)", valid_until),
                note=Markup("<p>%s</p><p>%s</p>") % (
                    _("Pokladní certifikát %(name)s (EIČ %(eic)s) platí do %(date)s. Používá ho: %(sources)s.",
                      name=certificate.name, eic=certificate.subject_common_name or "?", date=valid_until,
                      sources=", ".join(sorted(names))),
                    _("Nový certifikát vygeneruj v DIS+ (MOJE daně → Evidence tržeb), nahraj ho do Odoo "
                      "a vyber ho u pokladen a deníků výše. Do té doby se tržby evidují starým."),
                ),
                user_id=self._eet_responsible_user(certificate.company_id or self.env.company).id,
            )

    def _problem_domain(self):
        hours = self.env["ir.config_parameter"].sudo().get_int("cz_eet.alert_hours", DEFAULT_ALERT_HOURS)
        waiting_since = fields.Datetime.now() - timedelta(hours=max(hours, 1))
        # Jen skutečné tržby v ostrém prostředí; zkušební zprávy z testu spojení nemají doklad.
        return [
            ("environment", "=", "production"),
            "|", ("pos_order_id", "!=", False), ("payment_id", "!=", False),
            "|", ("state", "=", "error"), "&", ("state", "=", "to_send"), ("create_date", "<", waiting_since),
        ]

    @api.model
    def _check_queue(self):
        """Jedna aktivita na pokladnu nebo deník s tržbami v chybě nebo dlouho neodeslanými.

        Aktivita visí na nejstarší problémové tržbě a sama se uzavře, když ta tržba projde
        (další problémy pak dostanou novou). Zákon dává na doposlání nejvýš 48 hodin.
        """
        activity_type = self.env.ref(ACTIVITY_PROBLEM)
        problems = self.sudo().search(self._problem_domain(), order="id")
        open_activities = self.env["mail.activity"].sudo().search([
            ("activity_type_id", "=", activity_type.id), ("res_model", "=", self._name),
        ])
        open_activities.filtered(lambda activity: activity.res_id not in problems.ids).action_feedback(
            feedback=_("Vyřešeno: tržba už není v chybě ani nečeká na odeslání.")
        )
        open_by_trzba = {activity.res_id: activity for activity in open_activities.exists().filtered("active")}
        for source, trzby in problems.grouped(lambda trzba: trzba._settings()).items():
            errors = trzby.filtered(lambda trzba: trzba.state == "error")
            waiting = trzby - errors
            summary = _("EET %(source)s: %(count)s tržeb nezaevidováno", source=source.name, count=len(trzby))
            lines = []
            if errors:
                lines.append(_("V chybě: %(count)s, nejstarší %(trzba)s: %(error)s",
                               count=len(errors), trzba=errors[0].porad_cis, error=errors[0].error_text or "?"))
            if waiting:
                lines.append(_("Čeká na odeslání déle než povolené: %(count)s, nejstarší %(trzba)s: %(error)s",
                               count=len(waiting), trzba=waiting[0].porad_cis,
                               error=waiting[0].error_text or _("bez odpovědi")))
            lines.append(_("Chybu oprav v nastavení a tržby pošli tlačítkem Odeslat znovu, případně "
                           "Opravit podle nastavení. Zákon dává na doposlání nejvýš 48 hodin."))
            note = Markup("").join(Markup("<p>%s</p>") % line for line in lines)
            activity = next((open_by_trzba[trzba.id] for trzba in trzby if trzba.id in open_by_trzba), None)
            if activity:
                if activity.summary != summary or activity.note != note:
                    activity.write({"summary": summary, "note": note})
                continue
            trzby[:1].activity_schedule(
                ACTIVITY_PROBLEM,
                summary=summary,
                note=note,
                user_id=self._eet_responsible_user(trzby[:1].company_id).id,
            )

    def _notify_signature_problem(self):
        """Jedna otevřená aktivita stačí: další vadné podpisy ukáže filtr v seznamu tržeb."""
        self.ensure_one()
        activity_type = self.env.ref(ACTIVITY_SIGNATURE)
        if self.env["mail.activity"].sudo().search_count([("activity_type_id", "=", activity_type.id)], limit=1):
            return
        self.sudo().activity_schedule(
            ACTIVITY_SIGNATURE,
            summary=_("EET: nesouhlasí podpis odpovědi správce daně"),
            note=Markup("<p>%s</p><p>%s</p>") % (
                self.response_signature_note or "",
                _("POK je uložený, tržba je zaevidovaná. Zkontroluj odpověď a případné další tržby "
                  "(filtr Podpis odpovědi nesouhlasí); pokud se to opakuje, ozvi se podpoře FS."),
            ),
            user_id=self._eet_responsible_user(self.company_id).id,
        )
