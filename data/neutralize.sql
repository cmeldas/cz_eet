-- cz_eet: kopie databáze (odoo neutralize, kopie ve správci databází, staging na odoo.sh)
-- nesmí posílat tržby správci daně. Nastavení zůstává, evidenci jde zapnout znovu
-- (do produkce pak jen v ověřovacím módu).
UPDATE pos_config SET eet_enabled = false WHERE eet_enabled;
UPDATE account_journal SET eet_enabled = false WHERE eet_enabled;
