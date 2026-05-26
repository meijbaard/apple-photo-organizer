#!/usr/bin/env swift
// apply_locations.swift
// Schrijft bevestigde GPS-locaties terug naar Apple Foto's via PhotoKit.
// Gebruik: swift apply_locations.swift

import CoreLocation
import Foundation
import Photos

// ---------------------------------------------------------------------------
// JSON inlezen
// ---------------------------------------------------------------------------

struct LocationConfig: Decodable {
    let status: String
    let lat: Double?
    let lon: Double?
    let name: String?
}

let workDir = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
let jsonURL = workDir.appendingPathComponent("data/confirmed_locations.json")

guard let jsonData = try? Data(contentsOf: jsonURL),
      let configs = try? JSONDecoder().decode([String: LocationConfig].self, from: jsonData)
else {
    print("❌  Kan data/confirmed_locations.json niet lezen.")
    exit(1)
}

let confirmed = configs.filter { $0.value.status == "confirmed" && $0.value.lat != nil }
print("Bevestigde albums: \(confirmed.count)")
print()

// ---------------------------------------------------------------------------
// Toegang tot Foto's aanvragen
// ---------------------------------------------------------------------------

let authSem = DispatchSemaphore(value: 0)
var authGranted = false

PHPhotoLibrary.requestAuthorization(for: .readWrite) { status in
    authGranted = (status == .authorized || status == .limited)
    authSem.signal()
}
authSem.wait()

guard authGranted else {
    print("❌  Geen toegang tot Fotobibliotheek.")
    print("    Ga naar Systeeminstellingen → Privacy & Beveiliging → Foto's")
    print("    en geef Terminal volledige toegang.")
    exit(1)
}

// ---------------------------------------------------------------------------
// Locaties toepassen per album
// ---------------------------------------------------------------------------

var totalUpdated = 0
var totalSkipped = 0
var albumsNotFound = [String]()

// Sorteer op albumnaam voor consistente volgorde
let sortedAlbums = confirmed.sorted { $0.key < $1.key }

for (albumTitle, config) in sortedAlbums {
    guard let lat = config.lat, let lon = config.lon else { continue }
    let location = CLLocation(latitude: lat, longitude: lon)
    let locationName = config.name ?? "\(lat), \(lon)"

    // Album opzoeken
    let fetchOpts = PHFetchOptions()
    fetchOpts.predicate = NSPredicate(format: "title = %@", albumTitle)
    let collections = PHAssetCollection.fetchAssetCollections(
        with: .album, subtype: .albumRegular, options: fetchOpts)

    guard let collection = collections.firstObject else {
        albumsNotFound.append(albumTitle)
        continue
    }

    // Foto's zonder GPS ophalen
    let allAssets = PHAsset.fetchAssets(in: collection, options: nil)
    var toUpdate: [PHAsset] = []
    allAssets.enumerateObjects { asset, _, _ in
        if asset.location == nil {
            toUpdate.append(asset)
        }
    }

    guard !toUpdate.isEmpty else {
        print("✓  \(albumTitle): alle foto's hebben al GPS")
        continue
    }

    print("→  \(albumTitle)")
    print("   \(toUpdate.count) foto's → \(locationName.prefix(60))")

    let changeSem = DispatchSemaphore(value: 0)

    PHPhotoLibrary.shared().performChanges({
        for asset in toUpdate {
            let req = PHAssetChangeRequest(for: asset)
            req.location = location
        }
    }) { success, error in
        if success {
            totalUpdated += toUpdate.count
            print("   ✓ Gelukt")
        } else {
            let msg = error?.localizedDescription ?? "onbekende fout"
            print("   ✗ Fout: \(msg)")
            totalSkipped += toUpdate.count
        }
        changeSem.signal()
    }

    changeSem.wait()
}

// ---------------------------------------------------------------------------
// Samenvatting
// ---------------------------------------------------------------------------

print()
print("════════════════════════════════")
print("Bijgewerkt:  \(totalUpdated) foto's/video's")
if totalSkipped > 0 {
    print("Mislukt:     \(totalSkipped) foto's/video's")
}
if !albumsNotFound.isEmpty {
    print("Niet gevonden (\(albumsNotFound.count) albums):")
    for title in albumsNotFound {
        print("  - \(title)")
    }
}
print("════════════════════════════════")
