#!/usr/bin/env python3
"""
foto_tagger.py — Automatisch sleutelwoorden toevoegen aan Apple Foto's
======================================================================
Vereisten:
  - osxphotos beschikbaar als CLI-commando (geïnstalleerd via pipx of brew)
    Controleer: osxphotos --version
  - Terminal: Full Disk Access ingeschakeld
    (Systeeminstellingen → Privacy & Beveiliging → Volledige schijftoegang)
  - Gewone python3 (stdlib-only, geen pip nodig)

Toegevoegde sleutelwoorden per foto:
  jaar:2018               — uit opnamedatum
  maand:06                — uit opnamedatum
  camera:Apple iPhone SE  — uit EXIF
  stad:Amsterdam          — via OpenStreetMap reverse geocoding
  land:Nederland          — via OpenStreetMap reverse geocoding

Gebruik:
  python3 foto_tagger.py              # verwerk alle foto's
  python3 foto_tagger.py --droogloop  # toon wat er gedaan zou worden, schrijf niets
  python3 foto_tagger.py --limiet 50  # verwerk maximaal 50 foto's (testen)
"""

import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

# ─── Instellingen ────────────────────────────────────────────────────────────

OSXPHOTOS_BIN      = "osxphotos"          # of volledig pad: "/Users/markeijbaard/.local/bin/osxphotos"
GEOCODE_VERTRAGING = 1.1                  # seconden tussen Nominatim-verzoeken (max 1/sec)
GEOCODE_PRECISIE   = 2                    # decimalen voor cache-sleutel (~1 km nauwkeurigheid)
USER_AGENT         = "ApplePhotoOrganizer/1.0 (claude@mark.eijbaard.nl)"

PREFIX_JAAR   = "jaar"
PREFIX_MAAND  = "maand"
PREFIX_CAMERA = "camera"
PREFIX_STAD   = "stad"
PREFIX_LAND   = "land"

# ─── Cameranaam opschonen ─────────────────────────────────────────────────────

# Lange of rommelige fabrikantsnamen → korte leesbare naam
_MERK_NORMALISATIE = {
    "EASTMAN KODAK COMPANY": "Kodak",
    "KODAK":                 "Kodak",
    "CANON":                 "Canon",
    "PANASONIC":             "Panasonic",
    "CASIO COMPUTER CO.,LTD": "Casio",
    "CASIO":                 "Casio",
    "NIKON CORPORATION":     "Nikon",
    "NIKON":                 "Nikon",
    "SONY":                  "Sony",
    "FUJIFILM":              "Fujifilm",
    "FUJI PHOTO FILM CO., LTD.": "Fujifilm",
    "OLYMPUS IMAGING CORP.": "Olympus",
    "OLYMPUS":               "Olympus",
    "APPLE":                 "Apple",
    "SAMSUNG":               "Samsung",
    "HUAWEI":                "Huawei",
    "MOTOROLA":              "Motorola",
    "LG ELECTRONICS":        "LG",
    "LG":                    "LG",
    "GOOGLE":                "Google",
    "LEICA":                 "Leica",
    "PENTAX":                "Pentax",
    "SIGMA":                 "Sigma",
    "RICOH":                 "Ricoh",
    "GOPRO":                 "GoPro",
    "DJI":                   "DJI",
}

# Generieke woorden die niets toevoegen aan de modelnaam
_GENERIEKE_PATRONEN = [
    r"\bZOOM\s+DIGITAL\s+CAMERA\b",
    r"\bDIGITAL\s+CAMERA\b",
    r"\bDIGITAL\s+STILL\s+CAMERA\b",
    r"\bDIGITAL\b",
    r"\bZOOM\b",
    r"\bCAMERA\b",
]


