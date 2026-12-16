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
        self.ids, self.matches, self.match_calls = ids_by_player, matches, []

    def match_ids(self, puuid, count=20):
        return self.ids[puuid]

    def match(self, match_id):
        self.match_calls.append(match_id)
        return self.matches.get(match_id)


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
    stats = crawler.backfill_details(conn, client)
    assert stats["done"] == 2 and sorted(client.match_calls) == ["EUW1_1", "EUW1_2"]
    assert db.matches_missing_details(conn) == []

    client.match_calls.clear()
    crawler.backfill_details(conn, client)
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
