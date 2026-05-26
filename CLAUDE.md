# Apple Photo Organizer — projectdocumentatie voor Claude

## Wat doet dit project?

Toolset om een Apple Foto's-bibliotheek (iCloud) te verrijken met metadata, zodat je 37.000+ foto's kunt vinden op inhoud in plaats van op mapstructuur. Twee parallelle aanpakken:

1. **GPS-locaties toewijzen aan albums zonder GPS** — via een Flask-webapp die Nominatim zoekresultaten toont en de keuze opslaat, waarna een Swift-script de locaties via PhotoKit terugschrijft naar Foto's.
2. **Sleutelwoorden toevoegen aan alle foto's** — automatisch op basis van EXIF (jaar, maand, camera) en reverse geocoding (stad, land), via `osxphotos` CLI + AppleScript.

## Bestanden

| Bestand | Rol |
|---|---|
| `app.py` | Flask-webserver (poort 5001): toont albums zonder GPS, zoekt locaties via Nominatim, slaat keuze op in `data/confirmed_locations.json` |
| `templates/albums.html` | Frontend voor `app.py`: sidebar met albums, Leaflet-kaart, zoekbalk |
| `apply_locations.swift` | Leest `data/confirmed_locations.json` en schrijft GPS via PhotoKit terug naar Foto's-bibliotheek |
| `foto_tagger.py` | Voegt sleutelwoorden toe aan alle foto's: `jaar:`, `maand:`, `camera:`, `stad:`, `land:` |
| `analyse_albums.py` | Droogloop: overzicht albums met foto's zonder GPS |
| `analyse_locaties.py` | Droogloop: hoeveel foto's zonder GPS zijn oplosbaar via tijdvenster-interpolatie |
| `analyse_gezichten.py` | Analyse: foto's met onbekende gezichten (`_UNKNOWN_`) naast bekende personen |
| `data/confirmed_locations.json` | Opgeslagen locatiekeuzes per album (niet in git) |

## Dependencies

- **`osxphotos`** — geïnstalleerd via `pipx install osxphotos`; binary op `~/.local/bin/osxphotos`
  - `app.py`, `analyse_*.py` importeren osxphotos als Python-bibliotheek → draaien met de pipx-Python: `~/.local/pipx/venvs/osxphotos/bin/python3`
  - `foto_tagger.py` roept de CLI aan via `subprocess` → werkt met gewone `python3`
- **`flask`** en **`requests`** — nodig voor `app.py`; in dezelfde pipx-omgeving of apart geïnstalleerd
- **Swift** — ingebouwd in macOS; `apply_locations.swift` draait met `swift apply_locations.swift`
- **`osascript`** — ingebouwd in macOS; gebruikt door `foto_tagger.py` voor AppleScript

## Commando's

```bash
# Analyses (droogloop, schrijven niets)
~/.local/pipx/venvs/osxphotos/bin/python3 analyse_albums.py
~/.local/pipx/venvs/osxphotos/bin/python3 analyse_locaties.py
~/.local/pipx/venvs/osxphotos/bin/python3 analyse_gezichten.py

# Locatie-webapp starten
~/.local/pipx/venvs/osxphotos/bin/python3 app.py
# → open http://localhost:5001 in de browser

# GPS-locaties terugschrijven naar Foto's (na bevestigen in webapp)
swift apply_locations.swift

# Sleutelwoorden toevoegen (droogloop eerst)
python3 foto_tagger.py --droogloop --limiet 20
python3 foto_tagger.py
```

## Architectuurkeuzes

- **PhotoKit (Swift) voor GPS-schrijven** — de enige betrouwbare API voor het aanpassen van Foto's-metadata. osxphotos heeft geen schrijf-API voor GPS.
- **AppleScript voor keywords** — werkt goed voor sleutelwoorden; PhotoKit heeft geen keywords-API voor assets.
- **Nominatim (OpenStreetMap)** — privacyvriendelijk, geen API-sleutel, rate limit 1 req/sec.
- **`data/confirmed_locations.json` staat niet in git** — bevat persoonlijke locatiedata.

## Vereiste macOS-machtigingen

Terminal heeft **Volledige schijftoegang** nodig:
Systeeminstellingen → Privacy & Beveiliging → Volledige schijftoegang → Terminal ✓

## Toekomstige uitbreidingen (ideeën)

- GPS-interpolatie implementeren (zie `analyse_locaties.py` — al geanalyseerd, nog niet gebouwd)
- Slimme albums aanmaken op basis van de nieuwe sleutelwoorden
- `foto_tagger.py` uitbreiden met voortgangsopslag zodat hij hervatbaar is na onderbreking