def schoon_camera_naam(merk_raw: str, model_raw: str) -> str:
    """
    Combineer en schoon fabrikant + model op.

    Voorbeelden:
      "EASTMAN KODAK COMPANY" + "KODAK CX7430 ZOOM DIGITAL CAMERA" → "Kodak CX7430"
      "Canon"                 + "Canon DIGITAL IXUS 30"             → "Canon IXUS 30"
      "Panasonic"             + "DMC-LS2"                           → "Panasonic DMC-LS2"
      "CASIO"                 + "QV-3000EX"                         → "Casio QV-3000EX"
      "Apple"                 + "iPhone SE"                         → "Apple iPhone SE"
    """
    merk  = merk_raw.strip()
    model = model_raw.strip()

    if not merk and not model:
        return ""

    # 1. Normaliseer fabrikant (langste match eerst)
    merk_upper = merk.upper()
    schoon_merk = None
    for lang, kort in sorted(_MERK_NORMALISATIE.items(), key=lambda x: -len(x[0])):
        if lang in merk_upper:
            schoon_merk = kort
            break
    if schoon_merk is None:
        schoon_merk = merk.title()

    # 2. Verwijder merkwoorden uit model
    schoon_model = model
    # — volledige ruwe merknaam
    schoon_model = re.sub(re.escape(merk), "", schoon_model, flags=re.IGNORECASE)
    # — elk individueel woord van het rauwe merk (bijv. "EASTMAN", "KODAK", "COMPANY")
    for woord in merk.split():
        if len(woord) > 2:
            schoon_model = re.sub(rf"\b{re.escape(woord)}\b", "", schoon_model, flags=re.IGNORECASE)
    # — de genormaliseerde merknaam (bijv. "Kodak")
    schoon_model = re.sub(rf"\b{re.escape(schoon_merk)}\b", "", schoon_model, flags=re.IGNORECASE)

    # 3. Verwijder generieke camerawoorden
    for patroon in _GENERIEKE_PATRONEN:
        schoon_model = re.sub(patroon, "", schoon_model, flags=re.IGNORECASE)

    # 4. Opruimen: dubbele spaties en rand-leestekens
    schoon_model = re.sub(r"\s+", " ", schoon_model).strip(" -_.,;")

    return f"{schoon_merk} {schoon_model}".strip() if schoon_model else schoon_merk

# ─── Foto's ophalen via osxphotos CLI ────────────────────────────────────────

def haal_fotos_op() -> list[dict]:
    """Roep osxphotos CLI aan en geef alle foto-metadata terug als lijst."""
    print("📂  Foto's ophalen via osxphotos …")
    try:
        resultaat = subprocess.run(
            [OSXPHOTOS_BIN, "query", "--json"],
            capture_output=True, text=True, timeout=600
        )
    except FileNotFoundError:
        print(f"❌  '{OSXPHOTOS_BIN}' niet gevonden.")
        print("    Controleer of osxphotos in je PATH staat: which osxphotos")
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print("❌  osxphotos duurde te lang. Probeer het opnieuw.")
        sys.exit(1)

    if resultaat.returncode != 0:
        print(f"❌  osxphotos fout:\n{resultaat.stderr}")
        sys.exit(1)

    fotos = json.loads(resultaat.stdout)
    print(f"✅  {len(fotos)} foto's/video's gevonden.")
    return fotos


# ─── Geocoding ───────────────────────────────────────────────────────────────

def reverse_geocode(lat: float, lon: float) -> tuple:
    """Haal stad en land op via OpenStreetMap Nominatim."""
    url = (
        f"https://nominatim.openstreetmap.org/reverse"
        f"?lat={lat}&lon={lon}&format=json&accept-language=nl"
    )
    verzoek = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(verzoek, timeout=10) as antwoord:
            data = json.loads(antwoord.read())
            adres = data.get("address", {})
            stad = (
                adres.get("city")
                or adres.get("town")
                or adres.get("village")
                or adres.get("hamlet")
                or adres.get("suburb")
            )
            land = adres.get("country")
            return stad, land
    except (urllib.error.URLError, json.JSONDecodeError, KeyError):
        return None, None


# ─── Sleutelwoorden schrijven via AppleScript ─────────────────────────────────

def voeg_sleutelwoorden_toe(uuid: str, sleutelwoorden: list) -> tuple:
    """
    Schrijf sleutelwoorden naar een foto via AppleScript.
    Bestaande sleutelwoorden blijven bewaard; duplicaten worden overgeslagen.
    """
    kw_as_lijst = "{" + ", ".join(f'"{kw}"' for kw in sleutelwoorden) + "}"
    script = f"""
tell application "Photos"
    set treffers to (every media item whose uuid is "{uuid}")
    if (count of treffers) > 0 then
        set deFoto to item 1 of treffers
        set huidigeSleutelwoorden to keywords of deFoto
        set nieuweSleutelwoorden to huidigeSleutelwoorden
        repeat with nieuw in {kw_as_lijst}
            if nieuw is not in nieuweSleutelwoorden then
                set nieuweSleutelwoorden to nieuweSleutelwoorden & {{nieuw}}
            end if
        end repeat
        set keywords of deFoto to nieuweSleutelwoorden
    end if
end tell
"""
    resultaat = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True, text=True
    )
    if resultaat.returncode != 0:
        return False, resultaat.stderr.strip()
    return True, None


# ─── Sleutelwoorden bepalen ───────────────────────────────────────────────────

