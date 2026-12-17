"""Reconstitution des déplacements des joueurs d'une partie, pour la page Rofl2Macro.

Source des positions : timeline match-v5 de Riot (1 position par joueur et par minute) + événements
(kills, objectifs, bâtiments) qui portent leurs propres coordonnées. Le replay ne sert qu'à identifier la partie.
"""
import re

from riot_client import RiotAuthError, RiotError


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
ITEM_EVENTS = SHOP_EVENTS + ("ITEM_DESTROYED",)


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
            recalls.append({"pid": pid, "start": start, "arrive": arrive, "leave": leave, "last_buy": last})
            last_leave = leave
    return sorted(recalls, key=lambda r: r["start"])


# Temps de mort : BRW (attente de base selon le niveau) × (1 + TIF), TIF = majoration liée à la durée de la partie.
# Formule du wiki officiel (via guides tiers) : à vérifier si le patch change les valeurs. Le respawn est une ESTIMATION,
# la timeline ne donne pas l'instant de réapparition.
BASE_RESPAWN_S = [10, 10, 12, 12, 14, 16, 20, 25, 28, 32.5, 35, 37.5, 40, 42.5, 45, 47.5, 50, 52.5]  # niveaux 1 à 18
TIF_MAX = 0.50


def death_timer(level, time_ms):
    """Secondes avant la réapparition d'un joueur de ce niveau mort à cet instant de la partie."""
    brw = BASE_RESPAWN_S[max(1, min(18, int(level or 1))) - 1]
    half_minutes = int(time_ms / 30000)  # la majoration croît par demi-minute à partir de 15:00
    if half_minutes < 30:
        tif = 0.0
    elif half_minutes < 60:                      # 15:00 -> 30:00 : +0,425 % par demi-minute
        tif = 0.00425 * (half_minutes - 30)
    elif half_minutes < 90:                      # 30:00 -> 45:00 : +0,30 % par demi-minute
        tif = 0.1275 + 0.0030 * (half_minutes - 60)
    else:                                        # après 45:00 : +1,45 % par demi-minute, plafonné
        tif = 0.2175 + 0.0145 * (half_minutes - 90)
    return brw * (1 + min(tif, TIF_MAX))


# Téléportation : la timeline ne contient aucun sort lancé. On DEVINE un TP quand un joueur qui a le sort Téléportation
# se retrouve, peu de temps après un point connu (sortie de la base après un rappel ou une mort, position de mort),
# beaucoup plus loin que la marche ne le permet. Les positions n'étant connues qu'une fois par minute, seuls les TP
# suivis d'une position proche dans le temps sont repérés.
TP_SPELL_ID = 12
TP_CHANNEL_MS = 4000      # durée de la canalisation
WALK_SPEED = 500          # u/s : marge au-dessus de la vitesse réelle (bottes + buffs), pour ne pas confondre avec une marche
TP_MARGIN = 1500          # tolérance (unités) : les instants de départ de la base sont eux-mêmes estimés
TP_MIN_DIST = 3500        # en dessous, ce n'est pas un TP (Flash, dash...)
BASES = {100: (560, 560), 200: (14260, 14260)}


