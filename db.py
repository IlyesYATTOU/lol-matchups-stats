"""Stockage SQLite des parties et requêtes de matchups."""
import math
import sqlite3
import time
from datetime import datetime

TIMELINE_MINUTES = (5, 10, 15, 20, 25, 30)
EARLY_LIMIT_MS = 15 * 60 * 1000  # frontière « début / fin de partie » pour le KDA

# Rang de palier : la valeur sert aussi de seuil minimum pour les filtres ("Master+" = 1, ...)
TIER_RANK = {"master": 1, "grandmaster": 2, "challenger": 3}
TIER_LABEL = {1: "Master", 2: "Grand Master", 3: "Challenger"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    match_id      TEXT PRIMARY KEY,
    platform      TEXT NOT NULL,
    game_creation INTEGER NOT NULL,
    game_duration INTEGER NOT NULL,
    patch         TEXT NOT NULL,
    max_seed_tier INTEGER NOT NULL      -- palier le plus haut d'un joueur ayant trouvé la partie
);
CREATE TABLE IF NOT EXISTS participants (
    match_id       TEXT NOT NULL,
    participant_id INTEGER NOT NULL,
    team_id        INTEGER NOT NULL,    -- 100 = bleu, 200 = rouge
    team_position  TEXT NOT NULL,       -- TOP, JUNGLE, MIDDLE, BOTTOM, UTILITY ou ''
    champion       TEXT NOT NULL,
    win            INTEGER NOT NULL,
    kills          INTEGER,
    deaths         INTEGER,
    assists        INTEGER,
    cs             INTEGER,
    spell1         INTEGER,             -- sorts d'invocateur (id numérique)
    spell2         INTEGER,
    items          TEXT,                -- "id,id,..." (7 emplacements, 0 = vide) ; NULL = détails pas encore récupérés
    riot_name      TEXT,                -- Riot ID public (nom + tag) ; NULL = pas encore récupéré, '' = indisponible
    riot_tag       TEXT,
    gold_at        TEXT,                -- or total aux minutes TIMELINE_MINUTES, "g5,g10,..." (vide = partie finie avant)
    early_kda      TEXT,                -- "k,d,a" cumulés jusqu'à 15:00 ; NULL = timeline pas récupérée, '' = indisponible
    damage         INTEGER,             -- dégâts infligés aux champions ; NULL = pas récupéré, -1 = indisponible
    PRIMARY KEY (match_id, participant_id)
);
CREATE INDEX IF NOT EXISTS idx_participants_pos ON participants(team_position, champion);
CREATE TABLE IF NOT EXISTS seen_matches (   -- toute partie déjà téléchargée, même ignorée (remake...)
    match_id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS scanned_players (
    puuid      TEXT PRIMARY KEY,
    scanned_at INTEGER NOT NULL
);
"""


def connect(path):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn):
    """Ajoute aux bases existantes les colonnes de détails (sorts, items)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(participants)")}
    for name, typ in (("spell1", "INTEGER"), ("spell2", "INTEGER"), ("items", "TEXT"),
                      ("riot_name", "TEXT"), ("riot_tag", "TEXT"), ("damage", "INTEGER"),
                      ("gold_at", "TEXT"), ("early_kda", "TEXT")):
        if name not in cols:
            conn.execute(f"ALTER TABLE participants ADD COLUMN {name} {typ}")
    conn.commit()


# ---------- écriture (crawler) ----------

def match_platform(match_id):
    """'KR_123' -> 'kr', 'EUW1_123' -> 'euw1' : clé de plateforme Riot déduite de l'identifiant."""
    return match_id.split("_")[0].lower()


def match_exists(conn, match_id):
    return conn.execute("SELECT 1 FROM matches WHERE match_id = ?", (match_id,)).fetchone() is not None


def match_known(conn, match_id):
    """Vrai si la partie a déjà été téléchargée (stockée ou volontairement ignorée) : inutile de la re-télécharger."""
    return (match_exists(conn, match_id)
            or conn.execute("SELECT 1 FROM seen_matches WHERE match_id = ?", (match_id,)).fetchone() is not None)


def mark_match_seen(conn, match_id):
    conn.execute("INSERT OR IGNORE INTO seen_matches VALUES (?)", (match_id,))


def bump_seed_tier(conn, match_id, rank):
    conn.execute(
        "UPDATE matches SET max_seed_tier = MAX(max_seed_tier, ?) WHERE match_id = ?",
        (rank, match_id),
    )


def _participant_values(p):
    cs = p.get("totalMinionsKilled", 0) + p.get("neutralMinionsKilled", 0)
    items = ",".join(str(p.get(f"item{i}", 0)) for i in range(7))
    return (p["participantId"], p["teamId"], p.get("teamPosition") or "", p["championName"], int(p["win"]),
            p["kills"], p["deaths"], p["assists"], cs, p.get("summoner1Id", 0), p.get("summoner2Id", 0), items,
            p.get("riotIdGameName") or p.get("summonerName") or "", p.get("riotIdTagline") or "",
            p.get("totalDamageDealtToChampions", 0))


def insert_match(conn, platform, match_json, seed_rank):
    """Enregistre une partie ranked solo. Renvoie False si elle est ignorée (remake, autre file)."""
    info = match_json["info"]
    if info.get("queueId") != 420 or info.get("gameDuration", 0) < 300:
        return False

    patch = patch_of(match_json)
    match_id = match_json["metadata"]["matchId"]
    platform = match_id.split("_")[0]  # EUW1_123 -> EUW1 : fait foi, même si le client interrogé est un autre
    conn.execute(
        "INSERT OR IGNORE INTO matches VALUES (?, ?, ?, ?, ?, ?)",
        (match_id, platform, info["gameCreation"], info["gameDuration"], patch, seed_rank),
    )
    rows = [(match_id, *_participant_values(p)) for p in info["participants"]]
    conn.executemany(
        "INSERT OR IGNORE INTO participants (match_id, participant_id, team_id, team_position, champion, win, "
        "kills, deaths, assists, cs, spell1, spell2, items, riot_name, riot_tag, damage) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return True


def matches_missing_details(conn):
    """Parties stockées avant l'ajout des sorts/items/pseudos (les plus récentes d'abord)."""
    return [r[0] for r in conn.execute(
        "SELECT p.match_id FROM participants p JOIN matches m USING (match_id) WHERE (p.items IS NULL OR p.riot_name IS NULL OR p.damage IS NULL) "
        "GROUP BY p.match_id ORDER BY m.game_creation DESC")]


def update_details(conn, match_json):
    """Complète les participants d'une partie déjà en base avec sorts et items."""
    match_id = match_json["metadata"]["matchId"]
    for p in match_json["info"]["participants"]:
        v = _participant_values(p)
        conn.execute("UPDATE participants SET spell1 = ?, spell2 = ?, items = ?, riot_name = ?, riot_tag = ?, damage = ? "
                     "WHERE match_id = ? AND participant_id = ?", (*v[-6:], match_id, p["participantId"]))


def mark_details_unavailable(conn, match_id):
    """Partie introuvable chez Riot : items vides pour ne pas la redemander à chaque collecte."""
    conn.execute("UPDATE participants SET items = COALESCE(items, ''), riot_name = COALESCE(riot_name, ''), "
        "riot_tag = COALESCE(riot_tag, ''), damage = COALESCE(damage, -1) WHERE match_id = ?", (match_id,))


def matches_missing_timeline(conn):
    return [r[0] for r in conn.execute(
        "SELECT p.match_id FROM participants p JOIN matches m USING (match_id) WHERE p.early_kda IS NULL "
        "GROUP BY p.match_id ORDER BY m.game_creation DESC")]


def parse_timeline(timeline_json):
    """{participant_id: {"gold": "g5,g10,...", "early": "k,d,a"}} à partir de la réponse match-v5 /timeline."""
    frames = timeline_json["info"]["frames"]
    pids = sorted(int(k) for k in frames[0]["participantFrames"]) if frames else []
    gold = {pid: [] for pid in pids}
    for m in TIMELINE_MINUTES:
        for pid in pids:
            frame = frames[m]["participantFrames"].get(str(pid)) if m < len(frames) else None
            gold[pid].append(str(frame["totalGold"]) if frame else "")
    early = {pid: [0, 0, 0] for pid in pids}
    for frame in frames:
        for ev in frame.get("events", []):
            if ev.get("type") != "CHAMPION_KILL" or ev["timestamp"] > EARLY_LIMIT_MS:
                continue
            if ev.get("killerId") in early:  # 0 = tour / sbire / exécution : pas de kill crédité
                early[ev["killerId"]][0] += 1
            if ev.get("victimId") in early:
                early[ev["victimId"]][1] += 1
            for a in ev.get("assistingParticipantIds", []):
                if a in early:
                    early[a][2] += 1
    return {pid: {"gold": ",".join(gold[pid]), "early": ",".join(map(str, early[pid]))} for pid in pids}


def update_timeline(conn, match_id, timeline_json):
    for pid, v in parse_timeline(timeline_json).items():
        conn.execute("UPDATE participants SET gold_at = ?, early_kda = ? WHERE match_id = ? AND participant_id = ?",
                     (v["gold"], v["early"], match_id, pid))


def mark_timeline_unavailable(conn, match_id):
    conn.execute("UPDATE participants SET early_kda = '', gold_at = COALESCE(gold_at, '') "
                 "WHERE match_id = ? AND early_kda IS NULL", (match_id,))


def player_recently_scanned(conn, puuid, max_age_h):
    row = conn.execute("SELECT scanned_at FROM scanned_players WHERE puuid = ?", (puuid,)).fetchone()
    return row is not None and time.time() - row["scanned_at"] < max_age_h * 3600


def mark_player_scanned(conn, puuid):
    conn.execute("INSERT OR REPLACE INTO scanned_players VALUES (?, ?)", (puuid, int(time.time())))


# ---------- lecture (interface web) ----------

def count_matches(conn):
    return conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]


def champions_by_position(conn):
    out = {"BOTTOM": [], "UTILITY": []}
    rows = conn.execute(
        "SELECT DISTINCT team_position, champion FROM participants "
        "WHERE team_position IN ('BOTTOM', 'UTILITY') ORDER BY champion"
    ).fetchall()
    for r in rows:
        out[r["team_position"]].append(r["champion"])
    return out


def patch_of(match_json):
    """'16.24.123.456' -> '16.24'."""
    return ".".join(match_json["info"]["gameVersion"].split(".")[:2])


def _patch_filter(patch):
    """Clause SQL + paramètres pour un filtre de patch : None (tous), "16.24" ou liste ["16.24", "16.23", ...]."""
    if not patch:
        return "1 = 1", {}
    values = [patch] if isinstance(patch, str) else list(patch)
    names = [f"patch{i}" for i in range(len(values))]
    return "m.patch IN (%s)" % ", ".join(":" + n for n in names), dict(zip(names, values))


def _plat(platform):
    """Plateforme demandée ('kr', 'EUW1'...) -> valeur stockée en base ('KR', 'EUW1'), ou None = toutes."""
    return platform.upper() if platform else None


def platforms(conn):
    """Plateformes présentes en base, avec leur nombre de parties."""
    return {r["platform"]: r["n"] for r in conn.execute(
        "SELECT platform, COUNT(*) AS n FROM matches GROUP BY platform ORDER BY n DESC")}


def old_patch_counts(conn, keep):
    """{patch: nombre de parties} pour les patchs qui ne sont pas dans `keep` (candidats à la purge)."""
    ph = ",".join("?" * len(keep))
    return {r["patch"]: r["n"] for r in conn.execute(
        f"SELECT patch, COUNT(*) AS n FROM matches WHERE patch NOT IN ({ph}) GROUP BY patch", list(keep))}


def purge_old_patches(conn, keep):
    """Supprime les parties (et leurs participants) dont le patch n'est pas dans `keep`. Irréversible.

    Les identifiants supprimés sont conservés dans seen_matches : une collecte ultérieure ne les retélécharge pas.
    Refuse de tourner sans patch à garder (cela viderait la base).
    """
    keep = list(keep)
    if not keep:
        raise ValueError("Aucun patch à conserver : purge refusée.")
    ph = ",".join("?" * len(keep))
    old = f"SELECT match_id FROM matches WHERE patch NOT IN ({ph})"
    try:
        conn.execute(f"INSERT OR IGNORE INTO seen_matches {old}", keep)
        participants = conn.execute(f"DELETE FROM participants WHERE match_id IN ({old})", keep).rowcount
        matches = conn.execute(f"DELETE FROM matches WHERE patch NOT IN ({ph})", keep).rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    conn.execute("VACUUM")  # rend l'espace disque
    return {"matches": matches, "participants": participants}


def _patch_key(s):
    return tuple(int(x) for x in s.split(".") if x.isdigit())


def patches(conn):
    values = [r["patch"] for r in conn.execute("SELECT DISTINCT patch FROM matches")]
    return sorted(values, key=_patch_key, reverse=True)


def patch_counts(conn):
    """{patch: nombre de parties}."""
    return {r["patch"]: r["n"] for r in conn.execute("SELECT patch, COUNT(*) AS n FROM matches GROUP BY patch")}


# Une ligne par partie, avec les ADC et supports de chaque équipe pivotés en colonnes.
MATCHUP_SQL = """
SELECT m.match_id, m.game_creation, m.game_duration, m.patch, m.max_seed_tier, m.platform,
    MAX(CASE WHEN p.team_id = 100 AND p.team_position = 'BOTTOM'  THEN p.champion END) AS blue_adc,
    MAX(CASE WHEN p.team_id = 100 AND p.team_position = 'UTILITY' THEN p.champion END) AS blue_sup,
    MAX(CASE WHEN p.team_id = 200 AND p.team_position = 'BOTTOM'  THEN p.champion END) AS red_adc,
    MAX(CASE WHEN p.team_id = 200 AND p.team_position = 'UTILITY' THEN p.champion END) AS red_sup,
    MAX(CASE WHEN p.team_id = 100 THEN p.win END) AS blue_win
FROM matches m
JOIN participants p ON p.match_id = m.match_id
WHERE p.team_position IN ('BOTTOM', 'UTILITY')
  AND m.max_seed_tier >= :min_tier
  AND {patch}
  AND (:platform IS NULL OR m.platform = :platform)
GROUP BY m.match_id
ORDER BY m.game_creation DESC
"""


POSITION_ORDER = {"TOP": 0, "JUNGLE": 1, "MIDDLE": 2, "BOTTOM": 3, "UTILITY": 4}


def match_drafts(conn, match_ids):
    """{match_id: {100: [joueurs], 200: [joueurs]}} avec champion, rôle, sorts, items et KDA, triés par rôle."""
    out = {}
    ids = list(match_ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        rows = conn.execute(
            "SELECT * FROM participants WHERE match_id IN (%s)" % ",".join("?" * len(chunk)), chunk).fetchall()
        for r in rows:
            items = [int(x) for x in r["items"].split(",")] if r["items"] else None
            out.setdefault(r["match_id"], {100: [], 200: []})[r["team_id"]].append({
                "champion": r["champion"], "position": r["team_position"], "win": bool(r["win"]),
                "kills": r["kills"], "deaths": r["deaths"], "assists": r["assists"], "cs": r["cs"],
                "spells": [r["spell1"], r["spell2"]] if items else None, "build": items,
                "name": r["riot_name"] or "", "tag": r["riot_tag"] or "",
            })
    for teams in out.values():
        for players in teams.values():
            players.sort(key=lambda p: POSITION_ORDER.get(p["position"], 9))
    return out


def _fmt_duration(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


def _slot_ok(wanted, actual):
    return wanted is None or wanted == actual


def search_matchups(conn, f, limit=200):
    """
    f = {ally_adc, ally_sup, enemy_adc, enemy_sup, min_tier, patch} ; None = pas de filtre.

    Chaque partie est évaluée deux fois, une par équipe : pour l'équipe « alliée »,
    son ADC/support doivent correspondre aux filtres alliés et l'équipe adverse aux filtres ennemis.
    Les statistiques (winrate) sont celles de l'équipe alliée.
    """
    clause, params = _patch_filter(f["patch"])
    rows = conn.execute(MATCHUP_SQL.format(patch=clause),
                        {"min_tier": f["min_tier"], "platform": _plat(f.get("platform")), **params}).fetchall()

    games = wins = total_duration = 0
    matches = []
    for r in rows:
        if r["blue_win"] is None:
            continue
        blue_won = bool(r["blue_win"])
        perspectives = (
            (r["blue_adc"], r["blue_sup"], r["red_adc"], r["red_sup"], blue_won, "Bleu"),
            (r["red_adc"], r["red_sup"], r["blue_adc"], r["blue_sup"], not blue_won, "Rouge"),
        )
        for ally_adc, ally_sup, enemy_adc, enemy_sup, won, side in perspectives:
            if not (
                _slot_ok(f["ally_adc"], ally_adc) and _slot_ok(f["ally_sup"], ally_sup)
                and _slot_ok(f["enemy_adc"], enemy_adc) and _slot_ok(f["enemy_sup"], enemy_sup)
            ):
                continue

            games += 1
            wins += int(won)
            total_duration += r["game_duration"]
            if len(matches) < limit:
                matches.append({
                    "date": datetime.fromtimestamp(r["game_creation"] / 1000).strftime("%d/%m/%Y"),
                    "patch": r["patch"],
                    "platform": r["platform"],
                    "tier": TIER_LABEL[r["max_seed_tier"]],
                    "side": side,
                    "ally": [ally_adc, ally_sup],
                    "enemy": [enemy_adc, enemy_sup],
                    "won": won,
                    "duration": _fmt_duration(r["game_duration"]),
                    "match_id": r["match_id"],
                })

    drafts = match_drafts(conn, {m["match_id"] for m in matches})
    for m in matches:
        m["draft"] = drafts.get(m["match_id"], {100: [], 200: []})

    return {
        "games": games,
        "wins": wins,
        "winrate": wins / games * 100 if games else None,
        "avg_duration": _fmt_duration(total_duration // games) if games else "—",
        "matches": matches,
        "truncated": games > len(matches),
    }


# ---------- duos ADC + support ----------

def wilson_lower(wins, n, z=1.96):
    """Borne basse de l'intervalle de Wilson : winrate « fiabilisé » qui pénalise les petits échantillons."""
    if n == 0:
        return 0.0
    p = wins / n
    return (p + z * z / (2 * n) - z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / (1 + z * z / n)


def team_games(conn, min_tier, patch, platform=None):
    """Nombre de « parties d'équipe » (2 par partie) : dénominateur du pickrate d'un duo."""
    platform = _plat(platform)
    clause, params = _patch_filter(patch)
    n = conn.execute(f"SELECT COUNT(*) FROM matches m WHERE m.max_seed_tier >= :min_tier AND {clause} "
                     "AND (:platform IS NULL OR m.platform = :platform)",
                     {"min_tier": min_tier, "platform": platform, **params}).fetchone()[0]
    return 2 * n


DUOS_SQL = """
SELECT a.champion AS adc, s.champion AS sup, COUNT(*) AS games, SUM(a.win) AS wins
FROM participants a
JOIN participants s ON s.match_id = a.match_id AND s.team_id = a.team_id AND s.team_position = 'UTILITY'
JOIN matches m ON m.match_id = a.match_id
WHERE a.team_position = 'BOTTOM' AND m.max_seed_tier >= :min_tier AND {patch}
  AND (:platform IS NULL OR m.platform = :platform)
GROUP BY a.champion, s.champion
"""


def duo_leaderboard(conn, min_tier, patch, min_games=3, limit=10, platform=None):
    """Renvoie {best, popular, team_games} : duos triés par winrate fiabilisé et par nombre de parties."""
    total = team_games(conn, min_tier, patch, platform)
    duos = []
    clause, params = _patch_filter(patch)
    for r in conn.execute(DUOS_SQL.format(patch=clause), {"min_tier": min_tier, "platform": _plat(platform), **params}):
        duos.append({
            "adc": r["adc"], "sup": r["sup"], "games": r["games"], "wins": r["wins"],
            "winrate": r["wins"] / r["games"] * 100,
            "pickrate": r["games"] / total * 100 if total else 0.0,
            "score": wilson_lower(r["wins"], r["games"]),
        })
    eligible = [d for d in duos if d["games"] >= min_games]
    return {
        "best": sorted(eligible, key=lambda d: (-d["score"], -d["games"]))[:limit],
        "popular": sorted(duos, key=lambda d: (-d["games"], -d["winrate"]))[:limit],
        "team_games": total,
    }


DUO_SQL = """
SELECT a.match_id, a.win,
    a.spell1 AS a_s1, a.spell2 AS a_s2, a.items AS a_items, a.damage AS a_dmg,
    a.kills AS a_k, a.deaths AS a_d, a.assists AS a_a, a.cs AS a_cs,
    s.spell1 AS s_s1, s.spell2 AS s_s2, s.items AS s_items, s.damage AS s_dmg,
    s.kills AS s_k, s.deaths AS s_d, s.assists AS s_a, s.cs AS s_cs,
    a.gold_at AS a_gold, a.early_kda AS a_early, s.gold_at AS s_gold, s.early_kda AS s_early,
    ea.champion AS e_adc, ea.gold_at AS ea_gold, ea.early_kda AS ea_early,
    ea.kills AS ea_k, ea.deaths AS ea_d, ea.assists AS ea_a,
    es.champion AS e_sup, es.gold_at AS es_gold, es.early_kda AS es_early,
    es.kills AS es_k, es.deaths AS es_d, es.assists AS es_a
FROM participants a
JOIN participants s ON s.match_id = a.match_id AND s.team_id = a.team_id AND s.team_position = 'UTILITY'
JOIN matches m ON m.match_id = a.match_id
LEFT JOIN participants ea ON ea.match_id = a.match_id AND ea.team_id <> a.team_id AND ea.team_position = 'BOTTOM'
LEFT JOIN participants es ON es.match_id = a.match_id AND es.team_id <> a.team_id AND es.team_position = 'UTILITY'
WHERE a.team_position = 'BOTTOM' AND a.champion = :adc AND s.champion = :sup
  AND m.max_seed_tier >= :min_tier AND {patch}
  AND (:platform IS NULL OR m.platform = :platform)
ORDER BY m.game_creation DESC
"""


def _rate(wins, n):
    return wins / n * 100 if n else None


def _role_stats(rows, p):
    """Statistiques d'un rôle (p = 'a' ADC ou 's' support) : sorts, items, dégâts, KDA."""
    n = len(rows)
    spells, items, damages = {}, {}, []
    detailed = 0
    k = d = a = cs = 0
    for r in rows:
        k += r[f"{p}_k"] or 0
        d += r[f"{p}_d"] or 0
        a += r[f"{p}_a"] or 0
        cs += r[f"{p}_cs"] or 0
        if r[f"{p}_dmg"] is not None and r[f"{p}_dmg"] >= 0:
            damages.append(r[f"{p}_dmg"])
        if not r[f"{p}_items"]:
            continue  # détails pas (encore) récupérés pour cette partie
        detailed += 1
        win = r["win"]
        pair = tuple(sorted((r[f"{p}_s1"] or 0, r[f"{p}_s2"] or 0)))
        w, g = spells.get(pair, (0, 0))
        spells[pair] = (w + win, g + 1)
        for item in {int(x) for x in r[f"{p}_items"].split(",")[:6]} - {0}:  # 7e slot = rune de vision
            w, g = items.get(item, (0, 0))
            items[item] = (w + win, g + 1)

    def rows_of(table, min_count):
        out = [{"key": key, "games": g, "wins": w, "winrate": _rate(w, g), "pickrate": g / detailed * 100,
                "score": wilson_lower(w, g)} for key, (w, g) in table.items() if g >= min_count]
        return sorted(out, key=lambda x: (-x["score"], -x["games"]))

    return {
        "games": n, "detailed": detailed,
        "avg_damage": sum(damages) / len(damages) if damages else None,
        "avg_kills": k / n if n else 0, "avg_deaths": d / n if n else 0, "avg_assists": a / n if n else 0,
        "kda": (k + a) / max(d, 1) if n else 0, "avg_cs": cs / n if n else 0,
        "spells": rows_of(spells, 1),
        "item_stats": rows_of(items, 2 if detailed >= 6 else 1)[:12],
    }


def _ints(csv):
    """"500,,900" -> [500, None, 900] ; chaîne vide ou NULL -> None."""
    if not csv:
        return None
    return [int(x) if x != "" else None for x in csv.split(",")]


def _kda_block(k, d, a, n):
    return {"k": k / n, "d": d / n, "a": a / n, "kda": (k + a) / max(d, 1)} if n else None


def _timeline_stats(rows):
    """Écart d'or du duo contre le duo ennemi aux minutes clés, et KDA avant/après 15 min (nous vs ennemis).

    Les parties sans timeline sont ignorées pour ces stats (et uniquement pour elles).
    """
    gold = {m: {"n": 0, "sum": 0, "ahead": 0} for m in TIMELINE_MINUTES}
    ahead15 = {"ahead": [0, 0], "behind": [0, 0]}  # [parties, victoires]
    # par joueur : [k,d,a] avant 15 min et totaux, nombre de parties
    acc = {w: {"early": [0, 0, 0], "total": [0, 0, 0], "n": 0} for w in ("a", "s", "ea", "es")}
    games = 0
    i15 = TIMELINE_MINUTES.index(15)

    for r in rows:
        curves = [_ints(r[f"{w}_gold"]) for w in ("a", "s", "ea", "es")]
        if all(curves):
            for i, m in enumerate(TIMELINE_MINUTES):
                vals = [c[i] for c in curves]
                if None in vals:
                    continue
                diff = vals[0] + vals[1] - vals[2] - vals[3]
                g = gold[m]
                g["n"] += 1
                g["sum"] += diff
                g["ahead"] += diff > 0
                if m == 15 and diff != 0:
                    bucket = ahead15["ahead" if diff > 0 else "behind"]
                    bucket[0] += 1
                    bucket[1] += r["win"]
        earlies = {w: _ints(r[f"{w}_early"]) for w in acc}
        if all(earlies.values()):
            games += 1
            for w, early in earlies.items():
                tot = [r[f"{w}_k"] or 0, r[f"{w}_d"] or 0, r[f"{w}_a"] or 0]
                for j in range(3):
                    acc[w]["early"][j] += early[j]
                    acc[w]["total"][j] += tot[j]
                acc[w]["n"] += 1

    gold_rows = [{"minute": m, "n": g["n"], "avg": g["sum"] / g["n"], "ahead_pct": g["ahead"] / g["n"] * 100}
                 for m, g in gold.items() if g["n"]]
    kda = {}
    for w, v in acc.items():
        n = v["n"]
        late = [v["total"][j] - v["early"][j] for j in range(3)]
        kda[w] = {"n": n, "early": _kda_block(*v["early"], n), "late": _kda_block(*late, n)}
    return {
        "gold": gold_rows, "games": games, "kda": kda,
        "win_if_ahead": {k: {"games": v[0], "winrate": _rate(v[1], v[0])} for k, v in ahead15.items()},
    }


def duo_detail(conn, adc, sup, min_tier, patch, enemy_adc=None, enemy_sup=None, platform=None):
    """Stats d'un duo, globalement puis adaptées à une botlane ennemie (filtre optionnel)."""
    seen, rows = set(), []
    clause, params = _patch_filter(patch)
    for r in conn.execute(DUO_SQL.format(patch=clause), {"adc": adc, "sup": sup, "min_tier": min_tier,
                                                         "platform": _plat(platform), **params}):
        if r["match_id"] not in seen:  # sécurité si un rôle est détecté en double dans une équipe
            seen.add(r["match_id"])
            rows.append(r)

    base_wins = sum(r["win"] for r in rows)
    matchup = [r for r in rows
               if (enemy_adc is None or r["e_adc"] == enemy_adc) and (enemy_sup is None or r["e_sup"] == enemy_sup)]
    wins = sum(r["win"] for r in matchup)

    enemies = {}
    for r in rows:
        if r["e_adc"] and r["e_sup"]:
            w, g = enemies.get((r["e_adc"], r["e_sup"]), (0, 0))
            enemies[(r["e_adc"], r["e_sup"])] = (w + r["win"], g + 1)
    enemy_list = sorted(({"adc": k[0], "sup": k[1], "games": g, "wins": w, "winrate": _rate(w, g)}
                         for k, (w, g) in enemies.items()), key=lambda e: (-e["games"], -e["winrate"]))[:10]

    total = team_games(conn, min_tier, patch, platform)
    return {
        "base": {"games": len(rows), "wins": base_wins, "winrate": _rate(base_wins, len(rows)),
                 "pickrate": len(rows) / total * 100 if total else 0.0},
        "matchup": {"games": len(matchup), "wins": wins, "winrate": _rate(wins, len(matchup)),
                    "active": enemy_adc is not None or enemy_sup is not None,
                    "share": len(matchup) / len(rows) * 100 if rows else 0.0},
        "timeline": _timeline_stats(matchup),
        "adc": _role_stats(matchup, "a"),
        "sup": _role_stats(matchup, "s"),
        "enemies": enemy_list,
    }
