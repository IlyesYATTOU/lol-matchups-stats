"""Tests de l'analyse des .rofl (fichiers synthétiques) et de la reconstitution des déplacements (faux client Riot)."""
import io
import json
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import macro
import replay_db
import rofl
import rofl_payload
import scoreboard
import team_stats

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
    assert data["recalls"] == [{"pid": 4, "start": 114_000, "arrive": 122_000, "leave": 129_000}]


# ---------- import d'une partie (page « Parties perso ») ----------

def make_rofl2():
    """Disposition ROFL2 : version près du début, JSON en fin de fichier suivi de sa longueur."""
    stats = [{"SKIN": c, "RIOT_ID_GAME_NAME": f"J{i}", "RIOT_ID_TAG_LINE": "EUW", "TEAM": "100" if i < 5 else "200",
              "TEAM_POSITION": "TOP", "WIN": "Win" if i < 5 else "Fail", "CHAMPIONS_KILLED": "2", "ASSISTS": "3",
              "MINIONS_KILLED": "150", "NEUTRAL_MINIONS_KILLED": "30", "Missions_X": "9", "PUUID": "secret"}
             for i, c in enumerate(CHAMPS)]
    meta = json.dumps({"gameLength": 1_800_000, "statsJson": json.dumps(stats)}).encode()
    return b"RIOT\x02\x00" + bytes(8) + b"\x0e16.24.846.9498" + bytes(3000) + meta + struct.pack("<I", len(meta))


def test_rofl2_version_tag_et_stats():
    data = make_rofl2()
    r = rofl.parse_rofl(data, data, "EUW1-7234567890.rofl")
    assert r["version"] == "16.24.846.9498"
    assert r["players"][0]["tag"] == "EUW" and r["players"][0]["stats"]["MINIONS_KILLED"] == "150"


def test_tableau_des_scores():
    data = make_rofl2()
    game = scoreboard.build(rofl.parse_rofl(data, data), {"champions": {}, "items": {}, "spells": {}})
    blue, red = game["teams"]
    assert blue["win"] and not red["win"] and blue["kills"] == 10
    p = blue["players"][0]
    assert p["cs"] == 180 and p["cs_min"] == 6 and p["kp"] == 50
    fields = [k for k, _ in game["rows"]]
    assert "MINIONS_KILLED" in fields and "Missions_X" not in fields and "PUUID" not in fields


# ---------- contenu binaire et base ----------

HERO = 0x400000AE
DEATHS = [0, 1, 2, 3, 1, 2, 0, 1, 2, 4]


def packet(time, packet_id, entity, payload=b"x", extra=False):
    out = struct.pack("<Bf", 0x10, time) + (struct.pack("<f", time + 60) if extra else b"")
    return out + struct.pack("<BHI", len(payload), packet_id, entity) + payload


def record(chunk_id, stream, body, flag=False):
    packed = rofl_payload.zstd.compress(body)
    return struct.pack("<IBIII", chunk_id, 1, stream << 24, len(body), len(packed)) + (b"\x04" if flag else b"") + packed


def make_replay_file(extra=False):
    """Replay complet : un bloc de jeu avec un paquet 197 par mort et un paquet 204 par niveau gagné."""
    stats = [{"SKIN": c, "TEAM": "100" if i < 5 else "200", "WIN": "Win" if i < 5 else "Fail",
              "NUM_DEATHS": str(DEATHS[i]), "LEVEL": str(5 + i % 3), "PUUID": f"p{i}", "Missions_X": "1"}
             for i, c in enumerate(CHAMPS)]
    body = b"".join(packet(10.0 * i + n + 1, 197, HERO + i, extra=extra) for i in range(10) for n in range(DEATHS[i]))
    body += b"".join(packet(200.0 + 10 * i + n, 204, HERO + i, extra=extra) for i in range(10) for n in range(4 + i % 3))
    meta = json.dumps({"gameLength": 900_000, "lastGameChunkId": 1, "statsJson": json.dumps(stats)}).encode()
    header = b"RIOT\x02\x00" + bytes(8) + b"\x0e16.24.846.9498"
    return header + record(1, 1, body, flag=extra) + bytes(256) + meta + struct.pack("<I", len(meta))


