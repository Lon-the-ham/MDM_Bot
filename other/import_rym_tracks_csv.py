"""imports the RYM track lengths of a CSV made by transfer_rym_tracks.py --csv into fm.db's info_tracks (rym_duration_sec)

needs only Python 3 and the CSV (no bot packages, no source database): the keys are already in the CSV, worked out with the bot's key functions and artist aliases
run from the repository root while the bot is stopped (the script writes in batches, but a running bot writes to fm.db as well), ideally after a backup of fm.db:
    python3 other/import_rym_tracks_csv.py                              dry run: only counts what would be imported
    python3 other/import_rym_tracks_csv.py --write                      imports
    python3 other/import_rym_tracks_csv.py --csv path/to/file.csv       other CSV (default temp/rym_tracks.csv)

per track: a row of the album in info_tracks (created if missing, the lengths of the other services stay) with rym_duration_sec,
per album: the marker row (track_key ''), so its track list counts as looked up and the automatic music info fetch doesn't treat it as due again only for that
nothing is deleted; running it twice gives the same result"""
from __future__ import annotations # (type hints like tuple[dict, dict] also on Python before 3.9)

import argparse
import csv
import os
import sqlite3
import sys

FM_DB            = "databases/music/fm.db"
BATCH            = 1000        # albums per transaction
TRACK_LENGTH_MAX = 3 * 60 * 60 # as in utl_music_info: longer 'tracks' (whole concerts, mixes, errors) aren't saved
COLUMNS          = ["artist", "album", "track", "seconds", "artist_key", "album_key", "track_key"]



def read_csv(path: str) -> tuple[dict, dict]:
    """(artist_key, album_key) -> (artist name, album name, [(track name, track key, seconds)]) and counts of the left out lines"""
    albums, counts = {}, {"lines": 0, "without keys": 0, "without usable length": 0, "same track twice": 0}
    with open(path, encoding="utf-8-sig", newline="") as file:
        reader  = csv.DictReader(file)
        missing = [column for column in COLUMNS if column not in (reader.fieldnames or [])]
        if missing:
            sys.exit(f"The CSV lacks the columns {', '.join(missing)} (made by transfer_rym_tracks.py --csv?)")
        for line in reader:
            counts["lines"] += 1
            artist_key, album_key, track_key = (line[c].strip() for c in ["artist_key", "album_key", "track_key"])
            if not (artist_key and album_key and track_key):
                counts["without keys"] += 1
                continue
            seconds = int(line["seconds"]) if line["seconds"].strip().isdigit() else 0
            if not 0 < seconds <= TRACK_LENGTH_MAX:
                counts["without usable length"] += 1
                continue
            album = albums.setdefault((artist_key, album_key), (line["artist"], line["album"], []))
            if any(key == track_key for _, key, _ in album[2]):
                counts["same track twice"] += 1
                continue
            album[2].append((line["track"], track_key, seconds))
    return albums, counts



def main() -> None:
    parser = argparse.ArgumentParser(description="RYM track lengths of a transfer_rym_tracks.py CSV into fm.db")
    parser.add_argument("--csv", default="temp/rym_tracks.csv")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    for path in [args.csv, FM_DB]:
        if not os.path.isfile(path):
            sys.exit(f"Missing {path} (run from the repository root, copy the CSV there or give its path with --csv)")

    albums, counts = read_csv(args.csv)
    print(f"CSV: {args.csv}")
    for name, count in counts.items():
        print(f"  {name}: {count:,}")

    con = sqlite3.connect(FM_DB if args.write else f"file:{FM_DB}?mode=ro", uri=not args.write, timeout=30)
    existing = {(str(a), str(b), str(t)): rym for a, b, t, rym in con.execute("SELECT artist_key, album_key, track_key, rym_duration_sec FROM info_tracks")}
    tracks   = [(a, b, key, seconds) for (a, b), (_, _, found) in albums.items() for _, key, seconds in found]
    print(f"albums: {len(albums):,} ({sum((a, b, '') not in existing for a, b in albums):,} get the track list marker, the others have it already)")
    print(f"track lengths: {len(tracks):,} ({sum((a, b, t) not in existing for a, b, t, _ in tracks):,} new track rows, "
          f"{sum(existing.get((a, b, t)) == s for a, b, t, s in tracks):,} already saved with this length)")
    if not args.write:
        print("dry run: nothing written (use --write to import)")
        return

    items = list(albums.items())
    for i in range(0, len(items), BATCH):
        for (artist_key, album_key), (artist, album, found) in items[i:i+BATCH]:
            for name, track_key, seconds in [("", "", 0)] + found:
                con.execute("""INSERT INTO info_tracks (artist_key, album_key, track_key, ambiguity_id, album_extra, track_extra, artist_full, album_full, track_full)
                               SELECT ?, ?, ?, 0, '', '', ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM info_tracks WHERE artist_key = ? AND album_key = ? AND track_key = ?)""",
                            (artist_key, album_key, track_key, artist, album, name, artist_key, album_key, track_key))
                if track_key:
                    con.execute("UPDATE info_tracks SET rym_duration_sec = ? WHERE artist_key = ? AND album_key = ? AND track_key = ?", (seconds, artist_key, album_key, track_key))
        con.commit()
        print(f"  {min(i + BATCH, len(items)):,} of {len(items):,} albums saved", flush=True)
    con.close()
    print("done")



if __name__ == "__main__":
    main()
