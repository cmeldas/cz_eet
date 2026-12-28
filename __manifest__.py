# -*- coding: utf-8 -*-
{
    "name": "EET 2.0 pro pokladnu (CZ)",
    "summary": "Elektronická evidence tržeb 2.0 (od 1. 1. 2027) pro Odoo Pokladnu i platby v účetnictví: podepsané SOAP zprávy, POK na účtence, fronta pro offline",
    "description": """
EET 2.0 pro pokladnu (CZ)
=========================

Evidence tržeb podle zákona o evidenci tržeb ve znění platném od 1. 1. 2027
(EET 2.0, rozhraní Finanční správy v4.1). Po zaplacení objednávky v pokladně
nebo po potvrzení platby zákazníka v účetnictví modul sestaví datovou zprávu
``<Trzba>``, podepíše ji pokladním certifikátem (WS-Security, Exclusive C14N,
RSA-SHA256), odešle na společné technické zařízení správce daně a uloží potvrzovací
kód (POK). POK, EIČ a označení pokladny se tisknou na účtenku a doklad o platbě.

* Nastavení je **na pokladně** (``pos.config``) a **na deníku** hotovosti nebo banky
  (``account.journal``): zapnutí evidence, prostředí (Playground / Produkce), ověřovací
  mód, pokladní certifikát, EIČ, evidenční jednotka, označení pokladny.
* Platby v účetnictví: potvrzení platby zákazníka eviduje její částku, vrácení do
  konceptu nebo zrušení pošle storno. Platby z uzávěrky pokladny eviduje pokladna.
* Tržby čekají ve frontě ``eet.trzba``; při výpadku spojení je odešle cron
  (zákon: bezodkladně po obnovení, nejpozději do 48 h). Opakované zaslání má nové
  UUID zprávy a ``prvni_zaslani="false"``. Zamítnutou tržbu nahradí oprava
  s aktuálním nastavením.
* Storno/refundace se eviduje jako tržba se zápornou částkou.
* Dárkové poukazy a e-peněženka (pos_loyalty): prodej jako ``urceno_cerp_zuct``,
  placení poukazem jako ``cerp_zuct``, obojí i v celkové částce tržby. Darované
  poukazy (program nebo poukaz označený „bez úhrady“) jsou sleva a neevidují se.
* Certifikát pro jiné prostředí, než je nastavené, nejde použít; neutralizovaná kopie
  databáze evidenci vypne a do produkce posílá jen v ověřovacím módu.
* Upozornění odpovědné osobě (aktivity): certifikát končí do 30 dní, tržby v chybě
  nebo dlouho neodeslané, nesouhlasí podpis odpovědi (volitelná kontrola podpisu GFŘ).
* Údaje EET na účtence doplňuje dědění serverové šablony
  ``point_of_sale.pos_order_receipt`` (v Odoo 20 ji vykresluje pokladna i backend).
* Součástí je testovací certifikát Finanční správy pro playground (EIČ CZ8551015704).
""",
    "version": "20.0.1.3.1",
    "category": "Sales/Point of Sale",
    "author": "Matouš Čmelík",
    "website": "https://github.com/cmeldas/cz_eet",
    "license": "LGPL-3",
    # loyalty kvůli označení darovaných poukazů; pos_loyalty (poukazy v pokladně) zůstává volitelné
    "depends": ["point_of_sale", "account", "certificate", "mail", "loyalty"],
    "external_dependencies": {"python": ["lxml", "cryptography", "requests"]},
    "data": [
        "security/ir.access.csv",
        "data/ir_cron.xml",
        "data/mail_activity_type.xml",
        "data/certificate_playground.xml",
        "views/eet_trzba_views.xml",
        "views/pos_order_views.xml",
        "views/account_journal_views.xml",
        "views/account_payment_views.xml",
        "views/certificate_views.xml",
        "views/loyalty_views.xml",
        "views/res_config_settings_views.xml",
        "views/report_payment_receipt.xml",
        "receipt/pos_order_receipt.xml",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "cz_eet/static/src/**/*",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
