"""
Analyse: hoeveel foto's zonder GPS kunnen worden aangevuld via tijdvenster-interpolatie?
Droogloop — schrijft niets naar de bibliotheek.
"""

import osxphotos
from datetime import timedelta
from math import radians, cos, sin, asin, sqrt

MAX_TIJDVENSTER = timedelta(minutes=15)
MAX_AFSTAND_METER = 500


def haversine(lat1, lon1, lat2, lon2):
    """Afstand in meters tussen twee GPS-coördinaten."""
    R = 6_371_000
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * R * asin(sqrt(a))


def main():
    print("Bibliotheek laden...")
    db = osxphotos.PhotosDB()

    alle_fotos = db.photos()
    print(f"Totaal foto's geladen: {len(alle_fotos)}")

    # Splits in met en zonder GPS, filter op foto's met datum
    met_gps = []
    zonder_gps = []

    for foto in alle_fotos:
        if foto.date is None:
            continue
        if foto.location and foto.location[0] is not None:
            met_gps.append(foto)
        else:
            zonder_gps.append(foto)

    print(f"Met GPS:    {len(met_gps):>6}")
    print(f"Zonder GPS: {len(zonder_gps):>6}")
    print()

    # Sorteer op datum voor efficiënt zoeken
    met_gps.sort(key=lambda f: f.date)
    zonder_gps.sort(key=lambda f: f.date)

    gps_datums = [f.date for f in met_gps]

    oplosbaar = 0
    niet_oplosbaar = 0
    te_ver_weg = 0

    for foto in zonder_gps:
        datum = foto.date

        # Zoek dichtstbijzijnde GPS-foto VOOR deze foto
        voor_idx = None
        for i in range(len(gps_datums) - 1, -1, -1):
            if gps_datums[i] <= datum:
                voor_idx = i
                break

        # Zoek dichtstbijzijnde GPS-foto NA deze foto
        na_idx = None
        for i in range(len(gps_datums)):
            if gps_datums[i] >= datum:
                na_idx = i
                break

        if voor_idx is None and na_idx is None:
            niet_oplosbaar += 1
            continue

        # Controleer tijdvenster
        voor_ok = (
            voor_idx is not None
            and (datum - gps_datums[voor_idx]) <= MAX_TIJDVENSTER
        )
        na_ok = (
            na_idx is not None
            and (gps_datums[na_idx] - datum) <= MAX_TIJDVENSTER
        )

        if not voor_ok and not na_ok:
            niet_oplosbaar += 1
            continue

        # Bepaal kandidaat-locatie (voorkeur: beide kanten → controleer afstand)
        if voor_ok and na_ok:
            voor_foto = met_gps[voor_idx]
            na_foto = met_gps[na_idx]
            lat1, lon1 = voor_foto.location
            lat2, lon2 = na_foto.location
            afstand = haversine(lat1, lon1, lat2, lon2)
            if afstand <= MAX_AFSTAND_METER:
                oplosbaar += 1
            else:
                te_ver_weg += 1
        elif voor_ok:
            oplosbaar += 1
        else:
            oplosbaar += 1

    print("=== Resultaat droogloop ===")
    print(f"Oplosbaar via tijdvenster (15 min, <500m):  {oplosbaar:>6}")
    print(f"GPS-ankers te ver uit elkaar (reisdag etc): {te_ver_weg:>6}")
    print(f"Geen GPS-anker in de buurt:                 {niet_oplosbaar:>6}")
    print(f"Totaal zonder GPS:                          {len(zonder_gps):>6}")
    print()
    pct = oplosbaar / len(zonder_gps) * 100 if zonder_gps else 0
    print(f"Potentieel te verbeteren: {pct:.1f}% van de foto's zonder GPS")


if __name__ == "__main__":
    main()
