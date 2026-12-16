"""Stats cumulées d'un joueur à un rôle donné, sur tous les replays importés (menus par rôle de « Parties perso »).

Un replay ne dit pas quelle équipe est la nôtre : on choisit le joueur, et son équipe est l'équipe alliée.
"""

MIN_LENGTH_MS = 5 * 60 * 1000  # les remakes faussent les moyennes
EARLY_S = 14 * 60
PARTNER = {"UTILITY": "BOTTOM", "BOTTOM": "UTILITY"}
FIELDS = ("CHAMPIONS_KILLED", "NUM_DEATHS", "ASSISTS", "VISION_SCORE", "WARD_PLACED", "WARD_KILLED",
          "VISION_WARDS_BOUGHT_IN_GAME", "TOTAL_HEAL_ON_TEAMMATES", "TOTAL_DAMAGE_SHIELDED_ON_TEAMMATES",
          "TIME_CCING_OTHERS", "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS", "GOLD_EARNED")
# (clé, libellé, décimales, unité) : moyennes par partie, comparées au joueur du même rôle en face.
METRICS = (
    ("kills", "Kills", 1, ""), ("deaths", "Morts", 1, ""), ("assists", "Assists", 1, ""),
    ("kp", "Participation aux kills", 0, " %"),
    ("early_deaths", "Morts avant 14 min", 1, ""),
    ("vision_min", "Score de vision par minute", 2, ""),
    ("wards_min", "Wards posées par minute", 2, ""),
    ("wards_killed", "Wards détruites", 1, ""),
    ("control_wards", "Balises de contrôle achetées", 1, ""),
    ("ally_care", "Soins + boucliers sur les alliés", 0, ""),
    ("cc_time", "Temps de contrôle infligé (s)", 0, ""),
    ("cs_min", "CS par minute", 1, ""),
    ("dpm", "Dégâts aux champions par minute", 0, ""),
    ("taken_min", "Dégâts subis par minute", 0, ""),
    ("damage_share", "Part des dégâts de l'équipe", 0, " %"),
    ("gold_min", "Or par minute", 0, ""),
)

_KEY = "COALESCE(p.puuid, p.riot_name || '#' || p.riot_tag)"


def players(conn, position):
    """Joueurs vus à ce rôle, du plus fréquent au moins fréquent : [{"key", "name", "tag", "games"}]."""
    rows = conn.execute(
        f"SELECT {_KEY} AS key, p.riot_name, p.riot_tag, COUNT(*) AS games, MAX(r.game_id) FROM replay_players p"
        " JOIN replays r ON r.id = p.replay_id WHERE p.position = ? AND r.game_length_ms >= ?"
        " GROUP BY key ORDER BY games DESC, p.riot_name", (position, MIN_LENGTH_MS)).fetchall()
    # MAX(r.game_id) : SQLite prend alors le pseudo de la partie la plus récente.
    return [{"key": r["key"], "name": r["riot_name"] or "—", "tag": r["riot_tag"], "games": r["games"]}
            for r in rows if r["key"]]


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _values(p, team, minutes, early_deaths):
    """Mesures d'un joueur sur une partie."""
    s = p["stats"]
    kills = sum(q["stats"]["CHAMPIONS_KILLED"] for q in team)
    damage = sum(q["stats"]["TOTAL_DAMAGE_DEALT_TO_CHAMPIONS"] for q in team)
    return {
        "kills": s["CHAMPIONS_KILLED"], "deaths": s["NUM_DEATHS"], "assists": s["ASSISTS"],
        "kp": 100 * (s["CHAMPIONS_KILLED"] + s["ASSISTS"]) / kills if kills else None,
        "early_deaths": early_deaths,
        "vision_min": s["VISION_SCORE"] / minutes,
        "wards_min": s["WARD_PLACED"] / minutes,
        "wards_killed": s["WARD_KILLED"],
        "control_wards": s["VISION_WARDS_BOUGHT_IN_GAME"],
        "ally_care": s["TOTAL_HEAL_ON_TEAMMATES"] + s["TOTAL_DAMAGE_SHIELDED_ON_TEAMMATES"],
        "cc_time": s["TIME_CCING_OTHERS"],
        "cs_min": (p["cs"] or 0) / minutes,
        "dpm": s["TOTAL_DAMAGE_DEALT_TO_CHAMPIONS"] / minutes,
        "taken_min": (p["damage_taken"] or 0) / minutes,
        "damage_share": 100 * s["TOTAL_DAMAGE_DEALT_TO_CHAMPIONS"] / damage if damage else None,
        "gold_min": s["GOLD_EARNED"] / minutes,
    }


def _load(conn, replay_id):
    """Les joueurs d'une partie avec les champs utiles (entiers, 0 si absents)."""
    rows = conn.execute("SELECT * FROM replay_players WHERE replay_id = ? ORDER BY slot", (replay_id,)).fetchall()
    out = [{**dict(r), "stats": dict.fromkeys(FIELDS, 0)} for r in rows]
    by_slot = {p["slot"]: p for p in out}
    marks = ",".join("?" * len(FIELDS))
    for r in conn.execute(f"SELECT slot, name, value FROM replay_stats WHERE replay_id = ? AND name IN ({marks})",
                          (replay_id, *FIELDS)):
        try:
            by_slot[r["slot"]]["stats"][r["name"]] = int(r["value"])
        except (KeyError, ValueError):
            pass
    return out


