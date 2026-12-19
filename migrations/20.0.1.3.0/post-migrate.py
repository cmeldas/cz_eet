# -*- coding: utf-8 -*-
"""cz_eet 20.0.1.3.0: zkoušky spojení, které zůstaly viset ve frontě.

Do 20.0.1.2.0 zůstala zkušební zpráva z tlačítka Otestovat spojení po síťové chybě ve stavu
„Čeká na odeslání“ a cron ji zkoušel každých 5 minut pořád dál, i s vypnutou evidencí
(na produkci tři zprávy z 1. 11. 2026, přes 12 000 pokusů každá: ostrý server FS do
1. 1. 2027 neběžel).

Zkoušky nově značí pole ``is_test``. Tady se označí ty starší (poznají se podle čísla
``TEST-…``, nulové částky, ověřovacího módu a toho, že nepatří k objednávce ani platbě)
a ty, které pořád čekají na odeslání, skončí ve stavu Chyba. Skutečných tržeb se to netýká.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        UPDATE eet_trzba
           SET is_test = TRUE,
               state = CASE WHEN state = 'to_send' THEN 'error' ELSE state END
         WHERE porad_cis LIKE %s
           AND overeni
           AND celk_trzba = 0
           AND pos_order_id IS NULL
           AND payment_id IS NULL
        RETURNING porad_cis, state
        """,
        ("TEST-%",),
    )
    rows = cr.fetchall()
    if rows:
        _logger.info("cz_eet: %s zkoušek spojení označeno, žádná už nečeká na odeslání: %s", len(rows), rows)
