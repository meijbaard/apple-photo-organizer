"""
Analyse: welke albums bevatten foto's zonder GPS?
Droogloop — schrijft niets naar de bibliotheek.
"""

import osxphotos


def main():
    print("Bibliotheek laden...")
    db = osxphotos.PhotosDB()

    albums = db.album_info
    resultaten = []

    for album in albums:
        fotos = album.photos
        totaal = len(fotos)
        zonder_gps = sum(
            1 for f in fotos
            if not f.location or f.location[0] is None
        )
        met_gps = totaal - zonder_gps

        if zonder_gps > 0:
            pct_zonder = zonder_gps / totaal * 100
            resultaten.append((album.title, totaal, met_gps, zonder_gps, pct_zonder))

    # Sorteer op aantal foto's zonder GPS (groot naar klein)
    resultaten.sort(key=lambda x: -x[3])

    print(f"\n{'Album':<45} {'Totaal':>7} {'Met GPS':>8} {'Geen GPS':>9} {'%':>6}")
    print("-" * 80)
    for titel, totaal, met_gps, zonder_gps, pct in resultaten:
        print(f"{titel:<45} {totaal:>7} {met_gps:>8} {zonder_gps:>9} {pct:>5.0f}%")

    totaal_zonder = sum(r[3] for r in resultaten)
    print("-" * 80)
    print(f"Totaal foto's zonder GPS in albums met ontbrekende locaties: {totaal_zonder}")
    print(f"\n(Let op: foto's kunnen in meerdere albums zitten — dit kunnen dubbelingen zijn)")


if __name__ == "__main__":
    main()
