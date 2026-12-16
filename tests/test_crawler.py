"""Tests du crawler avec un faux client Riot : aucun appel réseau."""
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import crawler
import db


def fake_match(match_id, duration=1800, queue=420):
    return {
        "metadata": {"matchId": match_id},
        "info": {"queueId": queue, "gameDuration": duration, "gameVersion": "16.24.1.1", "gameCreation": 1,
                 "participants": [{"participantId": i, "teamId": 100 if i <= 5 else 200, "teamPosition": "BOTTOM",
                                   "championName": "Kaisa", "win": i <= 5, "kills": 1, "deaths": 1, "assists": 1,
                                   "riotIdGameName": f"Joueur {i}", "riotIdTagline": "EUW", "totalMinionsKilled": 10, "neutralMinionsKilled": 0} for i in range(1, 11)]},
    }


class FakeClient:
    platform = "euw1"

    def __init__(self, ids_by_player, matches):
        self.ids, self.matches, self.match_calls, self.timeline_calls = ids_by_player, matches, [], []

    def match_ids(self, puuid, count=20, start_time=None):
        self.last_start_time = start_time
        return self.ids[puuid]

    def match(self, match_id):
        self.match_calls.append(match_id)
        return self.matches.get(match_id)

    def timeline(self, match_id):
        self.timeline_calls.append(match_id)
        frames = [{"timestamp": i * 60000, "events": [],
                   "participantFrames": {str(p): {"totalGold": 500 + 100 * i * p} for p in range(1, 11)}} for i in range(18)]
        frames[2]["events"] = [{"type": "CHAMPION_KILL", "timestamp": 150000, "killerId": 4, "victimId": 9,
                                "assistingParticipantIds": [5]}]
        frames[16]["events"] = [{"type": "CHAMPION_KILL", "timestamp": 1000000, "killerId": 9, "victimId": 4,
                                 "assistingParticipantIds": [10]}]
        return {"info": {"frames": frames}}