def detect_teleports(tp_players, frames, recalls, deaths):
    """Devine les téléportations : [{"pid", "start", "land", "to": [x, y]}] (ms), triées par début.

    tp_players : {pid: équipe} des joueurs ayant le sort Téléportation. Estimation : à présenter comme telle.
    """
    found = []
    for pid, team in tp_players.items():
        base = BASES.get(team, BASES[100])
        mine_r = [r for r in recalls if r["pid"] == pid]
        mine_d = [d for d in deaths if d["pid"] == pid]
        windows = [(r["start"], r["leave"]) for r in mine_r] + [(d["t"], d["respawn"]) for d in mine_d]
        # points connus : (instant, x, y, atteint_par_téléportation, à_la_base)
        pts = []
        for f in frames:
            xy = f["p"].get(str(pid))
            if xy and not any(a <= f["t"] <= b for a, b in windows):  # les positions pendant un rappel / une mort sont fictives
                pts.append((f["t"], xy[0], xy[1], False, False))
        pts += [(r["leave"], base[0], base[1], True, True) for r in mine_r]
        for d in mine_d:
            pts += [(d["t"], d["x"], d["y"], False, False), (d["respawn"], base[0], base[1], True, True)]
        pts.sort(key=lambda q: (q[0], q[3]))
        for a, b in zip(pts, pts[1:]):
            dt = b[0] - a[0]
            if b[3] or dt < 2:
                continue
            dist = ((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5
            if dist < TP_MIN_DIST or dist <= WALK_SPEED * dt / 1000 + TP_MARGIN:
                continue
            # depuis la base : on lance le TP juste après les achats ; sinon, l'instant exact est inconnu : milieu de l'intervalle
            start = a[0] if a[4] else a[0] + max(0, (dt - TP_CHANNEL_MS) // 2)
            land = max(start + 1, min(start + TP_CHANNEL_MS, b[0] - 1))
            found.append({"pid": pid, "start": start, "land": land, "to": [b[1], b[2]]})
    return sorted(found, key=lambda x: x["start"])


# Objet de quête du support : donné gratuitement au début (aucun événement d'achat), puis ses évolutions arrivent sans achat
# non plus ; seule la destruction de l'étape précédente apparaît dans la timeline (constaté sur une vraie partie).
SUPPORT_START_ITEM = 3865                       # Atlas
TRINKETS = (3340, 3363, 3364)                   # ward, balise bleue, deward : un seul emplacement
START_TRINKET = 3340                            # ward : donnée au départ, avant tout achat de balise
QUEST_UPGRADES = {3865: 3866, 3866: 3867}       # Atlas -> Boussole runique -> Trésor des mondes


# Inventaire : reconstitué à partir des événements d'objets (achat, vente, destruction des composants, annulation).
def build_inventories(item_events, pids, starting=None):
    """item_events : [dict(t, pid, type, itemId, beforeId, afterId)] -> {pid: [[t, [itemId, ...]], ...]} (changements).

    starting : {pid: [itemId, ...]} objets possédés dès le début de la partie sans avoir été achetés.
    """
    starting = starting or {}
    inv = {pid: list(starting.get(pid, [])) for pid in pids}
    snaps = {pid: [[0, list(inv[pid])]] for pid in pids}
    buys = {(e["pid"], e["t"]) for e in item_events if e["type"] == "ITEM_PURCHASED"}

    def remove(items, item_id):
        if item_id in items:
            items.remove(item_id)

    for ev in sorted(item_events, key=lambda e: e["t"]):
        pid = ev["pid"]
        if pid not in inv:
            continue
        items = inv[pid]
        kind = ev["type"]
        if kind == "ITEM_PURCHASED" and ev.get("itemId"):
            if ev["itemId"] in TRINKETS:  # un seul emplacement : la nouvelle balise remplace l'ancienne
                items[:] = [i for i in items if i not in TRINKETS]
            items.append(ev["itemId"])
        elif kind in ("ITEM_SOLD", "ITEM_DESTROYED") and ev.get("itemId"):
            had = ev["itemId"] in items
            remove(items, ev["itemId"])
            nxt = QUEST_UPGRADES.get(ev["itemId"])
            # étape de quête terminée : la suivante est donnée ; pas si l'objet est remplacé par un achat au même instant
            if kind == "ITEM_DESTROYED" and had and nxt and (pid, ev["t"]) not in buys:
                items.append(nxt)
        elif kind == "ITEM_UNDO":  # annule un achat (beforeId retiré) ou une vente (afterId rendu)
            if ev.get("beforeId"):
                remove(items, ev["beforeId"])
            if ev.get("afterId"):
                items.append(ev["afterId"])
        else:
            continue
        if snaps[pid][-1][0] == ev["t"]:
            snaps[pid][-1][1] = list(items)
        else:
            snaps[pid].append([ev["t"], list(items)])
    return snaps


# Smite amélioré : le familier de jungle (objet) grandit quand on chasse ; à son évolution finale l'objet est CONSOMMÉ (un
# ITEM_DESTROYED dans la timeline) et le Smite devient primordial, aux couleurs du familier. La première amélioration
# (Smite déchaîné, ~15 friandises) ne produit aucun événement : elle n'est pas détectable.
PET_ITEMS = {1101: "scorchclaw", 1107: "scorchclaw", 1102: "gustwalker", 1106: "gustwalker", 1103: "mosstomper", 1105: "mosstomper"}


def detect_primal_smites(item_events):
    """item_events : [dict(t, pid, type, itemId, ...)] -> [{"pid", "t", "pet"}] : premier familier consommé de chaque joueur."""
    found = {}
    for ev in sorted(item_events, key=lambda e: e["t"]):
        if ev["type"] == "ITEM_DESTROYED" and ev.get("itemId") in PET_ITEMS and ev["pid"] not in found:
            found[ev["pid"]] = {"pid": ev["pid"], "t": ev["t"], "pet": PET_ITEMS[ev["itemId"]]}
    return sorted(found.values(), key=lambda x: x["t"])


# Icônes de minimap du jeu (CommunityDragon, comme Data Dragon : chargées par le navigateur, rien n'est stocké ici).
ICON_BASE = "https://raw.communitydragon.org/latest/game/assets/ux/minimap/icons/"
ICONS = {name: f"{ICON_BASE}{file}.png" for name, file in {
    "dragon": "dragon", "elder": "dragon_elder", "FIRE_DRAGON": "dragon_infernal", "WATER_DRAGON": "dragon_ocean",
    "EARTH_DRAGON": "dragon_mountain", "AIR_DRAGON": "dragon_cloud", "HEXTECH_DRAGON": "dragon_hextech",
    "CHEMTECH_DRAGON": "dragon_chemtech", "baron": "baron", "herald": "riftherald", "grubs": "grub", "atakhan": "atakhan_r",
}.items()}
# Icônes du client (écran de fin de partie) : tourelle, héraut, baron en couleur d'équipe (100 = bleu, 200 = rouge), kills, or.
_SPELL_ICONS = "https://raw.communitydragon.org/latest/game/data/spells/icons2d/"
_MH = "https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-match-history/global/default/"
ICONS.update({"kills": _MH + "kills.png", "coin": _MH + "icon_gold.png", "inhib_100": _MH + "inhibitor-100.png", "inhib_200": _MH + "inhibitor-200.png"})
# Logos de rôle du client (SVG), un par position Riot
_ROLE = "https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-static-assets/global/default/svg/position-"
ICONS.update({"role_" + pos: _ROLE + name + "-light.svg" for pos, name in
              {"TOP": "top", "JUNGLE": "jungle", "MIDDLE": "middle", "BOTTOM": "bottom", "UTILITY": "utility"}.items()})
# Smite primordial selon le familier (1101 = feu, 1102 = vent, 1103 = mousse dans le jeu)
ICONS.update({"smite_scorchclaw": _SPELL_ICONS + "1101_smite.png", "smite_gustwalker": _SPELL_ICONS + "1102_smite.png",
              "smite_mosstomper": _SPELL_ICONS + "1103_smite.png"})
ICONS.update({f"{name}_{team}": f"{_MH}{name}-{team}.png" for name in ("tower", "herald", "baron") for team in (100, 200)})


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


def fetch_rank(client, puuid):
    """Rang solo/duo actuel (1 requête par joueur) ; None si indisponible : un échec ne doit pas bloquer la visionneuse."""
    if not puuid:
        return None
    try:
        return client.solo_rank(puuid)
    except RiotAuthError:
        raise
    except RiotError:
        return None


def build_macro(client, match_id, replay=None, assets=None):
    """Appelle Riot (partie + timeline) et renvoie les données de la visionneuse."""
    match = client.match(match_id)
    timeline = client.timeline(match_id) if match else None
    if not match or not timeline:
        raise MacroError(
            f"Partie {match_id} introuvable chez Riot : région incorrecte, partie trop ancienne, "
            "ou partie hors file classée/normale (custom, entraînement).")

    champs = (assets or {}).get("champions", {})
    spell_assets = (assets or {}).get("spells", {})
    players = []
    for p in match["info"]["participants"]:
        icon = (champs.get(p["championName"].lower()) or {}).get("icon")
        spell_ids = [s for s in (p.get("summoner1Id"), p.get("summoner2Id")) if s]
        spells = [{"id": s, "name": (spell_assets.get(s) or {}).get("name", ""), "icon": (spell_assets.get(s) or {}).get("icon")}
                  for s in spell_ids]
        players.append({
            "spells": spells, "tp": TP_SPELL_ID in spell_ids,
            "id": p["participantId"], "champion": p["championName"], "team": p["teamId"],
            "position": p.get("teamPosition") or "", "win": bool(p["win"]), "icon": icon,
            "name": p.get("riotIdGameName") or p.get("summonerName") or "", "tag": p.get("riotIdTagline") or "",
            "rank": fetch_rank(client, p.get("puuid")),
        })

    frames, events, ults, shop, deaths, death_spots, item_events = [], [], [], [], [], [], []
    for frame in timeline["info"]["frames"]:
        pos, gold, level, farm = {}, {}, {}, {}
        for pid, pf in frame.get("participantFrames", {}).items():
            xy = pf.get("position")
            if xy:
                pos[pid] = [xy["x"], xy["y"]]
                gold[pid] = pf.get("totalGold", 0)
                level[pid] = pf.get("level", 1)
                farm[pid] = pf.get("minionsKilled", 0) + pf.get("jungleMinionsKilled", 0)  # farm : sbires + monstres de la jungle
        if pos:
            frames.append({"t": frame["timestamp"], "p": pos, "g": gold, "lv": level, "cs": farm})
        for ev in frame.get("events", []):
            kind = ev.get("type")
            if kind in ITEM_EVENTS and ev.get("participantId"):
                item_events.append({"t": ev["timestamp"], "pid": ev["participantId"], "type": kind, "itemId": ev.get("itemId", 0),
                                    "beforeId": ev.get("beforeId", 0), "afterId": ev.get("afterId", 0)})
            if kind in SHOP_EVENTS and ev.get("participantId"):
                shop.append((ev["timestamp"], ev["participantId"]))
            elif kind == "CHAMPION_KILL" and ev.get("victimId"):
                deaths.append((ev["timestamp"], ev["victimId"]))
                if ev.get("position"):
                    death_spots.append({"pid": ev["victimId"], "t": ev["timestamp"],
                                        "x": ev["position"]["x"], "y": ev["position"]["y"]})
            if kind == "SKILL_LEVEL_UP" and ev.get("skillSlot") == 4 and ev.get("levelUpType", "NORMAL") == "NORMAL":
                ults.append({"t": ev["timestamp"], "pid": ev.get("participantId", 0)})  # rang d'ultime gagné
                continue
            xy = ev.get("position")
            if not xy or kind not in ("CHAMPION_KILL", "ELITE_MONSTER_KILL", "BUILDING_KILL"):
                continue
            item = {"t": ev["timestamp"], "x": xy["x"], "y": xy["y"], "killer": ev.get("killerId", 0),
                    "assists": ev.get("assistingParticipantIds") or []}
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

    def level_at(pid, t):
        lv = 1
        for f in frames:
            if f["t"] > t:
                break
            lv = f["lv"].get(str(pid), lv)
        return lv

    for d in death_spots:
        d["respawn"] = d["t"] + int(death_timer(level_at(d["pid"], d["t"]), d["t"]) * 1000)

    recalls = detect_recalls(shop, deaths)
    bought_atlas = {e["pid"] for e in item_events if e["type"] == "ITEM_PURCHASED" and e["itemId"] == SUPPORT_START_ITEM}
    starting = {p["id"]: [START_TRINKET] for p in players}  # tout le monde commence avec la ward : pas de rond vide avant l'achat
    for p in players:
        if p["position"] == "UTILITY" and p["id"] not in bought_atlas:
            starting[p["id"]].append(SUPPORT_START_ITEM)
    inventories = build_inventories(item_events, [p["id"] for p in players], starting)
    used = {i for snaps in inventories.values() for _, items in snaps for i in items}
    item_assets = (assets or {}).get("items", {})
    items = {i: {"name": (item_assets.get(i) or {}).get("name", ""), "icon": (item_assets.get(i) or {}).get("icon")} for i in used}
    smites = detect_primal_smites(item_events)

    teleports = detect_teleports({p["id"]: p["team"] for p in players if p["tp"]}, frames, recalls, death_spots)

    return {
        "match_id": match_id, "duration": match["info"]["gameDuration"],
        "patch": ".".join(match["info"]["gameVersion"].split(".")[:2]),
        "players": players, "frames": frames, "events": events, "ults": ults, "deaths": death_spots, "recalls": recalls, "teleports": teleports, "inventories": inventories, "items": items, "smites": smites, "rules": RULES, "icons": ICONS,
        "check": verify(replay, match),
    }