def bepaal_sleutelwoorden(foto: dict, geocode_cache: dict) -> tuple:
    sleutelwoorden = []
    geocode_gedaan = False

    # Datum
    datum_str = foto.get("date")
    if datum_str:
        try:
            datum = datetime.fromisoformat(datum_str)
            sleutelwoorden.append(f"{PREFIX_JAAR}:{datum.year}")
            sleutelwoorden.append(f"{PREFIX_MAAND}:{datum.month:02d}")
        except (ValueError, TypeError):
            pass

    # Camera (uit EXIF) — opgeschoond via schoon_camera_naam()
    exif  = foto.get("exif_info") or {}
    merk  = (exif.get("camera_make")  or "").strip()
    model = (exif.get("camera_model") or "").strip()
    camera = schoon_camera_naam(merk, model)
    if camera:
        sleutelwoorden.append(f"{PREFIX_CAMERA}:{camera}")

    # Locatie via GPS → reverse geocoding
    locatie = foto.get("location")
    if locatie and locatie[0] is not None and locatie[1] is not None:
        lat = round(locatie[0], GEOCODE_PRECISIE)
        lon = round(locatie[1], GEOCODE_PRECISIE)
        cache_sleutel = f"{lat},{lon}"

        if cache_sleutel not in geocode_cache:
            stad, land = reverse_geocode(locatie[0], locatie[1])
            geocode_cache[cache_sleutel] = (stad, land)
            geocode_gedaan = True
        else:
            stad, land = geocode_cache[cache_sleutel]

        if stad:
            sleutelwoorden.append(f"{PREFIX_STAD}:{stad}")
        if land:
            sleutelwoorden.append(f"{PREFIX_LAND}:{land}")

    return sleutelwoorden, geocode_gedaan


# ─── Hoofdprogramma ───────────────────────────────────────────────────────────

def main():
    droogloop = "--droogloop" in sys.argv
    limiet = None
    if "--limiet" in sys.argv:
        idx = sys.argv.index("--limiet")
        try:
            limiet = int(sys.argv[idx + 1])
        except (IndexError, ValueError):
            print("❌  Geef een getal op na --limiet, bijv.: --limiet 50")
            sys.exit(1)

    if droogloop:
        print("🔍  DROOGLOOP — er worden geen sleutelwoorden geschreven\n")

    fotos = haal_fotos_op()

    if limiet:
        fotos = fotos[:limiet]
        print(f"ℹ️   Limiet ingesteld op {limiet} foto's.\n")

    totaal        = len(fotos)
    verwerkt      = 0
    overgeslagen  = 0
    fouten        = 0
    geocode_cache = {}

    print(f"🏷️   Start verwerking van {totaal} foto's …\n")
    start = time.time()

    for i, foto in enumerate(fotos):
        uuid = foto.get("uuid")
        if not uuid:
            overgeslagen += 1
            continue

        sleutelwoorden, geocode_gedaan = bepaal_sleutelwoorden(foto, geocode_cache)

        if not sleutelwoorden:
            overgeslagen += 1
        elif droogloop:
            naam = foto.get("original_filename") or uuid
            print(f"  [{i+1}/{totaal}] {naam}")
            print(f"         → {', '.join(sleutelwoorden)}")
            verwerkt += 1
        else:
            succes, fout = voeg_sleutelwoorden_toe(uuid, sleutelwoorden)
            if succes:
                verwerkt += 1
            else:
                fouten += 1
                if fout:
                    print(f"  ⚠️  [{i+1}] Fout bij {uuid}: {fout}")

        if (i + 1) % 100 == 0:
            verstreken = time.time() - start
            tempo = (i + 1) / verstreken
            resterend = (totaal - i - 1) / tempo
            print(f"  ⏱️  {i+1}/{totaal} — ~{resterend/60:.0f} min. resterend")

        if geocode_gedaan:
            time.sleep(GEOCODE_VERTRAGING)

    print()
    print("─" * 50)
    print(f"✅  Verwerkt:      {verwerkt}")
    print(f"⏭️   Overgeslagen:  {overgeslagen}  (geen metadata)")
    print(f"❌  Fouten:         {fouten}")
    print(f"🗺️   Geocode-cache: {len(geocode_cache)} unieke locaties")
    print(f"⏱️   Totale tijd:   {(time.time()-start)/60:.1f} minuten")
    print()
    if not droogloop:
        print("🎉  Klaar! Herstart de Foto's-app om alle sleutelwoorden te zien.")
    else:
        print("Droogloop voltooid. Draai zonder --droogloop om écht te schrijven.")


if __name__ == "__main__":
    main()
