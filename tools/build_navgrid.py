"""Génère static/sr_nav.json (murs et buissons de la Faille de l'invocateur) depuis un fichier navgrid du jeu.

Source : CommunityDragon, `levels/map11/aipath.aimesh_ngrid` (format décrit par la communauté : en-tête v7, cellules de
48 octets, puis un tableau de drapeaux « vision/pathing » par cellule : bit 2 = mur ; le bit 1 = buisson n'est pas gardé).
Seul le patch 8.2 est publié chez CommunityDragon : la carte a changé depuis (jungle), c'est une approximation.

Usage : python tools/build_navgrid.py [chemin du .aimesh_ngrid]   (sans argument, le fichier est téléchargé)
Sortie : une ligne par rangée de cellules (de y croissant), un caractère par cellule de 50 unités :
         '0' praticable, '1' mur (y compris les cellules de structures, même détruites).
"""
import json
import os
import struct
import sys
import urllib.request

URL = "https://raw.communitydragon.org/8.2/levels/map11/aipath.aimesh_ngrid"
OUT = os.path.join(os.path.dirname(__file__), "..", "static", "sr_nav.json")
CELL = struct.Struct("<fHfHfIhhffIfhhhh")  # 48 octets (version 7)
WALL = 0x2


def main():
    if len(sys.argv) > 1:
        raw = open(sys.argv[1], "rb").read()
    else:
        with urllib.request.urlopen(URL, timeout=120) as resp:
            raw = resp.read()
    major = raw[0]
    if major != 7 or CELL.size != 48:
        raise SystemExit(f"Format inattendu (version {major}) : ce script ne lit que la version 7.")
    min_x, _, min_z = struct.unpack_from("<3f", raw, 3)
    cell, nx, nz = struct.unpack_from("<fII", raw, 27)
    n, start = nx * nz, 39
    flags_at = start + n * CELL.size  # premier tableau de uint16 après les cellules
    if len(raw) < flags_at + 2 * n:
        raise SystemExit("Fichier tronqué.")
    flags = struct.unpack_from(f"<{n}H", raw, flags_at)
    rows = []
    for j in range(nz):
        row = flags[j * nx:(j + 1) * nx]
        rows.append("".join("1" if f & WALL else "0" for f in row))
    out = {"source": URL, "patch": "8.2", "cell": cell, "x0": min_x, "y0": min_z, "nx": nx, "ny": nz, "rows": rows}
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(out, fh, separators=(",", ":"))
    text = "".join(rows)
    print(f"{nx}×{nz} cellules de {cell:g} unités ; murs {text.count('1')}")


if __name__ == "__main__":
    main()
