"""
Apple Foto Organiseer — lokale Flask-app
Tabblad 1: Album-geocoding (locatie toewijzen aan foto's zonder GPS)
Tabblad 2: Gezichten benoemen (volgt later)
"""

import json
import re
import threading
from pathlib import Path

import osxphotos
import requests as req
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

_db = None
_albums_cache = None
_loading = True
_error = None

DATA_FILE = Path(__file__).parent / "data" / "confirmed_locations.json"


# ---------------------------------------------------------------------------
# Bibliotheek laden (in achtergrond-thread zodat de app direct start)
# ---------------------------------------------------------------------------

def _load_library():
    global _db, _albums_cache, _loading, _error
    try:
        _db = osxphotos.PhotosDB()
        albums = []
        for album in _db.album_info:
            fotos = album.photos
            zonder_gps = [
                f for f in fotos
                if not f.location or f.location[0] is None
            ]
            if zonder_gps:
                albums.append({
                    "title": album.title,
                    "total": len(fotos),
                    "without_gps": len(zonder_gps),
                })
        albums.sort(key=lambda x: -x["without_gps"])
        _albums_cache = albums
    except Exception as e:
        _error = str(e)
    finally:
        _loading = False


threading.Thread(target=_load_library, daemon=True).start()


# ---------------------------------------------------------------------------
# Hulpfuncties
# ---------------------------------------------------------------------------

def _load_confirmed() -> dict:
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {}


def _save_confirmed(data: dict):
    DATA_FILE.parent.mkdir(exist_ok=True)
    DATA_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def _clean_query(title: str) -> str:
    """Strip jaren en generieke woorden zodat Nominatim een betere kans heeft."""
    result = re.sub(r"\b\d{4}\b", "", title)
    stop_words = (
        r"mei|september|oktober|november|december|januari|februari|maart|april|juni|juli|augustus"
        r"|F1|Tour|Vakantie|Weekendje|Weekend|Vrijgezellenfeest|Solexrace|Schoolfotograaf"
        r"|Feestje|Trouwerij|Afscheidsrit|Reünie"
    )
    result = re.sub(rf"\b({stop_words})\b", "", result, flags=re.IGNORECASE)
    return " ".join(result.split()).strip()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("albums.html")


@app.route("/api/status")
def api_status():
    return jsonify({"loading": _loading, "error": _error})


@app.route("/api/albums")
def api_albums():
    if _loading:
        return jsonify({"loading": True})
    confirmed = _load_confirmed()
    result = []
    for a in _albums_cache:
        status = confirmed.get(a["title"], {}).get("status", "pending")
        result.append({**a, "status": status})
    return jsonify(result)


@app.route("/api/geocode")
def api_geocode():
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify({"results": [], "query": ""})

    clean = _clean_query(query)
    if not clean:
        return jsonify({"results": [], "query": query})

    try:
        resp = req.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": clean, "format": "json", "limit": 4, "addressdetails": 1},
            headers={"User-Agent": "ApplePhotoOrganizer/1.0 (claude@mark.eijbaard.nl)"},
            timeout=6,
        )
        return jsonify({"results": resp.json(), "query": clean})
    except Exception as e:
        return jsonify({"error": str(e), "results": []})


@app.route("/api/confirm", methods=["POST"])
def api_confirm():
    data = request.get_json()
    confirmed = _load_confirmed()
    title = data["album"]

    if data.get("skip"):
        confirmed[title] = {"status": "skipped"}
    else:
        confirmed[title] = {
            "status": "confirmed",
            "lat": data["lat"],
            "lon": data["lon"],
            "name": data["name"],
        }
    _save_confirmed(confirmed)

    # Update cache
    if _albums_cache:
        for a in _albums_cache:
            if a["title"] == title:
                a["status"] = confirmed[title]["status"]
                break

    return jsonify({"ok": True})


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("Foto Organiseer draait op http://localhost:5001")
    app.run(host="127.0.0.1", port=5001, debug=False)
