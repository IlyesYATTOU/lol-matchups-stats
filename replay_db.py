"""Stockage de TOUT le contenu des replays importés (page « Parties perso »), séparé des tables du crawler.

  replays               une ligne par fichier (version, durée, métadonnées brutes, en-tête, signature)
  replay_players        les joueurs, avec les colonnes les plus utiles en clair et typées
  replay_stats          TOUS les champs de fin de partie, un par ligne (la liste change à chaque patch)
  replay_events         morts et montées de niveau avec leur heure
  replay_packet_counts  inventaire des paquets réseau par type et par champion
  replay_chunks         les blocs d'origine : le fichier peut être reconstruit à l'octet près et redécodé plus tard
"""
import hashlib
import json
import os
import struct
import time

import db
import rofl
import rofl_payload

SCHEMA = """
CREATE TABLE IF NOT EXISTS replays (
    id              INTEGER PRIMARY KEY,
    sha256          TEXT NOT NULL UNIQUE,
    file_name       TEXT NOT NULL,
    file_size       INTEGER NOT NULL,
    platform        TEXT,               -- d'après le nom du fichier (EUW1-123.rofl), sinon NULL
    game_id         INTEGER,
    game_version    TEXT,
    patch           TEXT,
    game_length_ms  INTEGER NOT NULL,
    last_chunk_id   INTEGER,
    last_keyframe_id INTEGER,
    packets_decoded INTEGER NOT NULL,   -- 1 = tous les blocs de jeu ont été découpés en paquets
    imported_at     INTEGER NOT NULL,
    header          BLOB NOT NULL,
    signature       BLOB NOT NULL,
    metadata_json   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS replay_players (
    replay_id  INTEGER NOT NULL REFERENCES replays(id) ON DELETE CASCADE,
    slot       INTEGER NOT NULL,        -- 0 à 9, ordre du fichier
    puuid      TEXT,
    riot_name  TEXT,
    riot_tag   TEXT,
    champion   TEXT NOT NULL,
    team       INTEGER,                 -- 100 = bleu, 200 = rouge
    position   TEXT,
    win        INTEGER NOT NULL,
    level      INTEGER, kills INTEGER, deaths INTEGER, assists INTEGER, cs INTEGER,
    gold       INTEGER, damage INTEGER, damage_taken INTEGER, vision INTEGER,
    entity_id  INTEGER,                 -- identifiant réseau du champion, s'il a été retrouvé
    PRIMARY KEY (replay_id, slot)
);
CREATE INDEX IF NOT EXISTS idx_replay_players_puuid ON replay_players(puuid);
CREATE INDEX IF NOT EXISTS idx_replay_players_champion ON replay_players(champion);
CREATE TABLE IF NOT EXISTS replay_stats (
    replay_id INTEGER NOT NULL,
    slot      INTEGER NOT NULL,
    name      TEXT NOT NULL,            -- nom du champ tel qu'il est dans le fichier
    value     TEXT NOT NULL,
    PRIMARY KEY (replay_id, slot, name),
    FOREIGN KEY (replay_id, slot) REFERENCES replay_players(replay_id, slot) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS replay_events (
    id        INTEGER PRIMARY KEY,
    replay_id INTEGER NOT NULL REFERENCES replays(id) ON DELETE CASCADE,
    slot      INTEGER NOT NULL,
    kind      TEXT NOT NULL,            -- 'death' ou 'level_up'
    time_s    REAL NOT NULL,            -- secondes depuis le début de la partie
    level     INTEGER,                  -- niveau atteint (level_up)
    packet_id INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_replay_events ON replay_events(replay_id, kind, time_s);
CREATE TABLE IF NOT EXISTS replay_packet_counts (
    replay_id INTEGER NOT NULL REFERENCES replays(id) ON DELETE CASCADE,
    stream    INTEGER NOT NULL,         -- 1 = jeu, 2 = images-clés
    packet_id INTEGER NOT NULL,         -- numéro propre au patch
    slot      INTEGER,                  -- champion concerné ; NULL = autre entité
    packets   INTEGER NOT NULL,
    bytes     INTEGER NOT NULL,
    first_s   REAL,
    last_s    REAL
);
CREATE INDEX IF NOT EXISTS idx_replay_packet_counts ON replay_packet_counts(replay_id, packet_id);
CREATE TABLE IF NOT EXISTS replay_chunks (
    replay_id     INTEGER NOT NULL REFERENCES replays(id) ON DELETE CASCADE,
    seq           INTEGER NOT NULL,     -- ordre dans le fichier
    chunk_id      INTEGER NOT NULL,
    chunk_type    INTEGER NOT NULL,
    stream        INTEGER NOT NULL,
    raw_len       INTEGER NOT NULL,
    compressed    INTEGER NOT NULL,
    record_header BLOB NOT NULL,
    data          BLOB NOT NULL,
    PRIMARY KEY (replay_id, seq)
);
"""


