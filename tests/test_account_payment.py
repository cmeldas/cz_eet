# -*- coding: utf-8 -*-
from pathlib import Path
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import BinaryBytes

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.cz_eet.models import eet_soap
from odoo.addons.cz_eet.tests.test_pos_order import POK, POST_TARGET, RESPONSE_POK, FakeServer

PLAYGROUND_P12 = Path(eet_soap.__file__).resolve().parents[1] / "static" / "playground" / "CA_EET-Playground-CZ8551015704.p12"


@tagged("post_install", "-at_install")
class TestEetAccountPayment(AccountTestInvoicingCommon):
    """Evidence tržeb z plateb zákazníků na deníku hotovosti (úhrada faktury hotově)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.certificate = cls.env["certificate.certificate"].create({
            "name": "EET Playground test",
            "scope": "eet",
            "company_id": cls.company.id,
            "content": BinaryBytes(PLAYGROUND_P12.read_bytes()),
            "pkcs12_password": "aaaa1111",
        })
        cls.cash_journal = cls.company_data["default_journal_cash"]
        cls.cash_journal.write({
            "eet_enabled": True,
            "eet_environment": "playground",
            "eet_certificate_id": cls.certificate.id,
            "eet_id_jednotky": 21,
            "eet_id_pokl": "FAKTURY-1",
        })
        cls.bank_journal = cls.company_data["default_journal_bank"]

    def _payment(self, amount=100.0, payment_type="inbound", partner_type="customer", journal=None):
        return self.env["account.payment"].create({
            "amount": amount,
            "payment_type": payment_type,
            "partner_type": partner_type,
            "partner_id": self.partner_a.id,
            "journal_id": (journal or self.cash_journal).id,
        })

    def _run_postcommit(self):
        """Odeslání po commitu (v testech se necommituje, spustí se ručně).

        V testovacím režimu registru je kurzor otevřený po commitu jen nadstavba testovacího
        kurzoru, takže vidí data testu a nic se doopravdy necommituje.
        """
        with self.registry_test_mode():
            self.env.flush_all()
            self.env.cr.postcommit.run()
        self.env.invalidate_all()

    def test_inbound_payment_is_recorded(self):
        payment = self._payment(100.0)
        self.assertFalse(payment.eet_trzba_ids, "koncept se neeviduje")
        server = FakeServer(RESPONSE_POK)
        with patch(POST_TARGET, server):
            payment.action_post()
            trzba = payment.eet_trzba_ids
            self.assertEqual(trzba.state, "to_send", "uvnitř transakce se neodesílá")
            self._run_postcommit()
        self.assertEqual(len(server.requests), 1)
        self.assertEqual(trzba.journal_id, self.cash_journal)
        self.assertFalse(trzba.config_id)
        self.assertEqual(trzba.celk_trzba, 100.0)
        self.assertEqual(trzba.id_pokl, "FAKTURY-1")
        self.assertEqual(trzba.porad_cis, eet_soap.sanitize_identifier(payment.name, 25))
        self.assertEqual((payment.eet_state, payment.eet_pok), ("sent", POK))
        self.assertIn(f"{payment.name} (", trzba.display_name)

    def test_invoice_paid_in_cash(self):
        """Úhrada faktury průvodcem Zaplatit na deníku hotovosti."""
        invoice = self.init_invoice("out_invoice", amounts=[250.0], post=True)
        with patch(POST_TARGET, FakeServer(RESPONSE_POK)):
            payments = self.env["account.payment.register"].with_context(
                active_model="account.move", active_ids=invoice.ids,
            ).create({"journal_id": self.cash_journal.id})._create_payments()
            self._run_postcommit()
        self.assertEqual(payments.eet_trzba_ids.celk_trzba, invoice.amount_total)
        self.assertEqual(payments.eet_state, "sent")

    def test_refund_to_customer_is_negative(self):
        with patch(POST_TARGET, FakeServer(RESPONSE_POK)):
            payment = self._payment(30.0, payment_type="outbound")
            payment.action_post()
            self._run_postcommit()
        self.assertEqual(payment.eet_trzba_ids.celk_trzba, -30.0)

    def test_draft_and_cancel_send_storno(self):
        """Vrácení do konceptu pošle storno, nové potvrzení novou tržbu, zrušení konceptu už nic."""
        payment = self._payment(100.0)
        with patch(POST_TARGET, FakeServer(RESPONSE_POK, RESPONSE_POK, RESPONSE_POK, RESPONSE_POK)):
            payment.action_post()
            payment.action_draft()
            payment.amount = 120.0
            payment.action_post()
            payment.action_draft()
            payment.action_cancel()
            self._run_postcommit()
        trzby = payment.eet_trzba_ids.sorted("id")
        self.assertEqual(trzby.mapped("celk_trzba"), [100.0, -100.0, 120.0, -120.0])
        name = eet_soap.sanitize_identifier(payment.name, 23)
        self.assertEqual(trzby.mapped("porad_cis")[1:], [f"{name}-2", f"{name}-3", f"{name}-4"])
        self.assertEqual(set(trzby.mapped("state")), {"sent"})
        # Platba je vyrovnaná na nulu, další vrácení do konceptu už nic nepošle.
        payment.action_draft()
        self.assertEqual(len(payment.eet_trzba_ids), 4)

    def test_not_recorded(self):
        """Dodavatel, deník bez evidence, platba z uzávěrky pokladny."""
        supplier = self._payment(50.0, payment_type="outbound", partner_type="supplier")
        bank = self._payment(50.0, journal=self.bank_journal)
        pos_method = self.env["pos.payment.method"].sudo().create({"name": "Hotovost pokladna", "type": "cash", "journal_id": self.cash_journal.id})
        from_pos = self._payment(50.0)
        from_pos.pos_payment_method_id = pos_method
        with patch(POST_TARGET, FakeServer()):
            (supplier | bank | from_pos).action_post()
        self.assertFalse((supplier | bank | from_pos).eet_trzba_ids)

    def test_send_button_records_older_payment(self):
        """Platba potvrzená před zapnutím evidence jde doevidovat tlačítkem."""
        self.cash_journal.eet_enabled = False
        payment = self._payment(80.0)
        payment.action_post()
        self.cash_journal.eet_enabled = True
        with patch(POST_TARGET, FakeServer(RESPONSE_POK)):
            payment.action_eet_send()
        self.assertEqual((payment.eet_trzba_ids.celk_trzba, payment.eet_state), (80.0, "sent"))

    def test_journal_settings(self):
        with self.assertRaises(ValidationError):
            self.company_data["default_journal_sale"].write({
                "eet_enabled": True,
                "eet_certificate_id": self.certificate.id,
                "eet_id_jednotky": 21,
                "eet_id_pokl": "PRODEJ",
            })
        with self.assertRaises(ValidationError):
            self.cash_journal.eet_environment = "production"  # testovací certifikát FS je jen pro playground
        self.assertEqual(self.cash_journal.eet_eic, "CZ8551015704")
        self.assertEqual(self.cash_journal.eet_url, eet_soap.URL_PLAYGROUND)

    def test_connection_test_from_journal(self):
        response = (
            b'<?xml version="1.0" encoding="UTF-8"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">'
            b'<soapenv:Body><eet:Odpoved xmlns:eet="http://fs.gov.cz/eet/schema/v4"><eet:Hlavicka dat_odmit="2026-09-13T10:00:00+02:00"/>'
            b'<eet:Chyba kod="0" test="true">OK</eet:Chyba></eet:Odpoved></soapenv:Body></soapenv:Envelope>'
        )
        with patch(POST_TARGET, FakeServer(response)):
            action = self.cash_journal.action_eet_test_connection()
        self.assertEqual(action["params"]["type"], "success")
        trzba = self.env["eet.trzba"].search([("journal_id", "=", self.cash_journal.id)], limit=1)
        self.assertEqual((trzba.state, trzba.overeni, trzba.celk_trzba), ("verified", True, 0.0))

    def test_payment_receipt_shows_pok(self):
        with patch(POST_TARGET, FakeServer(RESPONSE_POK)):
            payment = self._payment(100.0)
            payment.action_post()
            self._run_postcommit()
        html = self.env["ir.actions.report"]._render_qweb_html("account.action_report_payment_receipt", payment.ids)[0].decode()
        self.assertIn(POK, html)
        self.assertIn("FAKTURY-1", html)
        self.assertIn("TESTOVACÍ REŽIM", html)