def _early_deaths(conn, replay_id, player, deaths_known):
    if not deaths_known:
        return None
    return conn.execute("SELECT COUNT(*) FROM replay_events WHERE replay_id = ? AND slot = ? AND kind = 'death'"
                        " AND time_s < ?", (replay_id, player["slot"], EARLY_S)).fetchone()[0]


def _metrics(mine, theirs):
    return [{"label": label, "digits": digits, "unit": unit,
             "mine": _mean([v[name] for v in mine]), "theirs": _mean([v[name] for v in theirs])}
            for name, label, digits, unit in METRICS]


def allied_team(conn, replay_id):
    """Équipe supposée alliée : celle du joueur de la partie qu'on retrouve dans le plus de replays (sinon la bleue)."""
    rows = conn.execute(
        f"SELECT p.team, (SELECT COUNT(*) FROM replay_players o WHERE COALESCE(o.puuid, o.riot_name || '#' || o.riot_tag)"
        f" = {_KEY}) AS seen FROM replay_players p WHERE p.replay_id = ? ORDER BY seen DESC, p.team", (replay_id,)).fetchall()
    return rows[0]["team"] if rows else 100


def game_roles(conn, replay_id):
    """Duels de chaque rôle sur UNE partie, vus depuis chacune des deux équipes.

    {équipe: [{"position", "mine", "theirs", "metrics"}]} ; mine/theirs = {"slot", "death_times"}.
    """
    length = conn.execute("SELECT game_length_ms FROM replays WHERE id = ?", (replay_id,)).fetchone()[0]
    minutes = max(length, 1) / 60000
    roster = _load(conn, replay_id)
    deaths = {}
    for r in conn.execute("SELECT slot, time_s FROM replay_events WHERE replay_id = ? AND kind = 'death'"
                          " ORDER BY time_s", (replay_id,)):
        deaths.setdefault(r["slot"], []).append(r["time_s"])

    def side(player, team):
        times = deaths.get(player["slot"], [])
        early = sum(t < EARLY_S for t in times) if deaths else None
        clock = [f"{int(t) // 60}:{int(t) % 60:02d}" for t in times] if deaths else None
        return ({"slot": player["slot"], "death_times": clock}, _values(player, team, minutes, early))

    out = {}
    for team_id in sorted({p["team"] for p in roster}):
        team = [p for p in roster if p["team"] == team_id]
        others = [p for p in roster if p["team"] != team_id]
        out[team_id] = []
        for position in ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"):
            me = next((p for p in team if p["position"] == position), None)
            if me is None:
                continue
            opponent = next((p for p in others if p["position"] == position), None)
            mine, values = side(me, team)
            theirs, other_values = side(opponent, others) if opponent else (None, None)
            out[team_id].append({"position": position, "mine": mine, "theirs": theirs,
                                 "metrics": _metrics([values], [other_values] if opponent else [])})
    return out


def _group(games, field):
    """Regroupe par champion (du joueur) ou par partenaire de lane : parties, winrate, KDA, vision/min."""
    groups = {}
    for g in games:
        if g[field]:
            groups.setdefault(g[field], []).append(g)
    out = [{"name": name, "games": len(gs), "winrate": 100 * sum(g["win"] for g in gs) / len(gs),
            "kda": sum(g["kills"] + g["assists"] for g in gs) / max(1, sum(g["deaths"] for g in gs)),
            "vision_min": _mean([g["vision_min"] for g in gs])} for name, gs in groups.items()]
    return sorted(out, key=lambda x: (-x["games"], -x["winrate"], x["name"]))


def role_stats(conn, key, position):
    """Bilan d'un joueur à ce rôle, ou None s'il n'y a aucune partie."""
    found = conn.execute(
        f"SELECT r.id, r.game_length_ms, r.patch, p.slot FROM replay_players p JOIN replays r ON r.id = p.replay_id"
        f" WHERE {_KEY} = ? AND p.position = ? AND r.game_length_ms >= ? ORDER BY r.game_id DESC",
        (key, position, MIN_LENGTH_MS)).fetchall()
    games, mine, theirs = [], [], []
    for row in found:
        roster = _load(conn, row["id"])
        me = next(p for p in roster if p["slot"] == row["slot"])
        team = [p for p in roster if p["team"] == me["team"]]
        others = [p for p in roster if p["team"] != me["team"]]
        opponent = next((p for p in others if p["position"] == position), None)
        partner = next((p for p in team if p["position"] == PARTNER.get(position)), None)
        minutes = row["game_length_ms"] / 60000
        known = conn.execute("SELECT 1 FROM replay_events WHERE replay_id = ? AND kind = 'death' LIMIT 1",
                             (row["id"],)).fetchone() is not None
        values = _values(me, team, minutes, _early_deaths(conn, row["id"], me, known))
        mine.append(values)
        if opponent:
            theirs.append(_values(opponent, others, minutes, _early_deaths(conn, row["id"], opponent, known)))
        seconds = row["game_length_ms"] // 1000
        games.append({**values, "win": bool(me["win"]), "champion": me["champion"], "patch": row["patch"],
                      "partner": partner["champion"] if partner else None,
                      "opponent": opponent["champion"] if opponent else None,
                      "duration": f"{seconds // 60}:{seconds % 60:02d}"})
    if not games:
        return None
    wins = sum(g["win"] for g in games)
    return {
        "games": games, "count": len(games), "wins": wins, "winrate": 100 * wins / len(games),
        "kda": sum(g["kills"] + g["assists"] for g in games) / max(1, sum(g["deaths"] for g in games)),
        "metrics": _metrics(mine, theirs),
        "champions": _group(games, "champion"), "partners": _group(games, "partner"),
    }
