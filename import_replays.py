"""Import en ligne de commande : python import_replays.py <fichier ou dossier> [...] [--db base.db]"""
import argparse
import glob
import os
import time

import replay_db
import rofl


def main():
    parser = argparse.ArgumentParser(description="Importe des replays .rofl dans la base.")
    parser.add_argument("paths", nargs="+", help="fichiers .rofl ou dossiers")
    parser.add_argument("--db", default=os.environ.get("LOL_DB", "lol_stats.db"))
    args = parser.parse_args()

    files = []
    for path in args.paths:
        files += sorted(glob.glob(os.path.join(path, "*.rofl"))) if os.path.isdir(path) else [path]

    conn = replay_db.connect(args.db)
    failed, start = 0, time.time()
    try:
        for i, path in enumerate(files, 1):
            try:
                with open(path, "rb") as f:
                    res = replay_db.import_replay(conn, f.read(), path)
                state = "importé" if res["new"] else "déjà en base"
                print(f"[{i}/{len(files)}] {os.path.basename(path)} : {state}, {res['deaths']} morts, "
                      f"{res['level_ups']} niveaux")
            except (OSError, rofl.RoflError) as exc:
                failed += 1
                print(f"[{i}/{len(files)}] {os.path.basename(path)} : échec ({exc})")
    finally:
        conn.close()
    print(f"{len(files) - failed} réussi(s), {failed} échec(s), {time.time() - start:.0f} s")


if __name__ == "__main__":
    main()