@pytest.mark.parametrize("extra", [False, True])
def test_import_complet_en_base(tmp_path, extra):
    data = make_replay_file(extra)
    conn = replay_db.connect(str(tmp_path / "t.db"))
    res = replay_db.import_replay(conn, data, "EUW1-7234567890.rofl")
    assert res["new"] and res["deaths"] == sum(DEATHS) and res["level_ups"] == sum(4 + i % 3 for i in range(10))
    first = conn.execute("SELECT slot, time_s FROM replay_events WHERE kind='death' ORDER BY time_s").fetchone()
    assert tuple(first) == (1, 11.0)
    assert conn.execute("SELECT COUNT(*) FROM replay_stats WHERE name='Missions_X'").fetchone()[0] == 10
    assert conn.execute("SELECT entity_id FROM replay_players WHERE slot=3").fetchone()[0] == HERO + 3
    assert replay_db.rebuild_file(conn, res["replay_id"]) == data
    assert not replay_db.import_replay(conn, data, "copie.rofl")["new"]
    assert conn.execute("SELECT COUNT(*) FROM replays").fetchone()[0] == 1
    conn.execute("DELETE FROM replays")
    for table in ("replay_players", "replay_stats", "replay_events", "replay_chunks", "replay_packet_counts"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_fichier_tronque_rien_en_base(tmp_path):
    conn = replay_db.connect(str(tmp_path / "t.db"))
    with pytest.raises(rofl.RoflError):
        replay_db.import_replay(conn, make_replay_file()[500:], "a.rofl")
    assert conn.execute("SELECT COUNT(*) FROM replays").fetchone()[0] == 0


def test_route_import_sans_cle_api(monkeypatch, tmp_path):
    import app as web
    monkeypatch.setattr(web, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(web.ddragon, "get_assets", lambda: {"champions": {}, "items": {}, "spells": {}})
    client = web.app.test_client()
    res = client.post("/api/custom", data={"file": (io.BytesIO(make_replay_file()), "EUW1-7234567890.rofl")})
    assert res.status_code == 200 and "Équipe bleue" in res.get_json()["html"]
    bad = client.post("/api/custom", data={"file": (io.BytesIO(b"nope"), "a.rofl")})
    assert bad.status_code == 400


def test_morts_le_type_le_plus_precoce_est_retenu():
    stats = [{"NUM_DEATHS": str(n), "LEVEL": "1"} for n in DEATHS]
    times = {pid: {HERO + i: {100.0 * i + n + late for n in range(DEATHS[i])} for i in range(10)}
             for pid, late in ((602, 10), (1242, 0))}
    base, events = rofl_payload.find_events(times, stats)
    assert base == HERO and {e["packet_id"] for e in events} == {1242}


def test_menu_support_cumule_le_joueur_choisi(tmp_path):
    conn = replay_db.connect(str(tmp_path / "t.db"))
    positions = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
    for n, (win, deaths) in enumerate((("Win", 2), ("Fail", 4))):
        rid = conn.execute(
            "INSERT INTO replays (sha256, file_name, file_size, game_id, game_length_ms, packets_decoded, imported_at,"
            " header, signature, metadata_json) VALUES (?, 'a.rofl', 1, ?, 1200000, 1, 0, x'', x'', '{}')",
            (str(n), n)).lastrowid
        for slot in range(10):
            conn.execute("INSERT INTO replay_players (replay_id, slot, puuid, riot_name, champion, team, position, win)"
                         " VALUES (?,?,?,?,?,?,?,?)", (rid, slot, f"p{slot}", f"J{slot}", CHAMPS[slot],
                                                       100 if slot < 5 else 200, positions[slot % 5], win == "Win"))
        conn.executemany("INSERT INTO replay_stats VALUES (?,?,?,?)",
                         [(rid, 4, "NUM_DEATHS", str(deaths)), (rid, 4, "ASSISTS", "6"), (rid, 4, "VISION_SCORE", "40"),
                          (rid, 0, "CHAMPIONS_KILLED", "12")])
    conn.commit()

    assert [p["key"] for p in team_stats.players(conn, "UTILITY")] == ["p4", "p9"]
    s = team_stats.role_stats(conn, "p4", "UTILITY")
    assert (s["count"], s["wins"], s["winrate"], s["kda"]) == (2, 1, 50, 2)
    by_label = {m["label"]: m for m in s["metrics"]}
    assert by_label["Participation aux kills"]["mine"] == 50
    assert by_label["Score de vision par minute"] == {**by_label["Score de vision par minute"], "mine": 2, "theirs": 0}
    assert by_label["Morts avant 14 min"]["mine"] is None  # aucune mort horodatée : inconnu, pas zéro
    assert s["partners"][0]["name"] == "Kaisa" and s["champions"][0]["name"] == "Thresh"
    assert team_stats.role_stats(conn, "inconnu", "UTILITY") is None
    conn.close()


def test_bloc_role_apres_import():
    conn = replay_db.connect(":memory:")
    result = replay_db.import_replay(conn, make_replay_file(), "EUW1-7234567890.rofl")
    roles = team_stats.game_roles(conn, result["replay_id"])
    assert set(roles) == {100, 200} and team_stats.allied_team(conn, result["replay_id"]) in (100, 200)
    conn.close()
