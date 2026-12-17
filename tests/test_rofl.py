"""Tests de l'analyse des .rofl (fichiers synthétiques) et de la reconstitution des déplacements (faux client Riot)."""
import io
import json
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import macro
import rofl

CHAMPS = ["Aatrox", "Vi", "Ahri", "Kaisa", "Thresh", "Gwen", "LeeSin", "Zed", "Jinx", "Lulu"]


def stats_json():
    return json.dumps([{"SKIN": c, "NAME": f"Joueur{i}", "TEAM": "100" if i < 5 else "200",
                        "INDIVIDUAL_POSITION": "TOP"} for i, c in enumerate(CHAMPS)])


def make_rofl(game_id=7234567890, length_ms=1_800_000, payload_length_ms=None, metadata_in_footer=False):
    """Fichier .rofl synthétique, ancienne disposition d'en-tête."""
    meta = json.dumps({"gameLength": length_ms, "lastGameChunkId": 10, "statsJson": stats_json()}).encode()
    payload_header = struct.pack("<QIIIIIIH", game_id, payload_length_ms or length_ms, 30, 60, 3, 4, 60000, 4) + b"KEY="
    header_len = 6 + 256 + struct.calcsize("<HIIIIII")
    meta_off = header_len
    ph_off = meta_off + (0 if metadata_in_footer else len(meta))
    head = (b"RIOT\0\0" + bytes(256)
            + struct.pack("<HIIIIII", header_len, 0, meta_off, len(meta), ph_off, len(payload_header), ph_off + len(payload_header)))
    if metadata_in_footer:
        return head + payload_header + bytes(5000), meta  # (début, fin)
    return head + meta + payload_header + bytes(5000), b""


def test_lecture_metadonnees_et_id_depuis_l_en_tete():
    head, tail = make_rofl()
    r = rofl.parse_rofl(head, tail, "peu importe.rofl")
    assert r["game_id"] == 7234567890 and r["game_id_source"] == "en-tête du replay"
    assert r["game_length_ms"] == 1_800_000 and len(r["players"]) == 10 and r["players"][3]["champion"] == "Kaisa"


def test_metadonnees_en_pied_de_fichier():
    head, tail = make_rofl(metadata_in_footer=True)
    r = rofl.parse_rofl(head, tail, "EUW1-7234567890.rofl")
    assert len(r["players"]) == 10 and r["game_id"] == 7234567890


def test_id_de_l_en_tete_refuse_si_duree_incoherente():
    head, tail = make_rofl(game_id=111, payload_length_ms=5)  # disposition non reconnue : valeurs absurdes
    r = rofl.parse_rofl(head, tail, "KR-7234567890.rofl")
    assert r["game_id"] == 7234567890 and r["game_id_source"] == "nom du fichier" and r["platform_hint"] == "kr"


def test_aucun_identifiant_trouvable():
    head, _ = make_rofl(game_id=5)
    assert rofl.parse_rofl(head, b"", "replay.rofl")["game_id"] is None


def test_fichier_invalide():
    with pytest.raises(rofl.RoflError):
        rofl.parse_rofl(b"PK\x03\x04 pas un replay")
    with pytest.raises(rofl.RoflError):
        rofl.parse_rofl(b"RIOT\0\0" + bytes(400))  # signature ok, pas de métadonnées


def test_nom_de_fichier():
    assert rofl.parse_filename("EUW1-7234567890.rofl") == ("euw1", 7234567890)
    assert rofl.parse_filename("/tmp/KR_123456789.rofl") == ("kr", 123456789)
    assert rofl.parse_filename("mon replay.rofl") == (None, None)


# ---------- reconstitution ----------

