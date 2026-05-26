# Apple Photo Organizer

Toolset om een Apple Foto's-bibliotheek (iCloud) doorzoekbaar te maken op basis van metadata — niet op mapstructuur. Gebouwd voor een bibliotheek van 37.000+ foto's en video's.

## Het principe

Foto's in mappen ordenen werkt niet meer bij tienduizenden bestanden. De data zit er al in — EXIF, GPS-coördinaten, gezichtsherkenning. Je hoeft het alleen te ontsluiten. Dit project doet dat op twee manieren:

1. **Albums zonder GPS een locatie geven** — via een lokale webapp met kaart en Nominatim-zoekfunctie, waarna een Swift-script de GPS-coördinaten via PhotoKit terugschrijft.
2. **Sleutelwoorden toevoegen aan alle foto's** — automatisch op basis van opnamedatum, camera en GPS-locatie (reverse geocoding). Daarna filter je met slimme albums op `stad:Amsterdam`, `jaar:2018` of `camera:iPhone SE`.

Alles draait lokaal. Geen cloud, geen vendor lock-in, geen API-sleutels.

## Vereisten

- macOS met de Foto's-app
- Terminal met **Volledige schijftoegang** (Systeeminstellingen → Privacy & Beveiliging)
- `osxphotos` geïnstalleerd via pipx:
  ```bash
  brew install pipx
  pipx install osxphotos
  ```
- Flask en requests (voor de locatie-webapp):
  ```bash
  ~/.local/pipx/venvs/osxphotos/bin/pip install flask requests
  ```

## Onderdelen

### 1. Sleutelwoorden toevoegen (`foto_tagger.py`)

Voegt automatisch toe aan elke foto:

| Sleutelwoord | Voorbeeld | Bron |
|---|---|---|
| `jaar:` | `jaar:2018` | EXIF-datum |
| `maand:` | `maand:06` | EXIF-datum |
| `camera:` | `camera:Apple iPhone SE` | EXIF |
| `stad:` | `stad:Amsterdam` | GPS → OpenStreetMap |
| `land:` | `land:Nederland` | GPS → OpenStreetMap |

```bash
# Droogloop (schrijft niets)
python3 foto_tagger.py --droogloop --limiet 20

# Verwerk alles (~1–2 uur voor 37k foto's)
python3 foto_tagger.py

# Na onderbreking: hervat automatisch via data/voortgang.json
python3 foto_tagger.py

# Opnieuw beginnen (wis voortgang)
python3 foto_tagger.py --herstel

# Bij instabiele verbinding: kleinere batches
python3 foto_tagger.py --batch-grootte 200
```

Verwerking gaat in batches van 500 foto's per `osascript`-aanroep. De Foto's-verbinding blijft daardoor stabiel en het dock-icoon springt niet meer bij elke foto.

Voortgang wordt opgeslagen in `data/voortgang.json`. Bij onderbreking (Ctrl+C, crash) gaat de volgende run verder waar de vorige stopte.

Maak daarna slimme albums in Foto's: **Bestand → Nieuw slim album → Trefwoord bevat `stad:Amsterdam`**.

### 2. Locaties toewijzen aan albums (`app.py` + `apply_locations.swift`)

Veel oudere foto's hebben geen GPS. Dit onderdeel loopt albums met ontbrekende GPS langs en laat je per album een locatie kiezen op een kaart.

```bash
# Start de webapp
~/.local/pipx/venvs/osxphotos/bin/python3 app.py
# → open http://localhost:5001
```

Na het doorlopen van de albums:

```bash
# Schrijf de GPS-locaties terug naar Foto's
swift apply_locations.swift
```

### 3. Analyses (droogloop)

```bash
# Welke albums missen GPS?
~/.local/pipx/venvs/osxphotos/bin/python3 analyse_albums.py

# Hoeveel foto's zijn oplosbaar via tijdvenster-interpolatie?
~/.local/pipx/venvs/osxphotos/bin/python3 analyse_locaties.py

# Foto's met onbekende gezichten naast bekende personen
~/.local/pipx/venvs/osxphotos/bin/python3 analyse_gezichten.py
```

## Projectstructuur

```
Apple Photo Organizer/
├── app.py                      # Flask-webapp voor locatie-toewijzing
├── apply_locations.swift       # Swift/PhotoKit: GPS terugschrijven
├── foto_tagger.py              # Sleutelwoorden toevoegen via osxphotos + AppleScript
├── analyse_albums.py           # Analyse: albums zonder GPS
├── analyse_locaties.py         # Analyse: GPS-interpolatie potentieel
├── analyse_gezichten.py        # Analyse: onbekende gezichten
├── templates/
│   └── albums.html             # Frontend voor de webapp
└── data/
    ├── confirmed_locations.json  # Opgeslagen locatiekeuzes (niet in git)
    └── voortgang.json            # Verwerkte UUIDs voor hervatbaar draaien (niet in git)
```

## Technische keuzes

**Waarom Swift voor GPS?** PhotoKit is de enige betrouwbare API om Foto's-metadata aan te passen. osxphotos heeft geen schrijf-API voor GPS-coördinaten.

**Waarom batch-AppleScript voor sleutelwoorden?** PhotoKit biedt geen keywords-API voor assets. Een enkelvoudige `osascript`-aanroep per foto geeft bij 37k foto's verbindingsfouten (`-2700`). Door 500 foto's per aanroep te verwerken in één `tell application "Photos"` blok, blijft de verbinding stabiel. Resultaten worden via een temp-bestand teruggegeven zodat ook foutmeldingen per foto betrouwbaar overkomen.

**Waarom Nominatim?** Privacyvriendelijk (OpenStreetMap), gratis, geen API-sleutel. Rate limit: 1 verzoek/seconde — vandaar de verwerkingstijd bij grote bibliotheken.