def connect(path):
    conn = db.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def _int(stats, key):
    try:
        return int(stats.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def import_replay(conn, data, file_name):
    """Enregistre un .rofl complet. Renvoie {"replay_id", "new", "deaths", "level_ups", "replay"}.

    Un fichier déjà importé (même contenu) n'est pas enregistré une seconde fois.
    """
    parts = rofl_payload.split_file(data)
    replay = rofl.parse_rofl(data, data, file_name)
    players = replay["players"]
    if not players:
        raise rofl.RoflError("Ce replay ne contient aucune statistique de joueur.")
    sha = hashlib.sha256(data).hexdigest()
    row = conn.execute("SELECT id FROM replays WHERE sha256 = ?", (sha,)).fetchone()
    if row:
        return _summary(conn, row["id"], False, replay)

    analysis = rofl_payload.analyze(parts["records"], [p["stats"] for p in players])
    platform, name_id = rofl.parse_filename(os.path.basename(file_name))
    version = replay["version"]
    meta = parts["metadata"]
    with conn:  # tout ou rien
        replay_id = conn.execute(
            "INSERT INTO replays (sha256, file_name, file_size, platform, game_id, game_version, patch, game_length_ms,"
            " last_chunk_id, last_keyframe_id, packets_decoded, imported_at, header, signature, metadata_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sha, os.path.basename(file_name), len(data), platform, name_id or replay["game_id"], version,
             ".".join(version.split(".")[:2]) if version else None, replay["game_length_ms"],
             meta.get("lastGameChunkId"), meta.get("lastKeyFrameId"), int(analysis["decoded"]), int(time.time()),
             parts["header"], parts["signature"], parts["metadata_raw"])).lastrowid
        base = analysis["entity_base"]
        for slot, p in enumerate(players):
            s = p["stats"]
            conn.execute(
                "INSERT INTO replay_players VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (replay_id, slot, s.get("PUUID") or None, p["name"], p["tag"], p["champion"], _int(s, "TEAM"),
                 p["position"], int(s.get("WIN") == "Win"), _int(s, "LEVEL"), _int(s, "CHAMPIONS_KILLED"),
                 _int(s, "NUM_DEATHS"), _int(s, "ASSISTS"),
                 _int(s, "MINIONS_KILLED") + _int(s, "NEUTRAL_MINIONS_KILLED"), _int(s, "GOLD_EARNED"),
                 _int(s, "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS"), _int(s, "TOTAL_DAMAGE_TAKEN"), _int(s, "VISION_SCORE"),
                 None if base is None else base + slot))
            conn.executemany(
                "INSERT INTO replay_stats VALUES (?,?,?,?)",
                [(replay_id, slot, k, v if isinstance(v, str) else json.dumps(v)) for k, v in s.items()])
        conn.executemany(
            "INSERT INTO replay_events (replay_id, slot, kind, time_s, level, packet_id) VALUES (?,?,?,?,?,?)",
            [(replay_id, e["slot"], e["kind"], e["time"], e["level"], e["packet_id"]) for e in analysis["events"]])
        conn.executemany("INSERT INTO replay_packet_counts VALUES (?,?,?,?,?,?,?,?)",
                         [(replay_id, *r) for r in analysis["packets"]])
        conn.executemany(
            "INSERT INTO replay_chunks VALUES (?,?,?,?,?,?,?,?,?)",
            [(replay_id, i, r["chunk_id"], r["chunk_type"], r["stream"], r["raw_len"], int(r["compressed"]),
              r["header"], r["data"]) for i, r in enumerate(parts["records"])])
    return _summary(conn, replay_id, True, replay)


def _summary(conn, replay_id, new, replay):
    counts = dict(conn.execute("SELECT kind, COUNT(*) FROM replay_events WHERE replay_id = ? GROUP BY kind",
                               (replay_id,)).fetchall())
    return {"replay_id": replay_id, "new": new, "deaths": counts.get("death", 0),
            "level_ups": counts.get("level_up", 0), "replay": replay}


def rebuild_file(conn, replay_id):
    """Reconstruit le .rofl d'origine à partir de la base."""
    r = conn.execute("SELECT header, signature, metadata_json FROM replays WHERE id = ?", (replay_id,)).fetchone()
    meta = r["metadata_json"].encode("utf-8")
    body = b"".join(c["record_header"] + c["data"] for c in conn.execute(
        "SELECT record_header, data FROM replay_chunks WHERE replay_id = ? ORDER BY seq", (replay_id,)))
    return r["header"] + body + r["signature"] + meta + struct.pack("<I", len(meta))