class FakeRiot:
    def __init__(self, champs=CHAMPS, duration=1800, none=False):
        self.champs, self.duration, self.none, self.calls = champs, duration, none, []

    def match(self, match_id):
        self.calls.append(("match", match_id))
        if self.none:
            return None
        return {"info": {"gameDuration": self.duration, "gameVersion": "16.24.1.1", "participants": [
            {"participantId": i + 1, "championName": c, "teamId": 100 if i < 5 else 200, "teamPosition": "TOP",
             "win": i < 5, "riotIdGameName": f"Joueur{i}", "riotIdTagline": "EUW"} for i, c in enumerate(self.champs)]}}

    def timeline(self, match_id):
        self.calls.append(("timeline", match_id))
        frames = [{"timestamp": m * 60000, "events": [],
                   "participantFrames": {str(p): {"position": {"x": 1000 * m + p, "y": 500 + p}, "totalGold": 500 + 300 * m * p}
                                 for p in range(1, 11)}}
                  for m in range(4)]
        frames[2]["events"] = [
            {"type": "CHAMPION_KILL", "timestamp": 130000, "position": {"x": 7000, "y": 7000}, "killerId": 4, "victimId": 9},
            {"type": "ELITE_MONSTER_KILL", "timestamp": 140000, "position": {"x": 9800, "y": 4400}, "killerId": 2,
             "monsterType": "DRAGON", "monsterSubType": "FIRE_DRAGON", "killerTeamId": 100},
            {"type": "BUILDING_KILL", "timestamp": 150000, "position": {"x": 981, "y": 10441}, "killerId": 1,
             "buildingType": "TOWER_BUILDING", "towerType": "OUTER_TURRET", "laneType": "TOP_LANE", "teamId": 100},
            {"type": "WARD_PLACED", "timestamp": 100000, "creatorId": 3},  # sans position : ignoré
            {"type": "SKILL_LEVEL_UP", "timestamp": 90000, "participantId": 4, "skillSlot": 4, "levelUpType": "NORMAL"},
            {"type": "SKILL_LEVEL_UP", "timestamp": 91000, "participantId": 4, "skillSlot": 1, "levelUpType": "NORMAL"},
            {"type": "SKILL_LEVEL_UP", "timestamp": 92000, "participantId": 4, "skillSlot": 4, "levelUpType": "EVOLVE"},
        ]
        return {"info": {"frames": frames}}


def replay_for(champs=CHAMPS, length_ms=1_800_000):
    return {"players": [{"champion": c} for c in champs], "game_length_ms": length_ms}


def test_build_macro_positions_et_evenements():
    client = FakeRiot()
    data = macro.build_macro(client, "EUW1_7234567890", replay_for(),
                             {"champions": {"kaisa": {"icon": "https://x/Kaisa.png"}}})
    assert client.calls == [("match", "EUW1_7234567890"), ("timeline", "EUW1_7234567890")]
    assert len(data["frames"]) == 4 and data["frames"][2]["p"]["4"] == [2004, 504]
    assert data["patch"] == "16.24" and data["duration"] == 1800
    assert [e["type"] for e in data["events"]] == ["kill", "monster", "building"]
    assert data["events"][2]["team"] == 100 and data["events"][1]["name"] == "DRAGON" and data["events"][1]["team"] == 100
    assert data["frames"][2]["g"]["4"] == 500 + 300 * 2 * 4            # or total par joueur, pour l'écart d'or
    assert data["ults"] == [{"t": 90000, "pid": 4}]                    # seul le gain normal du rang d'ultime est gardé
    assert data["rules"]["baron"]["spawn"] > 0 and "label" in data["rules"]
    kaisa = next(p for p in data["players"] if p["champion"] == "Kaisa")
    assert kaisa["icon"] == "https://x/Kaisa.png" and kaisa["team"] == 100
    assert data["check"]["ok"]


def test_replay_qui_ne_correspond_pas_a_la_partie():
    other = ["Ashe"] * 10
    data = macro.build_macro(FakeRiot(), "EUW1_1", replay_for(champs=other), None)
    assert not data["check"]["ok"] and "ne semble pas correspondre" in data["check"]["message"]
    data = macro.build_macro(FakeRiot(duration=1500), "EUW1_1", replay_for(), None)  # 5 minutes d'écart
    assert not data["check"]["ok"]


def test_partie_introuvable():
    with pytest.raises(macro.MacroError):
        macro.build_macro(FakeRiot(none=True), "EUW1_1", None, None)


# ---------- route Flask (sans réseau, sans toucher au .env) ----------

