import osxphotos

db = osxphotos.PhotosDB()

fotos = [f for f in db.photos() if "_UNKNOWN_" in f.persons]
print(f"Fotos met minstens 1 onbekend gezicht: {len(fotos)}")

alleen_onbekend = [f for f in fotos if all(p == "_UNKNOWN_" for p in f.persons)]
mix = [f for f in fotos if any(p != "_UNKNOWN_" for p in f.persons)]

print(f"Alleen onbekenden (waarschijnlijk vreemden): {len(alleen_onbekend)}")
print(f"Mix van bekenden + onbekenden (interessant): {len(mix)}")

print()
print("Top albums met mix-fotos:")
album_counts = {}
for f in mix:
    for a in f.albums:
        album_counts[a] = album_counts.get(a, 0) + 1
for album, count in sorted(album_counts.items(), key=lambda x: -x[1])[:20]:
    print(f"  {count:4d}  {album}")
