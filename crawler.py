"""Récupère les parties ranked solo des joueurs Master+ et les stocke dans SQLite.

Exemple :
    # la clé est lue dans .env (RIOT_API_KEY=RGAPI-xxxx), saisie via l'interface web
    python crawler.py --platform euw1 --tiers master grandmaster challenger --players 100 --matches 20

Relance-le quand tu veux : les joueurs scannés récemment sont sautés et les parties
déjà connues ne sont pas re-téléchargées.
"""
import argparse
import os
import sys

import config
import db
from riot_client import REGION_BY_PLATFORM, RiotAuthError, RiotClient, RiotError


def collect_players(client, tiers, per_tier):
    """Renvoie {puuid: palier_le_plus_haut}, en gardant les N meilleurs LP de chaque palier."""
    players = {}
    for tier in tiers:
        entries = sorted(client.league(tier), key=lambda e: e.get("leaguePoints", 0), reverse=True)
        entries = entries[:per_tier] if per_tier else entries
        missing = 0
        for e in entries:
            puuid = e.get("puuid")
            if not puuid:
                missing += 1
                continue
            players[puuid] = max(players.get(puuid, 0), db.TIER_RANK[tier])
        print(f"[{tier}] {len(entries)} joueurs retenus" + (f" ({missing} sans puuid, ignorés)" if missing else ""))
    return players


def backfill_details(conn, client, progress=None, stop=None):
    """Récupère sorts et items des parties stockées avant leur ajout (1 requête par partie)."""
    ids = db.matches_missing_details(conn)
    stats = {"total": len(ids), "done": 0, "errors": 0}
    if progress:
        progress(stats)
    for match_id in ids:
        if stop is not None and stop.is_set():
            break
        try:
            data = client.match(match_id)
        except RiotAuthError:
            raise
        except RiotError as exc:
            stats["errors"] += 1
            print(f"  erreur sur {match_id} : {exc}", file=sys.stderr)
            continue
        if data:
            db.update_details(conn, data)
        else:
            db.mark_details_unavailable(conn, match_id)
        conn.commit()
        stats["done"] += 1
        if progress:
            progress(stats)
    return stats


def crawl(conn, client, players, per_player, max_age_h, progress=None, stop=None):
    """Parcourt les joueurs et stocke leurs parties inconnues.

    progress(stats) est appelé après chaque joueur ; stop est un threading.Event pour interrompre proprement.
    Une partie déjà téléchargée (stockée ou ignorée) n'est jamais redemandée à Riot.
    """
    todo = [(p, r) for p, r in players.items() if not db.player_recently_scanned(conn, p, max_age_h)]
    stats = {"players_total": len(todo), "players_done": 0, "players_skipped": len(players) - len(todo),
             "new_matches": 0, "known_matches": 0, "errors": 0}
    if progress:
        progress(stats)

    for i, (puuid, rank) in enumerate(todo, 1):
        if stop is not None and stop.is_set():
            break

        interrupted = False
        for match_id in client.match_ids(puuid, count=per_player):
            if stop is not None and stop.is_set():
                interrupted = True
                break
            if db.match_known(conn, match_id):
                db.bump_seed_tier(conn, match_id, rank)
                stats["known_matches"] += 1
                conn.commit()
                continue
            try:
                data = client.match(match_id)
            except RiotAuthError:
                raise
            except RiotError as exc:
                stats["errors"] += 1
                print(f"  erreur sur {match_id} : {exc}", file=sys.stderr)
                continue
            if data and db.insert_match(conn, client.platform.upper(), data, rank):
                stats["new_matches"] += 1
            db.mark_match_seen(conn, match_id)  # même ignorée (remake) ou introuvable : ne pas la redemander
            conn.commit()

        if interrupted:
            break  # joueur incomplet : il ne doit pas être marqué comme scanné
        db.mark_player_scanned(conn, puuid)
        conn.commit()
        stats["players_done"] += 1
        if progress:
            progress(stats)
        if i % 10 == 0 or i == len(todo):
            print(f"  joueurs {i}/{len(todo)} · nouvelles parties : {stats['new_matches']}")
    return stats


def main():
    ap = argparse.ArgumentParser(description="Crawler de parties Master+ pour le matchup finder")
    ap.add_argument("--platform", default="euw1", choices=sorted(REGION_BY_PLATFORM))
    ap.add_argument("--tiers", nargs="+", default=["master", "grandmaster", "challenger"],
                    choices=list(db.TIER_RANK))
    ap.add_argument("--players", type=int, default=100, help="nombre max de joueurs par palier (0 = tous)")
    ap.add_argument("--matches", type=int, default=20, help="parties récupérées par joueur (max 100)")
    ap.add_argument("--max-age-h", type=float, default=12,
                    help="ne rescanne pas un joueur déjà scanné depuis moins de N heures")
    ap.add_argument("--db", default=os.environ.get("LOL_DB", "lol_stats.db"))
    args = ap.parse_args()

    try:
        client = RiotClient(config.get_api_key(), args.platform)
    except RiotAuthError as exc:
        sys.exit(f"Erreur : {exc}")

    conn = db.connect(args.db)
    try:
        n = len(db.matches_missing_details(conn))
        if n:
            print(f"{n} parties sans sorts/items : récupération des détails…")
            backfill_details(conn, client)
        players = collect_players(client, args.tiers, args.players)
        print(f"{len(players)} joueurs uniques à scanner")
        stats = crawl(conn, client, players, min(args.matches, 100), args.max_age_h)
        print("Terminé :", stats)
        print(f"Base : {db.count_matches(conn)} parties au total")
    except RiotAuthError as exc:
        sys.exit(f"Arrêt : {exc}")
    except KeyboardInterrupt:
        print("\nInterrompu. Les données déjà récupérées sont sauvegardées, relance pour reprendre.")
    finally:
        conn.commit()
        conn.close()


if __name__ == "__main__":
    main()
