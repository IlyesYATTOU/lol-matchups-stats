"""Reconstitution des déplacements des joueurs d'une partie, pour la page Rofl2Macro.

Source des positions : timeline match-v5 de Riot (1 position par joueur et par minute) + événements
(kills, objectifs, bâtiments) qui portent leurs propres coordonnées. Le replay ne sert qu'à identifier la partie.
"""
import re


# Règles d'apparition des objectifs, en secondes. Valeurs de la saison 2026 relevées dans des guides tiers (Riot ne les
# publie pas via l'API) : elles changent d'un patch à l'autre, à ajuster ici si besoin. Le navigateur les reçoit telles quelles.
RULES = {
    "label": "Règles saison 2026 (guides tiers) : à vérifier si le patch de la partie est ancien",
    "dragon": {"first": 300, "respawn": 300},        # 5:00, puis 5 min après chaque mort
    "elder": {"after_soul": 360, "respawn": 360},    # 6 min après la 4e âme, puis 6 min après chaque mort
    "herald": {"spawn": 900, "despawn": 1185},       # 15:00, disparaît à 19:45 (une seule fois)
    "baron": {"spawn": 1200, "respawn": 360},        # 20:00, puis 6 min après chaque mort
    "grubs": {"spawn": 480, "despawn": 885, "count": 3},  # 8:00, disparaissent à 14:45
}


# Rappels (touche B) : la timeline n'en contient pas, on les déduit des achats d'objets, possibles uniquement à la base.
RECALL_CHANNEL_MS = 8000        # durée de la canalisation
BUY_AFTER_ARRIVAL_MS = 3000     # un achat a lieu environ 3 s après l'arrivée à la fontaine
LEAVE_AFTER_LAST_BUY_MS = 4000  # départ de la base environ 4 s après le dernier achat
VISIT_GAP_MS = 40000            # deux achats éloignés de plus de 40 s = deux passages à la base
IGNORE_BEFORE_MS = 90000        # achats de début de partie : le joueur est déjà à la base
DEATH_WINDOW_MS = 75000         # achat juste après une mort : on peut acheter en étant mort, ce n'est pas un rappel
SHOP_EVENTS = ("ITEM_PURCHASED", "ITEM_SOLD", "ITEM_UNDO")


def detect_recalls(shop_events, deaths):
    """Déduit les rappels : [{"pid", "start", "arrive", "leave"}] (ms), triés par début.

    shop_events : [(timestamp, pid)] ; deaths : [(timestamp, pid)]. Approximatif (quelques secondes) : à présenter comme tel.
    """
    by_pid = {}
    for t, pid in sorted(shop_events):
        by_pid.setdefault(pid, []).append(t)
    death_times = {}
    for t, pid in deaths:
        death_times.setdefault(pid, []).append(t)

    recalls = []
    for pid, times in by_pid.items():
        visits = []
        for t in times:
            if visits and t - visits[-1][1] <= VISIT_GAP_MS:
                visits[-1][1] = t
            else:
                visits.append([t, t])
        last_leave = 0
        for first, last in visits:
            arrive = first - BUY_AFTER_ARRIVAL_MS
            start = arrive - RECALL_CHANNEL_MS
            leave = last + LEAVE_AFTER_LAST_BUY_MS
            if first < IGNORE_BEFORE_MS or start <= last_leave:
                continue
            if any(first - DEATH_WINDOW_MS <= d <= first for d in death_times.get(pid, [])):
                continue
            recalls.append({"pid": pid, "start": start, "arrive": arrive, "leave": leave})
            last_leave = leave
    return sorted(recalls, key=lambda r: r["start"])