def make(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    matches = {"EUW1_1": fake_match("EUW1_1"), "EUW1_2": fake_match("EUW1_2"),
               "EUW1_REMAKE": fake_match("EUW1_REMAKE", duration=200), "EUW1_GONE": None}
    ids = {"a": ["EUW1_1", "EUW1_REMAKE", "EUW1_GONE"], "b": ["EUW1_1", "EUW1_2"]}
    return conn, FakeClient(ids, matches), {"a": 1, "b": 2}


def test_match_partagee_telechargee_une_seule_fois(tmp_path):
    conn, client, players = make(tmp_path)
    stats = crawler.crawl(conn, client, players, 20, 12)
    assert client.match_calls.count("EUW1_1") == 1
    assert stats["new_matches"] == 2 and stats["known_matches"] == 1
    assert db.count_matches(conn) == 2


def test_relance_sans_aucune_requete_match(tmp_path):
    conn, client, players = make(tmp_path)
    crawler.crawl(conn, client, players, 20, 12)
    client.match_calls.clear()
    # même en rescannant les joueurs (max_age 0), remake et partie introuvable ne sont pas redemandés
    crawler.crawl(conn, client, players, 20, 0)
    assert client.match_calls == []


def test_joueur_recent_saute(tmp_path):
    conn, client, players = make(tmp_path)
    crawler.crawl(conn, client, players, 20, 12)
    stats = crawler.crawl(conn, client, players, 20, 12)
    assert stats["players_skipped"] == 2 and stats["players_total"] == 0


def test_arret_ne_marque_pas_le_joueur_incomplet(tmp_path):
    conn, client, players = make(tmp_path)
    stop = threading.Event()
    stop.set()
    stats = crawler.crawl(conn, client, players, 20, 12, stop=stop)
    assert stats["players_done"] == 0 and client.match_calls == []
    assert not db.player_recently_scanned(conn, "a", 12)


def test_rattrapage_des_details_une_seule_fois(tmp_path):
    conn, client, players = make(tmp_path)
    crawler.crawl(conn, client, players, 20, 12)
    # simule une base ancienne : sorts et items absents
    conn.execute("UPDATE participants SET spell1 = NULL, spell2 = NULL, items = NULL, riot_name = NULL, riot_tag = NULL, damage = NULL")
    conn.commit()
    assert len(db.matches_missing_details(conn)) == 2

    client.match_calls.clear()
    stats = crawler.backfill_details(conn, lambda platform: client)
    assert stats["done"] == 2 and sorted(client.match_calls) == ["EUW1_1", "EUW1_2"]
    assert db.matches_missing_details(conn) == []

    client.match_calls.clear()
    crawler.backfill_details(conn, lambda platform: client)
    assert client.match_calls == []
    draft = db.match_drafts(conn, ["EUW1_1"])["EUW1_1"]
    assert draft[100][0]['name'].startswith('Joueur') and draft[100][0]['tag'] == 'EUW'
    assert len(draft[100]) == 5 and draft[100][0]["build"] == [0] * 7


def lane_match(match_id, blue_wins, enemy=("Jinx", "Lulu"), blue=("Kaisa", "Thresh"), damage=20000):
    """Partie avec botlanes : équipe bleue (Kaisa/Thresh) contre `enemy`."""
    m = fake_match(match_id)
    champs = [("Aatrox", "TOP"), ("Vi", "JUNGLE"), ("Ahri", "MIDDLE"), (blue[0], "BOTTOM"), (blue[1], "UTILITY")]
    champs += [("Gwen", "TOP"), ("Lee", "JUNGLE"), ("Zed", "MIDDLE"), (enemy[0], "BOTTOM"), (enemy[1], "UTILITY")]
    for p, (champ, pos) in zip(m["info"]["participants"], champs):
        p.update(championName=champ, teamPosition=pos, win=(p["teamId"] == 100) == blue_wins,
                 summoner1Id=4, summoner2Id=7, item0=3031, item1=3006, totalDamageDealtToChampions=damage)
    return m


def test_stats_duo_et_matchup(tmp_path):
    conn = db.connect(str(tmp_path / "d.db"))
    for i, (won, enemy) in enumerate([(True, ("Jinx", "Lulu")), (True, ("Jinx", "Lulu")), (False, ("Ezreal", "Nami"))]):
        db.insert_match(conn, "EUW1", lane_match(f"EUW1_{i}", won, enemy), 1)
    conn.commit()

    board = db.duo_leaderboard(conn, 1, None, min_games=1)
    kaisa = next(d for d in board["popular"] if (d["adc"], d["sup"]) == ("Kaisa", "Thresh"))
    assert kaisa["games"] == 3 and kaisa["wins"] == 2
    assert abs(kaisa["pickrate"] - 3 / 6 * 100) < 1e-9  # 3 parties de duo sur 6 « parties d'équipe »

    detail = db.duo_detail(conn, "Kaisa", "Thresh", 1, None, enemy_adc="Jinx")
    assert detail["base"]["games"] == 3 and detail["matchup"]["games"] == 2
    assert detail["matchup"]["winrate"] == 100.0
    assert detail["adc"]["avg_damage"] == 20000 and detail["adc"]["spells"][0]["key"] == (4, 7)
    assert {i["key"] for i in detail["adc"]["item_stats"]} == {3031, 3006}
    assert db.duo_detail(conn, "Kaisa", "Thresh", 1, None, enemy_adc="Zzz")["matchup"]["games"] == 0


def test_timeline_ecart_or_et_kda_avant_apres_15(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    client = FakeClient({}, {})
    for i, won in enumerate([True, False]):
        db.insert_match(conn, "EUW1", lane_match(f"EUW1_{i}", won), 1)
        crawler.fetch_timeline(conn, client, f"EUW1_{i}")
    conn.commit()
    assert db.matches_missing_timeline(conn) == []

    # participants du fake : 4 = ADC bleu, 5 = support bleu, 9 = ADC rouge, 10 = support rouge
    detail = db.duo_detail(conn, "Kaisa", "Thresh", 1, None)
    tl = detail["timeline"]
    by_min = {g["minute"]: g for g in tl["gold"]}
    # or(p, t) = 500 + 100 * t * p ; duo bleu = p4+p5, duo rouge = p9+p10 -> écart = 100 * t * (9 - 19) = -1000 * t
    assert by_min[5]["avg"] == -5000 and by_min[15]["avg"] == -15000 and 20 not in by_min
    assert by_min[15]["ahead_pct"] == 0 and tl["win_if_ahead"]["behind"]["games"] == 2
    # ADC bleu (p4) : 1 kill à 150 s -> early 1/0/0 ; totaux de la partie 1/1/1 -> après 15 min : 0/1/1
    adc = tl["kda"]["a"]
    assert (adc["early"]["k"], adc["early"]["d"], adc["early"]["a"]) == (1, 0, 0)
    assert (adc["late"]["k"], adc["late"]["d"], adc["late"]["a"]) == (0, 1, 1)
    # ADC rouge (p9) : la victime à 150 s -> 1 mort avant 15 min
    assert tl["kda"]["ea"]["early"]["d"] == 1
    assert tl["games"] == 2


def test_regions_filtre_et_plateforme_deduite_de_l_id(tmp_path):
    conn = db.connect(str(tmp_path / "r.db"))
    db.insert_match(conn, "EUW1", lane_match("EUW1_1", True), 1)
    db.insert_match(conn, "EUW1", lane_match("KR_1", True), 1)      # plateforme = préfixe de l'id, pas l'argument
    db.insert_match(conn, "EUW1", lane_match("KR_2", False), 1)
    conn.commit()
    assert db.platforms(conn) == {"KR": 2, "EUW1": 1}
    assert db.match_platform("KR_2") == "kr" and db.match_platform("EUW1_1") == "euw1"

    assert db.duo_detail(conn, "Kaisa", "Thresh", 1, None)["base"]["games"] == 3
    assert db.duo_detail(conn, "Kaisa", "Thresh", 1, None, platform="kr")["base"]["games"] == 2
    assert db.duo_leaderboard(conn, 1, None, min_games=1, platform="euw1")["popular"][0]["games"] == 1
    kr = db.search_matchups(conn, {"min_tier": 1, "patch": None, "platform": "kr", "ally_adc": None,
                                   "ally_sup": None, "enemy_adc": None, "enemy_sup": None})
    assert {m["platform"] for m in kr["matches"]} == {"KR"}


def test_rattrapage_interroge_la_region_de_la_partie(tmp_path):
    conn = db.connect(str(tmp_path / "b.db"))
    db.insert_match(conn, "KR", lane_match("KR_9", True), 1)
    conn.execute("UPDATE participants SET items = NULL, early_kda = NULL")
    conn.commit()
    asked = []

    class Client(FakeClient):
        def __init__(self, platform):
            super().__init__({}, {"KR_9": lane_match("KR_9", True)})
            self.platform = platform

    clients = {}

    def get_client(platform):
        asked.append(platform)
        return clients.setdefault(platform, Client(platform))

    crawler.backfill_details(conn, get_client)
    assert set(asked) == {"kr"}  # jamais le serveur europe pour une partie KR
    assert db.matches_missing_details(conn) == [] and db.matches_missing_timeline(conn) == []


def _with_version(match, version):
    match["info"]["gameVersion"] = version
    return match


def test_filtre_patch_unique_et_liste(tmp_path):
    conn = db.connect(str(tmp_path / "p.db"))
    for mid, version in (("EUW1_1", "16.24.1.1"), ("EUW1_2", "16.23.5.9"), ("EUW1_3", "16.22.2.2"), ("EUW1_4", "16.10.1.1")):
        db.insert_match(conn, "EUW1", _with_version(lane_match(mid, True), version), 1)
    conn.commit()
    games = lambda patch: db.duo_detail(conn, "Kaisa", "Thresh", 1, patch)["base"]["games"]
    assert games(None) == 4 and games("16.24") == 1
    assert games(["16.24", "16.23", "16.22"]) == 3  # « 3 derniers patchs » : 16.10 exclu
    assert db.patch_counts(conn)["16.23"] == 1
    board = db.duo_leaderboard(conn, 1, ["16.24", "16.23"], min_games=1)
    assert board["popular"][0]["games"] == 2 and abs(board["popular"][0]["pickrate"] - 50) < 1e-9


def test_collecte_limitee_aux_derniers_patchs(tmp_path):
    conn = db.connect(str(tmp_path / "c.db"))
    matches = {"EUW1_NEW": _with_version(lane_match("EUW1_NEW", True), "16.24.1.1"),
               "EUW1_OLD": _with_version(lane_match("EUW1_OLD", True), "16.10.3.3")}
    client = FakeClient({"a": ["EUW1_NEW", "EUW1_OLD"]}, matches)
    stats = crawler.crawl(conn, client, {"a": 1}, 20, 12, allowed_patches=["16.24", "16.23", "16.22"], since=12345)
    assert client.last_start_time == 12345                      # la borne temporelle est transmise à Riot
    assert stats["new_matches"] == 1 and stats["other_patch"] == 1
    assert db.count_matches(conn) == 1 and client.timeline_calls == ["EUW1_NEW"]
    # la partie trop ancienne est mémorisée : jamais redemandée
    client.match_calls.clear()
    crawler.crawl(conn, client, {"a": 1}, 20, 0, allowed_patches=["16.24"], since=12345)
    assert client.match_calls == []


def test_fenetre_et_patchs_recents():
    import ddragon
    assert ddragon.patch_window_start(3, now=100 * 86400) == int((100 - 45) * 86400)


def test_purge_anciens_patchs(tmp_path):
    conn = db.connect(str(tmp_path / "g.db"))
    for mid, version in (("EUW1_1", "16.24.1.1"), ("EUW1_2", "16.23.1.1"), ("EUW1_3", "16.10.1.1"), ("EUW1_4", "15.5.1.1")):
        db.insert_match(conn, "EUW1", _with_version(lane_match(mid, True), version), 1)
    conn.commit()
    keep = ["16.24", "16.23", "16.22"]
    assert db.old_patch_counts(conn, keep) == {"16.10": 1, "15.5": 1}

    result = db.purge_old_patches(conn, keep)
    assert result == {"matches": 2, "participants": 20}
    assert db.count_matches(conn) == 2 and db.patches(conn) == ["16.24", "16.23"]
    assert conn.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == 20
    # les parties purgées ne seront pas retéléchargées
    assert db.match_known(conn, "EUW1_3") and db.match_known(conn, "EUW1_4")
    assert db.purge_old_patches(conn, keep) == {"matches": 0, "participants": 0}  # idempotent


def test_purge_refuse_de_tout_vider(tmp_path):
    import pytest
    conn = db.connect(str(tmp_path / "v.db"))
    db.insert_match(conn, "EUW1", lane_match("EUW1_1", True), 1)
    conn.commit()
    with pytest.raises(ValueError):
        db.purge_old_patches(conn, [])
    assert db.count_matches(conn) == 1
