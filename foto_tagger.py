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
  python3 foto_tagger.py              # verwerk alle foto's (hervat automatisch)
  python3 foto_tagger.py --droogloop  # toon wat er gedaan zou worden, schrijf niets
  python3 foto_tagger.py --limiet 50  # verwerk maximaal 50 foto's (testen)
  python3 foto_tagger.py --herstel    # wis voortgang en begin opnieuw
  python3 foto_tagger.py --batch-grootte 200  # kleinere batches bij instabiele verbinding

Verbeteringen t.o.v. vorige versie:
  - Batch-verwerking: 500 foto's per osascript-aanroep i.p.v. 1 → Foto's-dock
    springt niet meer, verbinding blijft stabiel
  - Voortgangsopslag in data/voortgang.json → hervatbaar na onderbreking
  - Automatisch overslaan van al-verwerkte foto's bij herstart
  - Retry-loop voor incidentele fouten na de hoofdverwerking
"""

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime

# ─── Instellingen ────────────────────────────────────────────────────────────

OSXPHOTOS_BIN      = "osxphotos"   # of volledig pad: "/Users/markeijbaard/.local/bin/osxphotos"
GEOCODE_VERTRAGING = 1.1           # seconden tussen Nominatim-verzoeken (max 1/sec)
GEOCODE_PRECISIE   = 2             # decimalen voor cache-sleutel (~1 km nauwkeurigheid)
USER_AGENT         = "ApplePhotoOrganizer/1.0 (claude@mark.eijbaard.nl)"
BATCH_GROOTTE      = 500           # foto's per osascript-aanroep
VOORTGANG_BESTAND  = "data/voortgang.json"

PREFIX_JAAR   = "jaar"
PREFIX_MAAND  = "maand"
PREFIX_CAMERA = "camera"
PREFIX_STAD   = "stad"
PREFIX_LAND   = "land"

# ─── Cameranaam opschonen ─────────────────────────────────────────────────────

_MERK_NORMALISATIE = {
    "EASTMAN KODAK COMPANY":      "Kodak",
    "KODAK":                      "Kodak",
    "CANON":                      "Canon",
    "PANASONIC":                  "Panasonic",
    "CASIO COMPUTER CO.,LTD":     "Casio",
    "CASIO":                      "Casio",
    "NIKON CORPORATION":          "Nikon",
    "NIKON":                      "Nikon",
    "SONY":                       "Sony",
    "FUJIFILM":                   "Fujifilm",
    "FUJI PHOTO FILM CO., LTD.":  "Fujifilm",
    "OLYMPUS IMAGING CORP.":      "Olympus",
    "OLYMPUS":                    "Olympus",
    "APPLE":                      "Apple",
    "SAMSUNG":                    "Samsung",
    "HUAWEI":                     "Huawei",
    "MOTOROLA":                   "Motorola",
    "LG ELECTRONICS":             "LG",
    "LG":                         "LG",
    "GOOGLE":                     "Google",
    "LEICA":                      "Leica",
    "PENTAX":                     "Pentax",
    "SIGMA":                      "Sigma",
    "RICOH":                      "Ricoh",
    "GOPRO":                      "GoPro",
    "DJI":                        "DJI",
}

_GENERIEKE_PATRONEN = [
    r"\bZOOM\s+DIGITAL\s+CAMERA\b",
    r"\bDIGITAL\s+STILL\s+CAMERA\b",
    r"\bDIGITAL\s+CAMERA\b",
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
      "Apple"                 + "iPhone SE"                         → "Apple iPhone SE"
    """
    merk  = merk_raw.strip()
    model = model_raw.strip()

    if not merk and not model:
        return ""

    merk_upper = merk.upper()
    schoon_merk = None
    for lang, kort in sorted(_MERK_NORMALISATIE.items(), key=lambda x: -len(x[0])):
        if lang in merk_upper:
            schoon_merk = kort
            break
    if schoon_merk is None:
        schoon_merk = merk.title()

    schoon_model = model
    schoon_model = re.sub(re.escape(merk), "", schoon_model, flags=re.IGNORECASE)
    for woord in merk.split():
        if len(woord) > 2:
            schoon_model = re.sub(rf"\b{re.escape(woord)}\b", "", schoon_model, flags=re.IGNORECASE)
    schoon_model = re.sub(rf"\b{re.escape(schoon_merk)}\b", "", schoon_model, flags=re.IGNORECASE)

    for patroon in _GENERIEKE_PATRONEN:
        schoon_model = re.sub(patroon, "", schoon_model, flags=re.IGNORECASE)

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

