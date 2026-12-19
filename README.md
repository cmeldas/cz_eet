# EET 2.0 pro pokladnu (`cz_eet`)

Odoo 20 modul (větev `20.0`; verze pro Odoo 19 je na větvi `19.0`) pro **elektronickou evidenci tržeb 2.0** (zákon o evidenci tržeb ve znění
účinném od 1. 1. 2027, rozhraní Finanční správy **v4.1**). Po zaplacení objednávky
v pokladně nebo po potvrzení platby zákazníka v účetnictví sestaví datovou zprávu `<Trzba>`,
podepíše ji pokladním certifikátem a odešle správci daně; potvrzovací kód (**POK**) uloží
k objednávce nebo platbě a tiskne na účtenku a doklad o platbě.

Podklady: zákon č. 180/2026 Sb. o evidenci tržeb, [eet.gov.cz/pro-vyvojare](https://eet.gov.cz/cs/pro-vyvojare) –
Popis rozhraní v1.2 (25. 8. 2026; anglická v1.2a z 2. 10. jen opravuje délku `porad_cis` na 1–25),
`EETXMLSchema.xsd` 4.1, vzorové zprávy `CZ*.eet.v4.req.xml`, metodika **Popis položek datové zprávy
s příklady** v1.0 (5. 10. 2026), přístupové a provozní informace k playgroundu a produkci v1.2
(11. 11. 2026), certifikáty CA EET.

## Co dělá

- **Nastavení na pokladně** (`pos.config`, Pokladna → Konfigurace → Nastavení → blok
  *Evidence tržeb (EET 2.0)*): zapnutí evidence, **prostředí** (Playground / Produkce),
  **ověřovací mód**, pokladní certifikát, EIČ, evidenční jednotka, označení pokladny.
  Každá pokladna může mířit jinam – jedna do testovacího playgroundu, druhá do ostrého provozu.
- Po zaplacení (`pos.order.action_pos_order_paid`) vznikne záznam fronty **`eet.trzba`**
  (Pokladna → Objednávky → *Evidence tržeb (EET)*). Pokladna ho hned po uložení objednávky
  nechá odeslat (RPC `pos.order.eet_send_now`) a POK vytiskne na účtenku.
- **Offline / výpadek**: tržba zůstane ve stavu *Čeká na odeslání*, účtenka dostane poznámku
  o offline režimu a záznam odešle cron *EET: odeslat čekající tržby* (každých 5 minut,
  po uložení objednávky navíc spouštěný s minutovým odstupem). Opakované zaslání má nové
  `uuid_zpravy` a `prvni_zaslani="false"`; server tutéž tržbu pozná podle
  `eic_popl|id_jednotky|id_pokl|porad_cis|dat_trzby|celk_trzba`.
- **Chyby**: dočasná chyba (`-1`), síťová chyba a SOAP Fault s HTTP 5xx se opakují
  automaticky; kritické chyby (XSD `3`, podpis `4`, EIČ `6`, velikost `7`, technická `8`)
  skončí ve stavu *Chyba*. *Odeslat znovu* pošle stejné údaje (např. po doplnění certifikátu),
  *Opravit podle nastavení* vytvoří novou tržbu se stejným číslem, datem a částkou, ale
  s aktuálním prostředím, EIČ, evidenční jednotkou a označením pokladny (po opravě překlepu
  v nastavení). Původní zůstane jako *Nahrazeno opravou* i se svou zprávou a chybou, oprava
  odchází s `prvni_zaslani="false"`.
- **Storno / vratka** = tržba se zápornou částkou (nová zpráva, nepáruje se na původní).
- **Ověřovací mód** (`overeni="true"`): server zprávu jen zvaliduje (kód `0`), nic neeviduje,
  záznam má stav *Ověřeno*. Tlačítko *Otestovat spojení* v nastavení pošle zkušební tržbu
  0,00 Kč v ověřovacím módu a ukáže výsledek včetně varování správce daně. Zkouška je jednorázová
  (`is_test`): když server neodpoví, skončí ve stavu *Chyba* a cron ji znovu neposílá.
- Účtenka: „EET – tržba zaevidována, POK: …“ / „ověřovací mód“ / „režim offline“,
  EIČ, označení pokladny a jednotky; na playgroundu nebo v ověřovacím módu navíc
  **TESTOVACÍ REŽIM – POK NENÍ PLATNÝ**.
- **Platby v účetnictví** (deník hotovosti nebo banky se zapnutou evidencí, viz níže).
- **Upozornění** odpovědné osobě jako aktivity: certifikát končí, tržby nezaevidované,
  nesouhlasí podpis odpovědi (viz níže).
- **Kopie databáze**: neutralizace evidenci vypne, do produkce pak jen ověřovací mód (viz níže).

## Platby v účetnictví

Tržbou je **přijatá platba**, ne faktura: úhrada faktury hotově nebo kartou na terminálu.
Deník se nastavuje v Účetnictví → Konfigurace → Deníky → záložka **EET** (jen deníky hotovosti
a banky): stejná pole jako u pokladny, vlastní označení pokladny (např. `FAKTURY-1`) a evidenční
jednotka, test spojení. Pole a kontroly sdílí pokladna i deník (`eet.settings.mixin`).

- **Potvrzení** platby zákazníka (`account.payment.action_post`, i z průvodce *Zaplatit* na faktuře)
  zaeviduje její částku v měně firmy, vrácení peněz zákazníkovi (odchozí platba) zápornou.
- **Vrácení do konceptu** nebo **zrušení** pošle storno se zápornou částkou, nové potvrzení
  zase kladnou tržbu. Eviduje se vždy jen rozdíl proti už evidovanému, takže se nic nezdvojí.
- `porad_cis` je číslo platby, další tržby téže platby mají příponu `-2`, `-3`…; `dat_trzby` je
  okamžik potvrzení.
- Platby dodavatelům a platby z uzávěrky pokladny (`pos_session_id`, `pos_payment_method_id`)
  se přeskočí, ty eviduje pokladna. **Bankovní převody se neevidují**: na deníku banky evidenci
  zapnout jen tehdy, když se na něj účtuje platební terminál.
- Odesílá se **až po commitu** potvrzení (`cr.postcommit`), aby správce daně neměl tržbu, ke
  které se v Odoo transakce vrátila; POK je vidět po obnovení formuláře. Cron za minutu je záloha.
- Na platbě je stav EET, POK, tlačítko *Tržby EET* a *Odeslat EET* (doeviduje i platbu potvrzenou
  před zapnutím evidence). Doklad o platbě (*Tisk → Doklad o platbě*) tiskne POK, EIČ,
  provozovnu, pokladnu a číslo. Fronta tržeb je i v Účetnictví → Zákazníci → *Evidence tržeb (EET)*.

## Upozornění

Hodinový cron *EET: kontrola certifikátů a nezaevidovaných tržeb* zakládá aktivity **odpovědné
osobě** (Pokladna → Nastavení → *Upozornění (pro celou firmu)*; bez vyplnění administrátor).
Odpovědná osoba potřebuje práva administrátora, jinak certifikát z aktivity neotevře.

- **Certifikát končí** do 30 dní a používá ho zapnutá pokladna nebo deník: aktivita na certifikátu
  (s výčtem pokladen a deníků), po výměně certifikátu se sama uzavře.
- **Tržby nezaevidované** (jen produkce, jen tržby s objednávkou nebo platbou, ne test spojení):
  v chybě, nebo čekají na odeslání déle než 12 hodin (`ir.config_parameter` `cz_eet.alert_hours`;
  servisní okno FS je čtvrtek 20–6 h, zákon dává 48 h). Jedna aktivita na pokladnu nebo deník,
  visí na nejstarší problémové tržbě, sama se uzavře, když ta projde.
- **Podpis odpovědi nesouhlasí** (jen se zapnutou kontrolou, viz níže): jedna otevřená aktivita,
  další vadné podpisy ukáže filtr *Podpis odpovědi nesouhlasí*.

## Kontrola podpisu odpovědi (volitelná)

V nastavení *Kontrolovat podpis odpovědi* (na firmě). Podepsaná jsou jen potvrzení s POK (ostrý
mód, produkce i playground), chybové odpovědi a ověřovací mód podpis nemají (popis rozhraní,
tabulka 1). `eet_soap.verify_response` kontroluje, že podpis pokrývá právě `soap:Body` (a odpověď
se čte jen z něj), otisk a RSA podpis, že certifikát má `organizationIdentifier` GFŘ
`NTRCZ-72080043` a jméno podle prostředí (*Spolecne technicke zarizeni spravce dane EET* /
*NEOSTRE - playground prostredi EET*), že ho vydala **I.CA Public CA/RSA 06/2022** a tu **I.CA Root
CA/RSA 05/2022** (`data/ca/ica_*.pem`, sériová čísla 100001063 a 100000002 podle přístupových
informací 1.2) a že v čase přijetí platil. Zneplatnění certifikátu GFŘ (CRL I.CA) se nekontroluje.
**POK se uloží vždy**, výsledek je v poli *Podpis odpovědi* a při nesouladu přijde aktivita.
Test používá skutečnou podepsanou odpověď z playgroundu ze 7. 12. 2026
(`tests/files/playground.odpoved.pok.xml`).

## Kopie databáze

`data/neutralize.sql` vypne evidenci na všech pokladnách a denících při neutralizaci (`odoo
neutralize`, kopie s neutralizací ve správci databází, staging na odoo.sh). Nastavení zůstane.
V neutralizované databázi (`database.is_neutralized`) jde evidenci zapnout znovu, ale do
produkce jen v ověřovacím módu; tržba z ostrého provozu, která v kopii zůstala ve frontě, skončí
v chybě a neodejde.

## Co se posílá

| Atribut | Zdroj |
|---|---|
| `eic_popl` | `pos.config.eet_eic` (předvyplní se z CN certifikátu) |
| `id_jednotky` | `pos.config.eet_id_jednotky` (číslo z DIS+) |
| `id_pokl` | `pos.config.eet_id_pokl` (výchozí název pokladny bez diakritiky, max. 20 znaků) |
| `porad_cis` | `pos.order.pos_reference` (číslo účtenky, např. `261-1-000005`), max. 25 znaků |
| `dat_trzby` | `pos.order.date_order` (pokladna ho nastaví v okamžiku zaplacení) převedené do `Europe/Prague` s offsetem (`+01:00`/`+02:00`) |
| `celk_trzba` | součet plateb objednávky bez metody „zaplatit později“ + placeno zaplaceným poukazem, 2 desetinná místa |
| `urceno_cerp_zuct` | prodej dárkového poukazu / dobití e-peněženky (jen když v objednávce je) |
| `cerp_zuct` | placeno zaplaceným dárkovým poukazem / z e-peněženky (jen když v objednávce je; darované ne) |
| `overeni` | jen když je zapnutý ověřovací mód |

Zpráva bez položek, DPH, BKP a PKP – EET 2.0 je chce takto minimální. Nepovinné atributy
`eic_poverujiciho` a `povereni_vice_popl` (zastoupení, pověření) modul nepoužívá. Atributy, které
k tržbě nepatří, ve zprávě vůbec nejsou (ani s nulou).

**Celková částka je to, co zákazník skutečně zaplatil** (metodika FS, kap. 12):

- Platba více způsoby (hotovost + karta + QR) = jedna zpráva s celkovou částkou.
- Vrácené peníze ukládá Odoo jako zápornou platbu v hotovosti, takže se odečtou samy
  (zákazník dá 200 Kč za nákup za 90 Kč → eviduje se 90 Kč).
- Zaokrouhlení hotovosti je už v částce platby: nákup za 81,60 Kč hotově = 82 Kč, kartou 81,60 Kč.
  Obchůdek má zaokrouhlení na celé koruny pro všechny platby (i QR).
- Záloha a doplatek jsou dvě objednávky, tedy dvě zprávy. Záloha převodem z e-shopu v pokladně není
  a neeviduje se.
- Řada pořadových čísel smí mít mezery (objednávka zdarma nebo celá „na účet“ číslo spotřebuje,
  ale neeviduje se), FS to výslovně připouští (kap. 10).

**Dárkové poukazy a e-peněženka** (`pos_loyalty`, programy typu *Dárkový poukaz* a *E-peněženka*):
Odoo je vede jako kredit v korunách na cokoli z obchodu, tedy prostředek pro platbu v omezené síti
(metodika kap. 13–14):

- Prodej poukazu / dobití peněženky: `celk_trzba` včetně poukazu a `urceno_cerp_zuct` = cena poukazu.
- Placení poukazem: v objednávce je řádek odměny se zápornou cenou, v platbách není nic.
  `celk_trzba` = platby + uplatněný poukaz, `cerp_zuct` = uplatněný poukaz. Nákup placený celý
  poukazem se eviduje taky (dřív se kvůli nulovým platbám neevidoval vůbec).
- Poukaz na konkrétní zboží nebo službu („poukaz na jízdu na koni“) není hodnotový: prodává se jako
  běžné zboží, a jeho uplatnění se neeviduje. V Odoo ho proto nezakládat jako *Dárkový poukaz*.
- Vrácení zboží placeného poukazem modul zatím neřeší zvlášť (eviduje se součet vrácených peněz).

Prodaný poukaz je tedy v evidenci **dvakrát** (prodej a uplatnění) a je to tak správně: položky
`urceno_cerp_zuct` a `cerp_zuct` správci daně říkají, že jde o tentýž příjem („duplicitní zaevidování
téhož příjmu“, důvodová zpráva k § 17). Daň se z evidence nepočítá, příjem je jen jednou, při prodeji.

**Darované poukazy** (tombola, dárek, kompenzace) nikdo nezaplatil, takže jejich uplatnění není
čerpáním žádné platby. Je to sleva a ta evidovanou tržbou není: eviduje se jen to, co zákazník
doplatí, a když poukaz pokryje celý nákup, neeviduje se nic. Opora: zákon 180/2026 Sb. § 4 (evidovanou
tržbou je platba, resp. čerpání platby, která zakládá rozhodný příjem) a metodika GFŘ k původnímu
zákonu, jehož § 4 nový zákon podle důvodové zprávy přebírá beze změny: „Sleva, bez ohledu na to,
v jaké formě je zákazníkům poskytnuta (např. ve formě poukázky na konkrétní částku…), není evidovanou
tržbou.“ Nová metodika FS 1.0 darované poukazy výslovně neřeší, je to tedy výklad.

Odoo samo nepozná, jestli poukaz někdo zaplatil, proto se darované označují:

- **Program** (Pokladna → Produkty → Dárkové poukazy a e-peněženky) má zaškrtávátko *Darované poukazy
  (bez úhrady)*. Takový program nesmí mít produkt k prodeji (formulář ho při zaškrtnutí odebere, jinak
  uložení odmítne), takže ho pokladna neprodá a u běžného prodeje poukazu se neptá na program.
  Poukazy se v něm zakládají tlačítkem *Generovat dárkové poukazy* nebo průvodcem štítků
  (`loyalty_gift_card_label`, vybrat tenhle program).
- **Jednotlivý poukaz** v běžném programu má zaškrtávátko *Darovaný poukaz (bez úhrady)*, třeba pro
  poukazy rozdané dřív, než program vznikl. Změna se zapisuje do historie poukazu.
- Poukaz **s prodejkou** darovaný není nikdy: označit ho nejde, a kdyby byl označený dřív, než se
  prodal, čerpání se eviduje stejně. Chyba tedy nikdy nevede k tomu, že by zaplacený poukaz z evidence
  vypadl.

Objednávka, ze které se nic neeviduje (darovaný poukaz na celý nákup, zboží zdarma, celé na účet
zákazníka), má příznak `eet_skipped`: pokladna nehlásí „offline režim“, účtenka o evidenci nepíše
nic a tlačítko *Odeslat EET* se neukáže. Při uplatnění darovaného poukazu se pokladna sama zeptá
„Nezaplacený dárkový poukaz… opravdu uplatnit?“, to je standardní dotaz Odoo u poukazu bez prodejky.

Podpis: WS-Security, podepsán právě `soap:Body` (`wsu:Id`), Exclusive C14N s
`InclusiveNamespaces` jako ve vzorech FS, SHA-256, RSA-SHA256, certifikát
v `BinarySecurityToken`. Implementace je v `models/eet_soap.py` (čisté funkce,
`lxml` + `cryptography`, bez dalších závislostí); test `test_official_sample_verifies`
ověřuje otisk i podpis vzorové zprávy FS.

Past, na kterou jsme narazili: libxml2 nad stromem sestaveným v paměti občas
(nedeterministicky, řádově 1 z 10–200 zpráv) při exkluzivní kanonizaci nevidí deklarace
jmenných prostorů předků, takže otisk i podpis neodpovídají odeslanému XML a server vrátí
kód 4 „Neplatný podpis SOAP zprávy“. Otisk a podpis se proto počítají až nad znovu
naparsovaným dokumentem a každá obálka se před odesláním sama ověří
(`test_many_envelopes_stay_consistent`).

Ověřeno proti playgroundu FS 13. 9. 2026: ostrý mód (POK končící `-ff`), storno se zápornou
částkou, opakované zaslání, ověřovací mód (kód 0).

## Certifikáty

Pokladní certifikáty ukládá standardní modul Odoo **`certificate`** (`certificate.certificate`,
PKCS#12 + heslo, klíč se z něj vytáhne sám). Modul instaluje veřejný **testovací certifikát
Finanční správy pro playground** (EIČ `CZ8551015704`, heslo `aaaa1111`) – stačí ho vybrat
u pokladny s prostředím Playground.

Produkční certifikát (RSA 2048, platnost 366 dní) vydává CA EET v **DIS+ (MOJE daně)** →
Evidence tržeb: nejdřív založit evidenční jednotku, pak vygenerovat certifikát (spuštěno
1. 11. 2026, zdarma, bez omezení počtu). Soubor `.p12` nahrát jako nový certifikát (Nastavení →
Certifikáty, rozsah *EET – pokladní certifikát*, heslo z DIS+) a vybrat u pokladny s prostředím
Produkce. Datum konce platnosti je vidět v nastavení pokladny.

**Kontrola vydavatele:** nastavení pokladny i deníku ukazuje, která CA EET certifikát vydala
(produkce / playground). Ověřuje se podpis certifikátu vydávající SubCA a SubCA kořenovou CA podle
certifikátů z eet.gov.cz v `data/ca/` (produkce: *EETv2 NCA SubCA RSA 10/2026* ← *Root CA RSA
09/2026*; playground: *SubCA/RootCA RSA 05/2026*). Platnost v čase a zneplatnění (CRL) kontroluje
server u každé zprávy, modul CRL nestahuje.

- Certifikát **pro jiné prostředí**, než je nastavené (produkční na playgroundu a naopak), zapnutá
  evidence **nepřijme** (`ValidationError` při uložení), správce daně by zprávy stejně odmítl.
  S vypnutou evidencí jde nastavení připravit, jen upozorní.
- Certifikát od **neznámé CA** jen varuje: když FS vydá novou SubCA (platí 4 roky), modul by ji
  jinak zablokoval. Pak stačí přidat její soubor do `data/ca/` a `eet_soap.CA_FILES`.

CRL produkce podle přístupových informací 1.2 (11. 11. 2026; nahradily adresu
`https://caeet.gov.cz/crldp` z verze 1.1): SubCA `https://ca.caeet.gov.cz/crldp/subca_2026.crl`
(vydává se každých 8 h a do minuty po zneplatnění, platí 24 h), kořenová CA
`https://ca.caeet.gov.cz/crldp/rcaeet.crl` (platí 365 dní). Playground CRL nemá.

Profil pokladního certifikátu: CN = EIČ, RSA 2048, 366 dní, politika produkce
`1.2.203.19122063.10.1.102.x.y`. Přibalený testovací certifikát playgroundu má politiku
`1.2.203.19122063.10.2.102.0.1`, kdežto dokument 1.2 pro playground uvádí
`1.3.6.1.4.1.23624.10.1.71.1.1` (stejné OID jako u podpisového certifikátu GFŘ, nejspíš chyba
v dokumentu). Balíček `CAEET_Playground_2026_v1.zip` na eet.gov.cz je 7. 12. 2026 pořád v1, modul
OID nekontroluje. Testovací certifikát platí do 14. 5. 2027.

Výměna certifikátu je zatím ruční (jednou za rok, 30 dní předem přijde aktivita). **TODO:**
automatická obnova přes API
CA EET (`caeetapi_jwt.yml`, aktualizováno 30. 9. 2026): `POST /request/renew` → `GET
/request/{reqId}/status` → `POST /request/{reqId}/claim-download` (PKCS#12 a heslo) → `POST
/request/{reqId}/ack-download`, autentizace JWT podepsaným stávajícím certifikátem. Kontrola
7. 12. 2026: `caeetapi_jwt.zip`, který stránka dokumentů označuje jako v2.0 (30. 9. 2026), obsahuje
tentýž `caeetapi_jwt.yml` z 29. 9. 2026 (OpenAPI 3.1, `info.version` 1.0.0), podle kterého je
napsaný tenhle odstavec. Navíc má `GET /request/not-finished` (nedokončené žádosti) a servery
`https://ca.caeet.gov.cz/api` (produkce), `ca.zkus…` (zkušební) a `ca.test…` (testovací).

Adresy služby: playground `https://pg.trzbyeet.gov.cz/eet/services/EETServiceSOAP/v4`,
produkce `https://trzbyeet.gov.cz/eet/services/EETServiceSOAP/v4` (zkušební provoz od
18. 12. 2026, ostré tržby od 1. 1. 2027; údržba zpravidla čtvrtek 20:00–6:00). Produkční jméno
1. 11. 2026 ještě neresolvovalo; 7. 12. 2026 vrací dvě adresy IPv4 a dvě IPv6. Když služba
neodpovídá, pokladna s Produkcí drží tržby ve frontě, na účtenku tiskne „režim offline“ a cron je
odešle, až služba poběží.

Spojení podle přístupových informací 1.2 (`eet_soap.post_envelope`, test
`test_post_envelope_follows_fs_connection_rules`): server se volá **DNS jménem, nikdy IP adresou**.
Produkce vyvažuje zátěž přes DNS, takže se jméno překládá při každém novém spojení podle TTL
(`requests.post` bez sdílené session, adresa se nikde nepamatuje). Certifikát serveru (DigiCert EV,
může se změnit) se ověřuje proti **systémovému úložišti certifikátů** a **nepinuje se**. V Odoo
image `certifi` ukazuje na `/etc/ssl/certs/ca-certificates.crt`. TLS 1.2 a vyšší, bez klientského
certifikátu.

## Nastavení pro Ranč Na Samotách

| Pokladna | Prostředí | Jednotka (druh v DIS+) | `id_pokl` |
|---|---|---|---|
| Obchůdek | Produkce (ostře od 19. 12. 2026) | provozovna Samoty (`S` – pevná provozovna) | `Obchudek` |
| Trhy | Produkce (ostře od 19. 12. 2026); při vývoji Playground | druhá jednotka (`M` – mobilní provozovna) | `Trhy` |
| deník hotovosti (faktury placené hotově) | Produkce | provozovna Samoty, nebo kde se platba přijímá | vlastní, např. `FAKTURY` |

Druh jednotky podle číselníku FS (dokument *Import evidenčních jednotek – struktura CSV*,
26. 11. 2026, pro hromadný import v DIS+): `S` pevná, `M` mobilní provozovna, `A` automat,
`I` web nebo aplikace, `D` dopravní prostředek, `P` poplatník. Do datové zprávy se druh neposílá,
jen číslo jednotky.

Doporučený postup: září–říjen 2026 obě pokladny proti playgroundu, pak produkce: nejdřív
*Otestovat spojení* a pár prodejů v ověřovacím módu (ověří certifikát, EIČ a číslo jednotky), potom
ověřovací mód vypnout. Ostrý server do 17. 12. 2026 neodpovídal; FS ho otevřela **18. 12. 2026
pro zkušební provoz** a tržby z roku 2026 podle ní nebere v úvahu (aktualita „EET 2.0 je ve
zkušebním provozu“). Leden 2027 je pilotní režim bez sankcí.

Stav 19. 12. 2026: obě pokladny v produkci bez ověřovacího módu. Obchůdek: zkouška spojení
a 5 prodejů v ověřovacím módu, pak první ostré tržby s POK, všechny napoprvé a s platným podpisem
odpovědi (hotovost i QR, celková tržba = přijatá částka se zaokrouhlením). Trhy: zkouška spojení
prošla, prodej zatím žádný. Deníky (faktury placené hotově) mají evidenci vypnutou.

Časový limit odpovědi serveru je 5 s (`ir.config_parameter` `cz_eet.timeout`, minimálně 2 s –
zákon chce čekat alespoň 2 s).

## Testy

```
odoo -d <db> -i cz_eet,pos_loyalty --test-enable --test-tags /cz_eet --stop-after-init
```

Bez `pos_loyalty` se testy poukazů přeskočí. Testy nepotřebují síť: HTTP volání nahrazuje
falešný server, podpis se ověřuje lokálně a proti vzorové zprávě FS. Ostrý test proti playgroundu: v nastavení pokladny zvolit
Playground + testovací certifikát a stisknout *Otestovat spojení*, případně zaplatit
objednávku – POK končí `-ff`.

## Odoo 20

Port z 19.0.1.0.0 na **20.0.1.0.0**, chování modulu se nemění (stejná data, stejné zprávy,
stejný postup v pokladně).

Co se změnilo:

- **Účtenka**: Odoo 20 už nemá OWL šablonu `point_of_sale.OrderReceipt`. Účtenku vykresluje
  serverová QWeb šablona `point_of_sale.pos_order_receipt` – backend (stažení, e-mail)
  i pokladna, která si ji při startu načte a výrazy převede z Pythonu do JS
  (`convert_python_template.js`). Blok EET je proto v `receipt/pos_order_receipt.xml`
  (dědění před `div[@name='before-footer']`) a píše se jen podmnožinou syntaxe, kterou
  převodník zvládne (`order.get('x')`, `config['x']`, `and/or/not`, porovnání, žádná volání
  metod). Data bere ze slovníků `order` a `config`, které obsahují všechna pole
  `pos.order`/`pos.config` včetně `eet_*`.
- **Přístupová práva**: `security/ir.model.access.csv` nahradil `security/ir.access.csv`
  (nový model `ir.access`, sloupec `operation`: uživatel pokladny `cru`, manažer `crud` –
  stejně jako v 19).
- **JS**: oba patche (`PosOrder.waitForPushOrder`, `OrderPaymentValidation.beforePostPushOrderResolve`)
  zůstaly, háčky v 20 existují se stejným významem; OWL komponenty modul nemá, převod na OWL 3
  se ho netýká. V 20 se `finalizeValidation` spouští na pozadí obrazovky „Amount Paid“
  a automatický tisk účtenky (`afterOrderValidation`) čeká až na `beforePostPushOrderResolve`,
  takže POK je na účtence stejně jako v 19.
- **Python**: `ir.config_parameter.get_param()` → `get_float()` (časový limit), zamykání
  fronty přes `env.execute_query(SQL(...))`; certifikát v datech `type="bytes"` místo
  `type="base64"` (binární pole v 20 drží `BinaryBytes`).
- **Pohledy**: ikony tlačítek na Material Symbols (`east`, `power`, `account_balance`),
  widget `remaining_days` → `relative_date`; adresa služby v nastavení se zalamuje.
- **Testy**: `is_cash_count` na platební metodě v 20 není (hotovost = `type == 'cash'`),
  přibyly testy serverové účtenky (POK, playground/produkce, offline, ověřovací mód,
  pokladna bez EET) a načtení testovacího certifikátu z dat modulu – celkem 38 testů.

Migrace dat: na produkci (kopie 6. 10. 2026) modul **není nainstalovaný**, převádět nic
nebylo potřeba. Kdyby se do migrace na 20 nainstaloval v 19, vlastní data (`eet_trzba`,
pole `eet_*` na `pos_config` a `pos_order`, rozsah certifikátu `eet`) se nemění.
`migrations/20.0.1.0.0/pre-migrate.py` jen smaže XML ID starých práv
(`cz_eet.access_eet_trzba_pos_*` v `ir_model_data` s modelem `ir.model.access`), aby šla
znovu založit jako `ir.access`; když je převede už migrace jádra, skript nic neudělá.
Stará tabulka `ir_model_access` zůstává (OpenUpgrade nic nemaže).

Ověřeno 11. 10. 2026 v čisté DB Odoo 20: instalace bez chyb a varování, 38/38 testů,
balíčky assetů se sestaví, v headless Edge pokladna načtená bez chyb v konzoli, platba
v hotovosti proti playgroundu FS → POK `…-ff` na účtence, simulovaný výpadek → varování
a účtenka „offline“, backend (objednávka, seznam a formulář tržeb, nastavení pokladny) bez
chyb. Přechod 19 → 20 (`-u cz_eet` z verze 19.0.1.0.0) prošel s pre-migrate skriptem.

## 20.0.1.1.0 (1. 11. 2026)

Kontrola proti zákonu 180/2026 Sb., rozhraní v1.2a a nové metodice FS (Popis položek datové
zprávy 1.0):

- **Dárkové poukazy a e-peněženka** (`urceno_cerp_zuct`, `cerp_zuct`, viz výše). Na produkci se
  poukazy prodávají i uplatňují: v kopii z 23. 10. 2026 bylo 27 poukazů, 16 plateb poukazem
  a 26 z e-peněženky, nákupy placené celé poukazem by se jinak neevidovaly vůbec.
- **Kontrola vydavatele pokladního certifikátu** podle certifikátů CA EET (`data/ca/`).
- Zpráva, kterou nejde sestavit (chybí certifikát), se nepočítá jako pokus o odeslání, takže první
  skutečné odeslání má `prvni_zaslani="true"`.
- Testy (47): poukazy, platba více způsoby, vrácené peníze, zaokrouhlení hotovosti, mezery
  v pořadových číslech, vydavatel certifikátu. Bez změny zůstává stavba XML, podpis, adresy a XSD
  (rozhraní 4.1).

Ověřeno 1. 11. 2026: testy v čisté DB s `pos_loyalty` 47/47, playground FS přijal zprávy s nabitím,
čerpáním i stornem poukazu (POK `…-ff`, bez varování).

Nasazení: `-u cz_eet` (nová pole na `eet.trzba`).

## 20.0.1.2.0 (7. 12. 2026)

Funkce, které měl navíc modul EET 2.0 od Origamis (srovnání 7. 12. 2026), a kontrola podle
přístupových informací FS 1.2:

- **Platby v účetnictví** (úhrada faktury hotově nebo kartou), nastavení na deníku; storno při
  vrácení do konceptu nebo zrušení; POK na dokladu o platbě.
- **Oprava zamítnuté tržby** podle aktuálního nastavení (*Opravit podle nastavení*, stav *Nahrazeno opravou*).
- **Certifikát pro jiné prostředí** zapnutá evidence nepřijme (dřív jen varování).
- **Kopie databáze**: `data/neutralize.sql` a pojistka proti ostrým tržbám v neutralizované DB.
- **Upozornění** (aktivity, hodinový cron): certifikát končí do 30 dní, tržby v chybě nebo
  neodeslané déle než 12 h, nesouhlasí podpis odpovědi. Odpovědná osoba a kontrola podpisu jsou
  na firmě (pole `eet_responsible_user_id`, `eet_check_response_signature`).
- **Volitelná kontrola podpisu odpovědi** (certifikát GFŘ od I.CA, certifikáty I.CA v `data/ca/`).
- Spojení se službou výslovně podle FS 1.2 (DNS jméno, systémové úložiště, bez pinování), nové
  adresy CRL v dokumentaci; odpověď se čte jen z `soap:Body`.
- Nastavení pokladny je v mixinu `eet.settings.mixin` (sdílí ho `pos.config` i `account.journal`),
  pole na pokladně se nemění. `eet.trzba` má `mail.thread` a aktivity (bez sledujících a zprávy
  při založení), `config_id` už není povinné (tržba patří pokladně, nebo deníku).
- Certifikát (`certificate.certificate`) má chatter kvůli aktivitám.

Neděláme (rozhodnuto 7. 12. 2026): volbu platebních metod podléhajících EET (v pokladně se evidují
všechny platby na místě včetně QR), číselník evidenčních jednotek, EIČ pověřujícího, historii XML
všech pokusů (je jen poslední).

Ověřeno 7. 12. 2026: čistá instalace s `pos_loyalty` 69/69 testů bez varování, aktualizace
v `eet20_test` 67/67, upgrade 20.0.1.1.0 → 20.0.1.2.0 v `eet20_upg` bez varování (crony, typy
aktivit, `config_id` bez NOT NULL, starší tržby se stavem podpisu *Nekontrolováno*), kontrolní cron
nad touto kopií bez chyby. Podepsaná odpověď z playgroundu (POK `…-ff`) prošla kontrolou podpisu.
Formuláře v prohlížeči nekontrolované (pohledy se validují při načtení modulu).

Nasazení: `-u cz_eet` (nová pole, crony, typy aktivit). **Před nasazením zkontrolovat**, že každá
pokladna se zapnutou evidencí má certifikát pro své prostředí: jinak upgrade projde, ale nastavení
pokladny nepůjde uložit, dokud se certifikát nebo prostředí neopraví. Po nasazení vyplnit
v nastavení pokladny *Odpovědnou osobu* (jinak administrátor) a případně zapnout *Kontrolovat
podpis odpovědi*; deník pro faktury placené hotově nastavit na záložce EET.

## 20.0.1.3.0 (14. 12. 2026)

Revize poukazů proti zákonu 180/2026 Sb., důvodové zprávě a metodice FS 1.0, a chyba z produkce:

- **Darované poukazy se neevidují** (viz *Co se posílá*): příznak *bez úhrady* na programu
  (`loyalty.program.eet_free`) a na jednotlivém poukazu (`loyalty.card.eet_free`), program darovaných
  poukazů nesmí mít produkt k prodeji, poukaz s prodejkou se eviduje vždy. Do té doby se uplatnění
  každého poukazu hlásilo jako čerpání, i když ho nikdo nezaplatil (na produkci poukazy do tomboly
  a pro „Skupinku zpívání“, založené průvodcem štítků bez prodeje).
- **Objednávka bez evidované tržby** (`pos.order.eet_skipped`, počítané pole): pokladna pro ni
  nehlásí offline režim, účtenka o EET mlčí, *Odeslat EET* už nevytvoří tržbu 0,00 Kč. Týká se
  i zboží zdarma a nákupu celého na účet zákazníka, kde to dřív tvrdilo „režim offline“.
- **Zkouška spojení nezůstává ve frontě**: po síťové chybě nebo dočasné chybě serveru skončí ve
  stavu *Chyba* (pole `is_test`, filtr *Zkoušky spojení*). Dřív zůstala *Čeká na odeslání* a cron
  ji zkoušel každých 5 minut pořád, i s vypnutou evidencí: na produkci tři zprávy z 1. 11. 2026,
  přes 12 000 pokusů každá, protože ostrý server FS do 1. 1. 2027 neběží (potvrdila podpora FS).
  `migrations/20.0.1.3.0/post-migrate.py` starší zkoušky označí a ty čekající ukončí.
- Nová závislost **`loyalty`** (kvůli polím na programu a poukazu); `pos_loyalty` zůstává volitelné.

Ověřeno 14. 12. 2026: čistá instalace s `pos_loyalty` 0 chyb ze 77 testů, aktualizace z 20.0.1.2.0
v `eet20_test` a v `eet20_upg` se třemi zaseklými zkouškami jako na produkci (skončily v *Chybě*,
skutečná tržba čeká dál). Instalace do kopie produkční databáze vedle `loyalty_gift_card_label`
a `loyalty_gift_card_nasamotach` bez chyb. V headless Edge nad touto kopií: pokladna načtená bez
chyb v konzoli, účtenka ve všech variantách (POK, offline, ověřovací mód, bez tržby, EET vypnuté)
a celý prodej zaplacený darovaným poukazem: bez tržby, bez varování, účtenka bez bloku EET.
Formuláře programu (běžného i darovaných poukazů) a poukazu otevřené tamtéž v čisté databázi: zaškrtávátka i vysvětlivky jsou vidět, bez chyb.

Nasazení: `-u cz_eet` (nová pole, migrace), nejlépe spolu s `loyalty_gift_card_label` 20.0.1.1.0
(`-u cz_eet,loyalty_gift_card_label`). Potom u už rozdaných poukazů v běžném programu zaškrtnout
*Darovaný poukaz (bez úhrady)*. Nové darované dávky se označí v průvodci Nové štítky zaškrtávátkem
*Darované (bez úhrady)*, takže zvláštní program darovaných poukazů není potřeba (zůstává jen jako
možnost: s ním Odoo založí další produkt pro uplatnění, pojmenovaný podle odměny).

Na produkci od 19. 12. 2026 (spolu s `loyalty_gift_card_label` 20.0.1.1.0). Zaseklé zkoušky
z 1. 11. už v databázi nebyly, migrace neměla co označit.

## TODO

- **Automatická obnova pokladního certifikátu** přes API CA EET (`caeetapi_jwt.yml`, viz
  Certifikáty): renew → status → claim-download → ack-download, JWT podepsaný stávajícím
  certifikátem. Do té doby ruční výměna jednou za rok, 30 dní předem upozorní aktivita.
- Vrácení zboží placeného poukazem se neřeší zvlášť (eviduje se součet vrácených peněz). Vrácení
  na e-peněženku odejde jako jedna zpráva s tržbou 0 Kč a nabitím; metodika (kap. 14, příklad 3)
  ukazuje storno čerpání, nebo dvě zprávy.
- Účtenka objednávky zaplacené **před zapnutím evidence** při opakovaném tisku tvrdí „režim offline“
  (objednávka nemá tržbu, a přitom má co evidovat).
- Poukaz prodaný „na účet zákazníka“ by odešel s nabitím bez přijatých peněz; metoda *Zákaznický
  účet* dnes není na žádné pokladně.

## Licence

LGPL-3, autor Matouš Čmelík.