@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("LOL_DB", str(tmp_path / "t.db"))
    import app as appmod
    holder = {}

    class RiotStub(FakeRiot):
        def __init__(self, key, platform, limiter=None):
            super().__init__()
            holder["platform"] = platform

    monkeypatch.setattr(appmod, "RiotClient", RiotStub)
    monkeypatch.setattr(appmod.config, "get_api_key", lambda: "RGAPI-fake")
    monkeypatch.setattr(appmod.ddragon, "get_assets", lambda: {"champions": {}, "items": {}, "spells": {}})
    monkeypatch.setattr(appmod.ddragon, "map_url", lambda: "https://x/map11.png")
    c = appmod.app.test_client()
    with c.session_transaction() as s:
        s["authed"] = True
    c.holder = holder
    return c


def post(c, head=None, tail=None, **fields):
    data = dict(fields)
    if head is not None:
        data["head"] = (io.BytesIO(head), "blob")
    if tail:
        data["tail"] = (io.BytesIO(tail), "blob")
    return c.post("/api/macro", data=data, content_type="multipart/form-data")


def test_route_replay_complet(client):
    head, tail = make_rofl()
    r = post(client, head, tail, filename="EUW1-7234567890.rofl", platform="").get_json()
    assert r["ok"] and r["match_id"] == "EUW1_7234567890" and client.holder["platform"] == "euw1"
    assert r["map"] == "https://x/map11.png" and r["source"] == "en-tête du replay"


def test_route_region_choisie_prime_sur_le_nom_du_fichier(client):
    head, tail = make_rofl()
    r = post(client, head, tail, filename="EUW1-7234567890.rofl", platform="kr").get_json()
    assert r["match_id"] == "KR_7234567890"


def test_route_id_inconnu_demande_la_saisie_puis_accepte_l_id_manuel(client):
    head, _ = make_rofl(game_id=5)
    r = post(client, head, filename="replay.rofl")
    assert r.status_code == 422 and r.get_json()["need_match_id"]
    r = post(client, head, filename="replay.rofl", match_id="NA1_123456789").get_json()
    assert r["ok"] and r["match_id"] == "NA1_123456789" and r["source"] == "saisie manuelle"


def test_route_erreurs(client):
    assert post(client, b"PK pas un replay").status_code == 400
    assert post(client, match_id="n'importe quoi").status_code == 400
    assert post(client, match_id="EUW1_123456789").get_json()["ok"]  # identifiant seul, sans fichier


def test_route_exige_l_authentification(monkeypatch, tmp_path):
    monkeypatch.setenv("LOL_DB", str(tmp_path / "t.db"))
    import app as appmod
    monkeypatch.setattr(appmod.config, "get_api_key", lambda: None)
    assert appmod.app.test_client().post("/api/macro", data={"match_id": "EUW1_123456789"}).status_code == 401


# ---------- rappels (touche B) déduits des achats ----------

def test_detection_des_rappels():
    shop = [
        (20_000, 1), (45_000, 1),                         # achats de début de partie : ignorés
        (300_000, 4), (303_000, 4), (312_000, 4),         # un passage à la base (un seul groupe d'achats)
        (500_000, 4),                                     # second passage, bien séparé
        (400_000, 2), (430_000, 2),                       # achats peu après une mort : pas un rappel
    ]
    deaths = [(380_000, 2)]
    recalls = macro.detect_recalls(shop, deaths)
    assert [(r["pid"], r["start"], r["arrive"], r["leave"]) for r in recalls] == [
        (4, 289_000, 297_000, 316_000),    # arrivée = 1er achat - 3 s ; début = arrivée - 8 s ; départ = dernier achat + 4 s
        (4, 489_000, 497_000, 504_000),
    ]
    assert not any(r["pid"] in (1, 2) for r in recalls)


def test_recalls_dans_les_donnees_de_la_visionneuse():
    class Shopping(FakeRiot):
        def timeline(self, match_id):
            tl = super().timeline(match_id)
            tl["info"]["frames"][2]["events"] += [
                {"type": "ITEM_PURCHASED", "timestamp": 125_000, "participantId": 4, "itemId": 1055},
                {"type": "ITEM_PURCHASED", "timestamp": 20_000, "participantId": 4, "itemId": 1001},
            ]
            return tl
    data = macro.build_macro(Shopping(), "EUW1_1", None, None)
    assert data["recalls"] == [{"pid": 4, "start": 114_000, "arrive": 122_000, "leave": 129_000, "last_buy": 125_000}]


