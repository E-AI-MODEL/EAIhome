# EAIhome

**Persoonlijke werkassistent, begonnen bij bronnen die je kunt controleren.**

Deze repository bevat v0.1: een lokaal bronregister, versiebeheer en een doorzoekbare SQLite-index. Het is nog geen AI-assistent en nog geen dashboard.

## Werkt nu

- Originele bytes opslaan met SHA-256, bron-ID, herkomst, revisie en tijdvelden.
- Hetzelfde document meerdere keren registreren zonder duplicaten als onafhankelijke bronnen te tellen.
- CSV, Markdown, TXT, JSON en tekst uit EML lokaal verwerken.
- Geïndexeerde tekst van documentversies doorzoeken met SQLite FTS5.
- Brongroepen filteren, integriteit controleren en de index opnieuw opbouwen.

## Proberen

Vereist Python 3.11+:

```bash
python -m pip install -e .
export EAIHOME_HOME="$HOME/.local/share/eaihome-demo"
eaihome init
eaihome add examples/ssov-v1.md --family voorbeeldkader --revision 1.0 --group owner
eaihome add examples/ssov-v2.md --family voorbeeldkader --revision 2.0 --group owner
eaihome index
eaihome versions voorbeeldkader
eaihome search "besluiten beoordelaars"
eaihome verify
```

Tests: `PYTHONPATH=src python -m unittest discover -s tests -v`.

## Tekstfragmenten per revisie

```sh
eaihome compare voorbeeldkader "besluiten beoordelaars"
```

Dit leescommando toont de zichtbare registraties van één bronfamilie. Per
registratie geeft het hoogstens één letterlijk fragment uit de geïndexeerde
tekst. Het zoekt in de tekst, niet in sectiekoppen, en berekent geen verschil
tussen documenten.

- `matched`: een fragment gevonden.
- `no_match`: geïndexeerd, maar geen zoektreffer.
- `not_indexed`: geregistreerde tekst staat nog niet in de gebruikte index.
  Draai `eaihome index` en vergelijk opnieuw.
- `extraction_unavailable`: wel geregistreerd, maar niet uitleesbaar met de
  huidige tekstextractie, bijvoorbeeld een PDF.

Zonder fragment is `match` gelijk aan `null`. Twee opnamen met dezelfde hash zijn geen onafhankelijk
bewijs. `applicable_record_id: null` betekent dat EAIhome niet heeft bepaald
welke versie geldt. De volgorde is op importdatum, niet op geldigheid.

Dezelfde JSON-structuur is lokaal beschikbaar via
`eaihome.search.compare_revisions(home, family, query)`. De zoekfunctie
verandert de index niet, roept geen model aan en verstuurt niets. Het
groepsfilter is geen gebruikersautorisatie. Gebruik geen echte schoolgegevens
in deze proef.

## Grenzen

Nog geen PDF/DOCX-extractie, OCR, semantisch zoeken, AI-antwoorden, mail/agenda-sync, transcriptie, taakherkenning, dashboard of autorisatie van echte gebruikers. De zoekfunctie toont tekstfragmenten, geen bewezen uitspraken. Een toegangsgroep in de CLI is een testfilter, geen echte beveiliging.

**Let op: deze repo is openbaar.** Plaats nooit echte mails, leerlinggegevens, gespreksverslagen, bronbestanden of gegenereerde indexen in GitHub. Gebruik voor deze proef alleen fictieve gegevens.

Lees [het ontwerp](docs/ARCHITECTURE.md) en [de golden path](docs/GOLDEN-PATH.md).

## Fictieve mockupbestanden

Voor format- en importproeven staan 20 fictieve bestanden in [fixtures/mockups](fixtures/mockups). Bekijk de [formatmatrix](docs/MOCKUPS.md) voor de typen en de huidige importstatus.
