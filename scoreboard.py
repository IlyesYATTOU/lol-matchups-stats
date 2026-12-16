"""Tableau des scores d'un replay importé (page « Parties perso ») : uniquement les stats de fin de partie du fichier."""

POSITION_LABEL = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Support"}
ROLE_ORDER = list(POSITION_LABEL)
TEAM_LABEL = {"100": "Équipe bleue", "200": "Équipe rouge"}
# Champs écartés du détail brut : identifiants et suivi des quêtes/événements, sans intérêt pour l'analyse.
HIDDEN_PREFIXES = ("Missions_", "Event_", "2026_", "S3A", "HoL_", "ActMission_", "WeeklyMission_", "SeasonalMissions_",
                   "DemonsHand_", "CHAMPION_MISSION_", "PLAYER_SCORE_", "PLAYER_AUGMENT_")
HIDDEN_FIELDS = {"ID", "PUUID", "SUMMONER_ID", "NAME", "RIOT_ID_GAME_NAME", "RIOT_ID_TAG_LINE"}


def _int(stats, key):
    try:
        return int(stats.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _player(p, minutes, assets):
    s = p["stats"]
    champ = assets["champions"].get(p["champion"].lower())
    cs = _int(s, "MINIONS_KILLED") + _int(s, "NEUTRAL_MINIONS_KILLED")
    damage = _int(s, "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS")
    gold = _int(s, "GOLD_EARNED")
    spell_ids = [_int(s, "SUMMONER_SPELL_1"), _int(s, "SUMMONER_SPELL_2")]
    return {
        "slot": p.get("slot"),
        "stats": s,
        "champion": champ["name"] if champ else (p["champion"] or "—"),
        "icon": champ["icon"] if champ else None,
        "name": p["name"] or "—", "tag": p["tag"], "team": p["team"],
        "position": p["position"], "role": POSITION_LABEL.get(p["position"], "—"),
        "level": _int(s, "LEVEL"),
        "kills": _int(s, "CHAMPIONS_KILLED"), "deaths": _int(s, "NUM_DEATHS"), "assists": _int(s, "ASSISTS"),
        "cs": cs, "cs_min": cs / minutes if minutes else 0,
        "gold": gold, "gold_min": gold / minutes if minutes else 0,
        "damage": damage, "dpm": damage / minutes if minutes else 0,
        "taken": _int(s, "TOTAL_DAMAGE_TAKEN"),
        "vision": _int(s, "VISION_SCORE"), "wards": _int(s, "WARD_PLACED"), "wards_killed": _int(s, "WARD_KILLED"),
        "spells": [assets["spells"].get(i, {"name": f"Sort {i}", "icon": None}) for i in spell_ids if i],
        "items": [assets["items"].get(i, {"name": f"Objet {i}", "icon": None})
                  for i in (_int(s, f"ITEM{n}") for n in range(7)) if i],
    }


def build(replay, assets):
    minutes = replay["game_length_ms"] / 60000
    players = [_player({**p, "slot": slot}, minutes, assets) for slot, p in enumerate(replay["players"])]
    teams = []
    for team_id in sorted({p["team"] for p in players}):
        members = sorted((p for p in players if p["team"] == team_id),
                         key=lambda p: ROLE_ORDER.index(p["position"]) if p["position"] in ROLE_ORDER else len(ROLE_ORDER))
        total_kills = sum(p["kills"] for p in members)
        for p in members:
            p["kp"] = 100 * (p["kills"] + p["assists"]) / total_kills if total_kills else 0
        raw = [x for x in replay["players"] if x["team"] == team_id]
        teams.append({
            "id": int(team_id) if str(team_id).isdigit() else team_id,
            "label": TEAM_LABEL.get(team_id, f"Équipe {team_id}"), "players": members,
            "win": any(str(x["stats"].get("WIN")) == "Win" for x in raw),
            "kills": total_kills, "gold": sum(p["gold"] for p in members),
        })

    ordered = [p for t in teams for p in t["players"]]
    raw_stats = [p["stats"] for p in ordered]
    keys = sorted({k for st in raw_stats for k in st
                   if k not in HIDDEN_FIELDS and not k.startswith(HIDDEN_PREFIXES)})
    rows = [(k, [st.get(k, "") for st in raw_stats]) for k in keys]
    rows = [(k, values) for k, values in rows if any(str(v) not in ("", "0") for v in values)]

    seconds = replay["game_length_ms"] // 1000
    return {"duration": f"{seconds // 60}:{seconds % 60:02d}", "version": replay["version"],
            "teams": teams, "columns": ordered, "rows": rows}