# ---------- morts ----------

def test_temps_de_mort():
    assert macro.death_timer(1, 0) == 10 and macro.death_timer(10, 10 * 60_000) == 32.5
    assert macro.death_timer(18, 10 * 60_000) == 52.5                     # pas de majoration avant 15:00
    assert abs(macro.death_timer(10, 20 * 60_000) - 32.5 * 1.0425) < 1e-9  # 10 demi-minutes à +0,425 %
    assert abs(macro.death_timer(18, 40 * 60_000) - 52.5 * (1 + 0.1275 + 0.003 * 20)) < 1e-9
    assert macro.death_timer(18, 90 * 60_000) == 78.75                    # plafond +50 %
    assert macro.death_timer(99, 0) == 52.5 and macro.death_timer(0, 0) == 10  # niveau borné à 1..18


def test_morts_dans_les_donnees_de_la_visionneuse():
    data = macro.build_macro(FakeRiot(), "EUW1_1", None, None)
    death = next(d for d in data["deaths"] if d["pid"] == 9)               # tué dans le faux timeline à 130 s
    assert (death["t"], death["x"], death["y"]) == (130_000, 7000, 7000)
    assert death["respawn"] == 130_000 + int(macro.death_timer(1, 130_000) * 1000)  # niveau par défaut 1
    assert "lv" in data["frames"][0]


# ---------- inventaires, sorts, assistances ----------

def test_inventaire_reconstitue_depuis_les_evenements():
    ev = [
        {"t": 5_000, "pid": 1, "type": "ITEM_PURCHASED", "itemId": 1001},
        {"t": 6_000, "pid": 1, "type": "ITEM_PURCHASED", "itemId": 1036},
        {"t": 100_000, "pid": 1, "type": "ITEM_PURCHASED", "itemId": 3006},
        {"t": 100_000, "pid": 1, "type": "ITEM_DESTROYED", "itemId": 1001},     # composant consommé, même instant
        {"t": 120_000, "pid": 1, "type": "ITEM_PURCHASED", "itemId": 2003},
        {"t": 121_000, "pid": 1, "type": "ITEM_UNDO", "beforeId": 2003, "afterId": 0},   # achat annulé
        {"t": 150_000, "pid": 1, "type": "ITEM_SOLD", "itemId": 1036},
        {"t": 151_000, "pid": 1, "type": "ITEM_UNDO", "beforeId": 0, "afterId": 1036},   # vente annulée
        {"t": 9_000, "pid": 99, "type": "ITEM_PURCHASED", "itemId": 1},                  # joueur inconnu : ignoré
    ]
    inv = macro.build_inventories(ev, [1, 2])
    assert inv[1][0] == [0, []] and inv[2] == [[0, []]]
    state = {t: items for t, items in inv[1]}
    assert state[6_000] == [1001, 1036] and state[100_000] == [1036, 3006]       # un seul instantané par instant
    assert state[121_000] == [1036, 3006] and state[150_000] == [3006] and state[151_000] == [3006, 1036]


def test_sorts_assistances_inventaires_dans_les_donnees_de_la_visionneuse():
    class Rich(FakeRiot):
        def match(self, match_id):
            m = super().match(match_id)
            for i, p in enumerate(m["info"]["participants"]):
                p["summoner1Id"], p["summoner2Id"] = (12, 4) if i == 0 else (14, 4)
            return m

        def timeline(self, match_id):
            tl = super().timeline(match_id)
            tl["info"]["frames"][2]["events"][0]["assistingParticipantIds"] = [2, 3]
            tl["info"]["frames"][2]["events"].append({"type": "ITEM_PURCHASED", "timestamp": 125_000, "participantId": 2, "itemId": 3006})
            return tl
    assets = {"spells": {12: {"name": "Téléportation", "icon": "tp.png"}, 4: {"name": "Saut éclair", "icon": "f.png"}},
              "items": {3006: {"name": "Bottes", "icon": "b.png"}}}
    data = macro.build_macro(Rich(), "EUW1_1", None, assets)
    p1 = data["players"][0]
    assert p1["tp"] and p1["spells"][0] == {"id": 12, "name": "Téléportation", "icon": "tp.png"}
    assert not data["players"][1]["tp"]
    assert data["events"][0]["assists"] == [2, 3]
    assert data["inventories"][2][-1] == [125_000, [3340, 3006]] and data["items"][3006]["icon"] == "b.png"