import urllib.error
import urllib.request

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


# ─── Voortgang bijhouden ──────────────────────────────────────────────────────

def laad_voortgang() -> set:
    """Laad al verwerkte UUIDs uit het voortgangsbestand."""
    try:
        with open(VOORTGANG_BESTAND, encoding="utf-8") as f:
            data = json.load(f)
            return set(data.get("verwerkt", []))
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def sla_voortgang_op(verwerkte_uuids: set):
    """Schrijf verwerkte UUIDs naar voortgangsbestand."""
    os.makedirs("data", exist_ok=True)
    with open(VOORTGANG_BESTAND, "w", encoding="utf-8") as f:
        json.dump(
            {
                "verwerkt": list(verwerkte_uuids),
                "totaal": len(verwerkte_uuids),
                "bijgewerkt": datetime.now().isoformat(),
            },
            f,
            indent=2,
        )


# ─── Batch-verwerking via AppleScript ────────────────────────────────────────

def verwerk_batch(batch: list[dict]) -> dict:
    """
    Verwerk een batch foto's via één AppleScript-aanroep.

    Voordelen t.o.v. één aanroep per foto:
      - Foto's-verbinding blijft open → geen 'Ongeldige verbinding (-2700)'
      - Dock-icoon springt één keer i.p.v. N keer
      - Overhead van subprocess.run() × N → × 1

    batch : list van {"uuid": str, "sleutelwoorden": [str, ...]}
    returns: {uuid: True} bij succes, {uuid: "foutmelding"} bij fout
    """
    pid = os.getpid()
    resultaat_pad = f"/tmp/foto_tagger_result_{pid}.txt"
    script_pad    = f"/tmp/foto_tagger_script_{pid}.applescript"

    # Bouw AppleScript-lijst-literal
    # Elke entry: {"UUID", {"kw1", "kw2", ...}}
    items_as = []
    for item in batch:
        uuid = item["uuid"].replace('"', "").replace("\\", "")
        kws  = [kw.replace('"', "").replace("\\", "") for kw in item["sleutelwoorden"]]
        kw_as = "{" + ", ".join(f'"{kw}"' for kw in kws) + "}"
        items_as.append(f'{{"{uuid}", {kw_as}}}')

    batch_as = "{" + ", ".join(items_as) + "}"

    # Schrijf resultaat via 'open for access' — robuuster dan stdout
    script = f"""\
tell application "Photos"
\tset batchData to {batch_as}
\tset resultaatPad to "{resultaat_pad}"
\tset fileRef to open for access POSIX file resultaatPad with write permission
\tset eof of fileRef to 0
\ttry
\t\trepeat with huidigItem in batchData
\t\t\tset huidigeUUID to item 1 of huidigItem
\t\t\tset nieuweKW to item 2 of huidigItem
\t\t\ttry
\t\t\t\tset deFoto to media item id huidigeUUID
\t\t\t\tset huidigeSleutelwoorden to keywords of deFoto
\t\t\t\tif huidigeSleutelwoorden is missing value then set huidigeSleutelwoorden to {{}}
\t\t\t\tset gecombineerdKW to huidigeSleutelwoorden
\t\t\t\trepeat with nieuw in nieuweKW
\t\t\t\t\tif nieuw is not in gecombineerdKW then
\t\t\t\t\t\tset gecombineerdKW to gecombineerdKW & {{nieuw}}
\t\t\t\t\tend if
\t\t\t\tend repeat
\t\t\t\tset keywords of deFoto to gecombineerdKW
\t\t\t\twrite ("OK" & tab & huidigeUUID & linefeed) to fileRef
\t\t\ton error errMsg
\t\t\t\twrite ("FOUT" & tab & huidigeUUID & tab & errMsg & linefeed) to fileRef
\t\t\tend try
\t\tend repeat
\ton error batchErr
\t\twrite ("BATCH_FOUT" & tab & batchErr & linefeed) to fileRef
\tend try
\tclose access fileRef
end tell
"""

    # Script naar temp-bestand → voorkomt problemen met cmd-line lengtelimiet
    with open(script_pad, "w", encoding="utf-8") as f:
        f.write(script)

    # Verwijder eventueel oud resultaatbestand
    try:
        os.unlink(resultaat_pad)
    except FileNotFoundError:
        pass

    try:
        proc = subprocess.run(
            ["osascript", script_pad],
            capture_output=True,
            text=True,
            timeout=600,
        )
    finally:
        try:
            os.unlink(script_pad)
        except OSError:
            pass

    if proc.returncode != 0:
        # Hele batch mislukt (bijv. Photos-app niet open)
        fout = proc.stderr.strip() or "osascript returncode != 0"
        try:
            os.unlink(resultaat_pad)
        except OSError:
            pass
        return {item["uuid"]: fout for item in batch}

    # Lees resultaatbestand
    resultaten: dict = {}
    try:
        with open(resultaat_pad, encoding="utf-8") as f:
            for lijn in f:
                lijn = lijn.rstrip("\n\r")
                if not lijn:
                    continue
                parts = lijn.split("\t", 2)
                if parts[0] == "OK" and len(parts) >= 2:
                    resultaten[parts[1]] = True
                elif parts[0] == "FOUT" and len(parts) >= 2:
                    resultaten[parts[1]] = parts[2] if len(parts) > 2 else "onbekende fout"
                elif parts[0] == "BATCH_FOUT":
                    # Gedeeltelijke batch-fout: markeer alle onbekende items als mislukt
                    fout_msg = parts[1] if len(parts) > 1 else "batch-fout"
                    for item in batch:
                        if item["uuid"] not in resultaten:
                            resultaten[item["uuid"]] = fout_msg
        os.unlink(resultaat_pad)
    except FileNotFoundError:
        pass  # resultaatbestand niet aangemaakt → alle items als fout markeren

    # Vul ontbrekende resultaten aan
    for item in batch:
        if item["uuid"] not in resultaten:
            resultaten[item["uuid"]] = "geen resultaat ontvangen"

    return resultaten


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

    # Camera (uit EXIF)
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
    droogloop    = "--droogloop"    in sys.argv
    herstel      = "--herstel"      in sys.argv
    limiet       = None
    verder_vanaf = 0
    batch_grootte = BATCH_GROOTTE

    if "--limiet" in sys.argv:
        idx = sys.argv.index("--limiet")
        try:
            limiet = int(sys.argv[idx + 1])
        except (IndexError, ValueError):
            print("❌  Geef een getal op na --limiet, bijv.: --limiet 50")
            sys.exit(1)

    if "--verder-vanaf" in sys.argv:
        idx = sys.argv.index("--verder-vanaf")
        try:
            verder_vanaf = int(sys.argv[idx + 1])
        except (IndexError, ValueError):
            print("❌  Geef een getal op na --verder-vanaf, bijv.: --verder-vanaf 3230")
            sys.exit(1)

    if "--batch-grootte" in sys.argv:
        idx = sys.argv.index("--batch-grootte")
        try:
            batch_grootte = int(sys.argv[idx + 1])
        except (IndexError, ValueError):
            print("❌  Geef een getal op na --batch-grootte, bijv.: --batch-grootte 200")
            sys.exit(1)

    if droogloop:
        print("🔍  DROOGLOOP — er worden geen sleutelwoorden geschreven\n")

    if herstel:
        try:
            os.unlink(VOORTGANG_BESTAND)
            print("🔄  Voortgang gewist — begin opnieuw.\n")
        except FileNotFoundError:
            pass

    fotos = haal_fotos_op()

    # Voortgang laden (overgeslagen in droogloop)
    al_verwerkt: set = set() if droogloop else laad_voortgang()

    if al_verwerkt:
        print(f"📌  {len(al_verwerkt)} foto's eerder verwerkt (laden voortgang).")
        print(f"    Gebruik --herstel om opnieuw te beginnen.\n")

    # Filter al-verwerkte foto's
    te_verwerken = [f for f in fotos if f.get("uuid") and f["uuid"] not in al_verwerkt]

    if verder_vanaf:
        te_verwerken = te_verwerken[verder_vanaf:]
        print(f"ℹ️   Hervat vanaf index {verder_vanaf} ({len(te_verwerken)} resterend).\n")

    if limiet:
        te_verwerken = te_verwerken[:limiet]
        print(f"ℹ️   Limiet: {limiet} foto's.\n")

    totaal = len(te_verwerken)
    print(f"🏷️   Te verwerken: {totaal} foto's in batches van {batch_grootte} …\n")
    start = time.time()

    geocode_cache: dict = {}
    verwerkt     = 0
    overgeslagen = 0
    fouten_lijst: list[tuple] = []   # (uuid, foutmelding)

    for batch_start in range(0, totaal, batch_grootte):
        batch_fotos = te_verwerken[batch_start : batch_start + batch_grootte]

        # Sleutelwoorden bepalen voor deze batch
        batch = []
        for foto in batch_fotos:
            uuid = foto.get("uuid")
            if not uuid:
                overgeslagen += 1
                continue
            sleutelwoorden, geocode_gedaan = bepaal_sleutelwoorden(foto, geocode_cache)
            if geocode_gedaan:
                time.sleep(GEOCODE_VERTRAGING)
            if sleutelwoorden:
                batch.append({"uuid": uuid, "sleutelwoorden": sleutelwoorden})
            else:
                overgeslagen += 1

        if not batch:
            continue

        if droogloop:
            for item in batch:
                foto = next((f for f in batch_fotos if f.get("uuid") == item["uuid"]), {})
                naam = foto.get("original_filename") or item["uuid"]
                print(f"  {naam}")
                print(f"     → {', '.join(item['sleutelwoorden'])}")
            verwerkt += len(batch)
        else:
            resultaten = verwerk_batch(batch)
            for uuid, resultaat in resultaten.items():
                if resultaat is True:
                    verwerkt += 1
                    al_verwerkt.add(uuid)
                else:
                    fouten_lijst.append((uuid, resultaat))

            # Voortgang opslaan na elke batch
            sla_voortgang_op(al_verwerkt)

        # Voortgangsmelding
        gedaan     = batch_start + len(batch_fotos)
        verstreken = time.time() - start
        tempo      = gedaan / verstreken if verstreken > 0 else 1
        resterend  = (totaal - gedaan) / tempo
        print(f"  ⏱️  {gedaan}/{totaal} — ~{resterend / 60:.0f} min. resterend")

    # ── Retry: individuele herpoging voor mislukte foto's ──────────────────────
    if fouten_lijst and not droogloop:
        print(f"\n🔁  {len(fouten_lijst)} fouten — individueel opnieuw proberen …")
        herstart_verwerkt = 0
        blijvende_fouten  = []

        for uuid, _fout in fouten_lijst:
            foto = next((f for f in te_verwerken if f.get("uuid") == uuid), None)
            if not foto:
                blijvende_fouten.append((uuid, "foto niet meer gevonden"))
                continue
            sleutelwoorden, _ = bepaal_sleutelwoorden(foto, geocode_cache)
            if not sleutelwoorden:
                blijvende_fouten.append((uuid, "geen sleutelwoorden"))
                continue

            resultaten = verwerk_batch([{"uuid": uuid, "sleutelwoorden": sleutelwoorden}])
            if resultaten.get(uuid) is True:
                al_verwerkt.add(uuid)
                verwerkt += 1
                herstart_verwerkt += 1
            else:
                blijvende_fouten.append((uuid, resultaten.get(uuid, "onbekend")))

        if herstart_verwerkt:
            sla_voortgang_op(al_verwerkt)
            print(f"  ✅  {herstart_verwerkt} foto's alsnog verwerkt.")

        fouten_lijst = blijvende_fouten

    # ── Samenvatting ───────────────────────────────────────────────────────────
    print()
    print("─" * 50)
    print(f"✅  Verwerkt:       {verwerkt}")
    print(f"⏭️   Overgeslagen:   {overgeslagen}  (geen metadata)")
    print(f"❌  Blijvende fouten: {len(fouten_lijst)}")
    print(f"🗺️   Geocode-cache:  {len(geocode_cache)} unieke locaties")
    print(f"⏱️   Totale tijd:    {(time.time() - start) / 60:.1f} minuten")
    print()

    if fouten_lijst:
        print(f"⚠️  Blijvende fouten ({len(fouten_lijst)}):")
        for uuid, fout in fouten_lijst[:10]:
            print(f"   {uuid}: {fout}")
        if len(fouten_lijst) > 10:
            print(f"   … en {len(fouten_lijst) - 10} meer")
        print()

    if not droogloop:
        print("🎉  Klaar! Herstart de Foto's-app om alle sleutelwoorden te zien.")
        if al_verwerkt:
            print(f"    Voortgang opgeslagen in {VOORTGANG_BESTAND}")
    else:
        print("Droogloop voltooid. Draai zonder --droogloop om écht te schrijven.")


if __name__ == "__main__":
    main()