class MacroError(Exception):
    pass


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def verify(replay, match):
    """Compare le replay (métadonnées) et la partie Riot : {"ok": bool, "message": str}. Sans replay : toujours ok."""
    if not replay or not replay.get("players"):
        return {"ok": True, "message": ""}
    mine = sorted(_norm(p["champion"]) for p in replay["players"])
    theirs = sorted(_norm(p["championName"]) for p in match["info"]["participants"])
    common = len(set(mine) & set(theirs))
    problems = []
    if common < 8:
        problems.append(f"seulement {common} champions sur 10 en commun")
    if replay.get("game_length_ms"):
        gap = abs(replay["game_length_ms"] / 1000 - match["info"]["gameDuration"])
        if gap > 15:
            problems.append(f"durée différente de {gap:.0f} s")
    if problems:
        return {"ok": False, "message": "Cette partie ne semble pas correspondre au replay (" + ", ".join(problems)
                + "). Vérifie la région et l'identifiant."}
    return {"ok": True, "message": ""}


def build_macro(client, match_id, replay=None, assets=None):
    """Appelle Riot (partie + timeline) et renvoie les données de la visionneuse."""
    match = client.match(match_id)
    timeline = client.timeline(match_id) if match else None
    if not match or not timeline:
        raise MacroError(
            f"Partie {match_id} introuvable chez Riot : région incorrecte, partie trop ancienne, "
            "ou partie hors file classée/normale (custom, entraînement).")

    champs = (assets or {}).get("champions", {})
    players = []
    for p in match["info"]["participants"]:
        icon = (champs.get(p["championName"].lower()) or {}).get("icon")
        players.append({
            "id": p["participantId"], "champion": p["championName"], "team": p["teamId"],
            "position": p.get("teamPosition") or "", "win": bool(p["win"]), "icon": icon,
            "name": p.get("riotIdGameName") or p.get("summonerName") or "", "tag": p.get("riotIdTagline") or "",
        })

    frames, events, ults, shop, deaths = [], [], [], [], []
    for frame in timeline["info"]["frames"]:
        pos, gold = {}, {}
        for pid, pf in frame.get("participantFrames", {}).items():
            xy = pf.get("position")
            if xy:
                pos[pid] = [xy["x"], xy["y"]]
                gold[pid] = pf.get("totalGold", 0)
        if pos:
            frames.append({"t": frame["timestamp"], "p": pos, "g": gold})
        for ev in frame.get("events", []):
            kind = ev.get("type")
            if kind in SHOP_EVENTS and ev.get("participantId"):
                shop.append((ev["timestamp"], ev["participantId"]))
            elif kind == "CHAMPION_KILL" and ev.get("victimId"):
                deaths.append((ev["timestamp"], ev["victimId"]))
            if kind == "SKILL_LEVEL_UP" and ev.get("skillSlot") == 4 and ev.get("levelUpType", "NORMAL") == "NORMAL":
                ults.append({"t": ev["timestamp"], "pid": ev.get("participantId", 0)})  # rang d'ultime gagné
                continue
            xy = ev.get("position")
            if not xy or kind not in ("CHAMPION_KILL", "ELITE_MONSTER_KILL", "BUILDING_KILL"):
                continue
            item = {"t": ev["timestamp"], "x": xy["x"], "y": xy["y"], "killer": ev.get("killerId", 0)}
            if kind == "CHAMPION_KILL":
                item.update(type="kill", victim=ev.get("victimId", 0))
            elif kind == "ELITE_MONSTER_KILL":
                item.update(type="monster", name=ev.get("monsterType", ""), sub=ev.get("monsterSubType", ""),
                            team=ev.get("killerTeamId", 0))
            else:
                item.update(type="building", name=ev.get("buildingType", ""), tower=ev.get("towerType", ""),
                            lane=ev.get("laneType", ""), team=ev.get("teamId", 0))  # team = camp qui perd le bâtiment
            events.append(item)
    if not frames:
        raise MacroError("La timeline de cette partie ne contient aucune position.")

    return {
        "match_id": match_id, "duration": match["info"]["gameDuration"],
        "patch": ".".join(match["info"]["gameVersion"].split(".")[:2]),
        "players": players, "frames": frames, "events": events, "ults": ults, "recalls": detect_recalls(shop, deaths), "rules": RULES,
        "check": verify(replay, match),
    }