# ---------- téléportations devinées ----------

def _frames(points):
    """points : {minute: {pid: (x, y)}} -> frames au format de build_macro."""
    return [{"t": m * 60_000, "p": {str(pid): list(xy) for pid, xy in ps.items()}} for m, ps in sorted(points.items())]


def test_tp_apres_un_rappel_quand_la_marche_est_impossible():
    # rappel de 4 : départ de la base à 300 s ; la frame suivante (à 305 s) le place en top lane, à ~10 000 unités
    frames = _frames({4: {4: (1000, 5000)}, 5: {4: (981, 10441)}, 6: {4: (981, 10441)}})
    frames.insert(2, {"t": 305_000, "p": {"4": [981, 10441]}})
    recalls = [{"pid": 4, "start": 280_000, "arrive": 288_000, "leave": 300_000}]
    tps = macro.detect_teleports({4: 100}, frames, recalls, [])
    assert tps == [{"pid": 4, "start": 300_000, "land": 304_000, "to": [981, 10441]}]


def test_pas_de_tp_si_la_marche_suffit_ou_sans_le_sort():
    recalls = [{"pid": 4, "start": 280_000, "arrive": 288_000, "leave": 300_000}]
    near = [{"t": 330_000, "p": {"4": [3500, 3500]}}]                 # ~4 000 unités en 30 s : à pied
    assert macro.detect_teleports({4: 100}, near, recalls, []) == []
    far = [{"t": 305_000, "p": {"4": [981, 10441]}}]
    assert macro.detect_teleports({}, far, recalls, []) == []            # pas de Téléportation : on ne devine rien
    assert macro.detect_teleports({4: 100}, [{"t": 360_000, "p": {"4": [981, 10441]}}], recalls, []) == []  # 60 s : à pied possible
    minute = _frames({1: {4: (1000, 1000)}, 2: {4: (14000, 14000)}})    # deux frames d'une minute : jamais détectable
    assert macro.detect_teleports({4: 100}, minute, [], []) == []


def test_tp_apres_une_reapparition_et_frames_fictives_ignorees():
    deaths = [{"pid": 2, "t": 200_000, "x": 5000, "y": 5000, "respawn": 230_000}]
    frames = [{"t": 210_000, "p": {"2": [14000, 14000]}},               # pendant la mort : position fictive, ignorée
              {"t": 236_000, "p": {"2": [981, 10441]}}]                 # 6 s après la réapparition, ~10 000 unités plus loin
    tps = macro.detect_teleports({2: 200}, frames, [], deaths)
    assert len(tps) == 1 and tps[0]["start"] == 230_000 and tps[0]["to"] == [981, 10441]


# ---------- icônes d'objectifs, murs et buissons ----------

def test_icones_des_objectifs_dans_les_donnees():
    data = macro.build_macro(FakeRiot(), "EUW1_1", None, None)
    icons = data["icons"]
    for key in ("dragon", "elder", "FIRE_DRAGON", "WATER_DRAGON", "EARTH_DRAGON", "AIR_DRAGON", "HEXTECH_DRAGON",
                "CHEMTECH_DRAGON", "baron", "herald", "grubs", "atakhan", "kills", "coin",
                "tower_100", "tower_200", "herald_100", "herald_200", "baron_100", "baron_200"):
        assert icons[key].startswith("https://") and icons[key].endswith(".png")
    assert icons["FIRE_DRAGON"].endswith("dragon_infernal.png") and icons["baron"].endswith("/baron.png")


def _nav():
    path = os.path.join(os.path.dirname(__file__), "..", "static", "sr_nav.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _cell(nav, x, y):
    i, j = int((x - nav["x0"]) // nav["cell"]), int((y - nav["y0"]) // nav["cell"])
    return nav["rows"][j][i]


def test_grille_de_navigation_murs():
    nav = _nav()
    assert len(nav["rows"]) == nav["ny"] and all(len(r) == nav["nx"] for r in nav["rows"])
    text = "".join(nav["rows"])
    assert set(text) <= set("01")
    assert 0.3 < text.count("1") / len(text) < 0.5               # les massifs de jungle et l'extérieur de la carte
    for x, y in [(560, 560), (14260, 14260), (7400, 7400), (1500, 8000), (8000, 1000)]:   # fontaines, mid, lanes : praticables
        assert _cell(nav, x, y) == "0", (x, y)


def test_objet_de_quete_du_support():
    ev = [
        {"t": 4_000, "pid": 10, "type": "ITEM_PURCHASED", "itemId": 2003},
        {"t": 438_000, "pid": 10, "type": "ITEM_DESTROYED", "itemId": 3865},           # quête finie : Boussole runique donnée
        {"t": 785_000, "pid": 10, "type": "ITEM_DESTROYED", "itemId": 3866},           # étape suivante : Trésor des mondes
        {"t": 900_000, "pid": 10, "type": "ITEM_DESTROYED", "itemId": 3867},
        {"t": 900_000, "pid": 10, "type": "ITEM_PURCHASED", "itemId": 3870},           # remplacé par un achat : pas d'étape suivante
        {"t": 500_000, "pid": 1, "type": "ITEM_DESTROYED", "itemId": 3865},            # joueur sans Atlas de départ : rien inventé
    ]
    inv = macro.build_inventories(ev, [1, 10], {10: [3865]})
    state = dict((t, items) for t, items in inv[10])
    assert state[0] == [3865] and state[4_000] == [3865, 2003]
    assert state[438_000] == [2003, 3866] and state[785_000] == [2003, 3867] and state[900_000] == [2003, 3870]
    assert inv[1] == [[0, []], [500_000, []]] or inv[1] == [[0, []]]


def test_atlas_de_depart_dans_les_donnees_de_la_visionneuse():
    class Sup(FakeRiot):
        def match(self, match_id):
            m = super().match(match_id)
            m["info"]["participants"][4]["teamPosition"] = "UTILITY"
            return m
    data = macro.build_macro(Sup(), "EUW1_1", None, None)
    assert data["inventories"][5] == [[0, [3340, 3865]]] and data["inventories"][1] == [[0, [3340]]]
    assert 3865 in data["items"]                                 # son icône est demandée au navigateur


# ---------- Smite primordial (familier de jungle consommé) ----------

def test_smite_primordial_detecte_par_la_consommation_du_familier():
    ev = [
        {"t": 10_000, "pid": 2, "type": "ITEM_PURCHASED", "itemId": 1101},
        {"t": 900_000, "pid": 2, "type": "ITEM_DESTROYED", "itemId": 1101},        # évolution finale : l'objet est consommé
        {"t": 1_200_000, "pid": 2, "type": "ITEM_DESTROYED", "itemId": 1102},      # un seul Smite primordial par joueur
        {"t": 700_000, "pid": 7, "type": "ITEM_SOLD", "itemId": 1103},             # revendu : pas une évolution
        {"t": 650_000, "pid": 8, "type": "ITEM_DESTROYED", "itemId": 1106},        # autre identifiant du même familier (vent)
        {"t": 400_000, "pid": 3, "type": "ITEM_DESTROYED", "itemId": 3865},        # pas un familier
    ]
    assert macro.detect_primal_smites(ev) == [{"pid": 8, "t": 650_000, "pet": "gustwalker"},
                                              {"pid": 2, "t": 900_000, "pet": "scorchclaw"}]


def test_smite_et_balise_dans_les_donnees_de_la_visionneuse():
    class Jungle(FakeRiot):
        def timeline(self, match_id):
            tl = super().timeline(match_id)
            tl["info"]["frames"][2]["events"] += [
                {"type": "ITEM_PURCHASED", "timestamp": 90_000, "participantId": 2, "itemId": 1103},
                {"type": "ITEM_DESTROYED", "timestamp": 140_000, "participantId": 2, "itemId": 1103},
                {"type": "ITEM_PURCHASED", "timestamp": 100_000, "participantId": 2, "itemId": 3340},
                {"type": "ITEM_PURCHASED", "timestamp": 110_000, "participantId": 2, "itemId": 2055},
            ]
            return tl
    data = macro.build_macro(Jungle(), "EUW1_1", None, None)
    assert data["smites"] == [{"pid": 2, "t": 140_000, "pet": "mosstomper"}]
    for pet in ("scorchclaw", "gustwalker", "mosstomper"):
        assert data["icons"]["smite_" + pet].endswith("_smite.png")
    assert "vision" not in data
    state = dict((t, items) for t, items in data["inventories"][2])
    assert state[110_000] == [1103, 3340, 2055] and state[140_000] == [3340, 2055]


# ---------- clé expirée : message clair + lien pour la régénérer ----------

def test_message_de_cle_expiree():
    import riot_client
    msg = riot_client.expired_key_message(401)
    assert msg.startswith("Clé API expirée") and "https://developer.riotgames.com/" in msg
    assert "expirée" in riot_client.expired_key_message(403) and "403" in riot_client.expired_key_message(403)


def test_cle_refusee_par_riot_dans_la_route_et_le_popup(monkeypatch, tmp_path):
    import app as appmod
    import riot_client
    monkeypatch.setenv("LOL_DB", str(tmp_path / "t.db"))

    class Expired:
        def __init__(self, key, platform, limiter=None):
            pass

        def match(self, match_id):
            raise riot_client.RiotAuthError(riot_client.expired_key_message())

        def check_key(self):
            raise riot_client.RiotAuthError(riot_client.expired_key_message())
    monkeypatch.setattr(appmod, "RiotClient", Expired)
    monkeypatch.setattr(appmod.config, "get_api_key", lambda: "RGAPI-vieille")
    monkeypatch.setattr(appmod.ddragon, "get_assets", lambda: {})
    c = appmod.app.test_client()
    with c.session_transaction() as s:
        s["authed"] = True
    r = post(c, match_id="EUW1_123456789")
    assert r.status_code == 401 and "Clé API expirée" in r.get_json()["message"] and "developer.riotgames.com" in r.get_json()["message"]
    # sans session : la page s'ouvre sur le popup, qui dit déjà que la clé est expirée et donne le lien
    page = appmod.app.test_client().get("/macro").get_data(as_text=True)
    assert 'data-initial="Clé API expirée' in page and "https://developer.riotgames.com/" in page
    ok, message = appmod.validate_key("RGAPI-vieille")
    assert not ok and message.startswith("Clé API expirée")


# ---------- bouton de clé API (navbar + popup) ----------

def _fresh_app(monkeypatch, tmp_path, key, state):
    """App avec une clé simulée (jamais le vrai .env) : state = ok | expired | down."""
    import app as appmod
    import riot_client
    monkeypatch.setenv("LOL_DB", str(tmp_path / "t.db"))

    class Stub:
        def __init__(self, k, platform, limiter=None):
            pass

        def check_key(self):
            if state == "expired":
                raise riot_client.RiotAuthError(riot_client.expired_key_message())
            if state == "down":
                raise riot_client.RiotError("injoignable")
    monkeypatch.setattr(appmod, "RiotClient", Stub)
    monkeypatch.setattr(appmod.config, "get_api_key", lambda: key)
    return appmod


def test_le_bouton_de_cle_est_sur_toutes_les_pages(monkeypatch, tmp_path):
    appmod = _fresh_app(monkeypatch, tmp_path, None, "ok")
    for url in ("/", "/macro", "/2v2"):
        page = appmod.app.test_client().get(url).get_data(as_text=True)
        assert 'id="navKeyBtn"' in page and 'id="keyOverlay"' in page and "keymodal.js" in page, url
    assert "/logout" not in appmod.app.test_client().get("/").get_data(as_text=True)    # plus de lien qui efface la clé


def test_etat_de_la_cle(monkeypatch, tmp_path):
    for key, state, expected in [(None, "ok", "missing"), ("RGAPI-a", "ok", "ok"), ("RGAPI-a", "expired", "expired"), ("RGAPI-a", "down", "unknown")]:
        appmod = _fresh_app(monkeypatch, tmp_path, key, state)
        d = appmod.app.test_client().get("/api/key/status").get_json()
        assert d["state"] == expected, (key, state, d)
    assert "expirée" in d["message"] or d["state"] == "unknown"
    appmod = _fresh_app(monkeypatch, tmp_path, "RGAPI-a", "expired")
    c = appmod.app.test_client()
    with c.session_transaction() as s:
        s["authed"] = True
    assert c.get("/api/key/status").get_json()["state"] == "ok"       # session déjà validée : pas d'appel à Riot


def test_oublier_la_cle_seulement_en_post(monkeypatch, tmp_path):
    appmod = _fresh_app(monkeypatch, tmp_path, "RGAPI-a", "ok")
    removed = []
    monkeypatch.setattr(appmod.config, "remove_env_var", lambda name: removed.append(name))
    c = appmod.app.test_client()
    assert c.get("/logout").status_code == 405 and removed == []      # un lien ou un préchargement n'efface rien
    r = c.post("/logout")
    assert r.get_json() == {"ok": True} and removed == ["RIOT_API_KEY"]


# ---------- farm ----------

def test_farm_par_frame_sbires_et_jungle():
    class Farm(FakeRiot):
        def timeline(self, match_id):
            tl = super().timeline(match_id)
            pf = tl["info"]["frames"][2]["participantFrames"]["4"]
            pf["minionsKilled"], pf["jungleMinionsKilled"] = 61, 12
            return tl
    data = macro.build_macro(Farm(), "EUW1_1", None, None)
    assert data["frames"][2]["cs"]["4"] == 73 and data["frames"][2]["cs"]["1"] == 0     # sbires + monstres de la jungle
    assert data["frames"][0]["cs"]["4"] == 0


def test_balise_de_depart_et_remplacement():
    ev = [{"t": 60_000, "pid": 1, "type": "ITEM_PURCHASED", "itemId": 3364}]    # deward acheté à 1:00
    snaps = macro.build_inventories(ev, [1, 2], {1: [3340], 2: [3340]})
    assert snaps[1][0] == [0, [3340]] and snaps[1][-1] == [60_000, [3364]]        # la ward est remplacée, pas ajoutée
    assert snaps[2] == [[0, [3340]]]                                              # sans achat : ward dès 0:00


# ---------- rang solo/duo ----------

def test_rang_solo_duo_une_requete_par_joueur_et_tolerance_aux_pannes():
    class Ranked(FakeRiot):
        def match(self, match_id):
            m = super().match(match_id)
            for i, p in enumerate(m["info"]["participants"]):
                p["puuid"] = f"puuid{i}"
            return m

        def solo_rank(self, puuid):
            self.calls.append(("rank", puuid))
            if puuid == "puuid1":
                raise macro.RiotError("HTTP 500")
            return {"tier": None} if puuid == "puuid2" else {"tier": "EMERALD", "division": "II", "lp": 54, "wins": 10, "losses": 5}
    fake = Ranked()
    data = macro.build_macro(fake, "EUW1_1", None, None)
    assert [c for c in fake.calls if c[0] == "rank"] == [("rank", f"puuid{i}") for i in range(10)]
    assert data["players"][0]["rank"]["tier"] == "EMERALD" and data["players"][2]["rank"] == {"tier": None}
    assert data["players"][1]["rank"] is None                                      # échec : pas de rang, la page se charge quand même
    assert "puuid" not in str(data["players"])                                      # l'identifiant ne part pas au navigateur


def test_solo_rank_lit_la_file_solo_duo(monkeypatch):
    import riot_client
    c = riot_client.RiotClient("RGAPI-test", "euw1")
    seen = []
    monkeypatch.setattr(c, "_get", lambda url, params=None: seen.append(url) or [
        {"queueType": "RANKED_FLEX_SR", "tier": "GOLD", "rank": "I", "leaguePoints": 1},
        {"queueType": "RANKED_SOLO_5x5", "tier": "DIAMOND", "rank": "IV", "leaguePoints": 12, "wins": 3, "losses": 4}])
    assert c.solo_rank("abc") == {"tier": "DIAMOND", "division": "IV", "lp": 12, "wins": 3, "losses": 4}
    assert seen == ["https://euw1.api.riotgames.com/lol/league/v4/entries/by-puuid/abc"]
    monkeypatch.setattr(c, "_get", lambda url, params=None: None)
    assert c.solo_rank("abc") == {"tier": None}
