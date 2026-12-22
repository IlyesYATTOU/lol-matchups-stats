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
import ddragon
from riot_client import REGION_BY_PLATFORM, RateLimiter, RiotAuthError, RiotClient, RiotError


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


def fetch_timeline(conn, client, match_id):
    """Télécharge et stocke la timeline d'une partie (404 : marquée indisponible pour ne pas être redemandée)."""
    data = client.timeline(match_id)
    if data:
        db.update_timeline(conn, match_id, data)
    else:
        db.mark_timeline_unavailable(conn, match_id)


def pending_count(conn, players, max_age_h):
    """Nombre de joueurs qui seront réellement scannés (les autres l'ont été récemment)."""
    return sum(1 for p in players if not db.player_recently_scanned(conn, p, max_age_h))


def backfill_details(conn, get_client, progress=None, stop=None, timelines=True):
    """Complète les parties stockées avant l'ajout des détails (sorts, items, pseudos, dégâts) et des timelines.

    Une requête Riot par étape. Les parties déjà complètes ne sont jamais redemandées.
    get_client(platform) renvoie le client de la région de la partie (KR_… doit être demandée au serveur asia).
    """
    jobs = [(m, "details") for m in db.matches_missing_details(conn)]
    if timelines:
        jobs += [(m, "timeline") for m in db.matches_missing_timeline(conn)]
    stats = {"total": len(jobs), "done": 0, "errors": 0}
    if progress:
        progress(stats)
    for match_id, kind in jobs:
        if stop is not None and stop.is_set():
            break
        try:
            client = get_client(db.match_platform(match_id))
            if kind == "details":
                data = client.match(match_id)
                if data:
                    db.update_details(conn, data)
                else:
                    db.mark_details_unavailable(conn, match_id)
            else:
                fetch_timeline(conn, client, match_id)
        except RiotAuthError:
            raise
        except RiotError as exc:
            stats["errors"] += 1
            print(f"  erreur sur {match_id} ({kind}) : {exc}", file=sys.stderr)
            continue
        conn.commit()
        stats["done"] += 1
        if progress:
            progress(stats)
    return stats


def crawl(conn, client, players, per_player, max_age_h, progress=None, stop=None, timelines=True,
          allowed_patches=None, since=None):
    """Parcourt les joueurs et stocke leurs parties inconnues.

    progress(stats) est appelé après chaque joueur ; stop est un threading.Event pour interrompre proprement.
    Une partie déjà téléchargée (stockée ou ignorée) n'est jamais redemandée à Riot.
    allowed_patches (ex. ["16.24", "16.23"]) : les parties d'un autre patch sont ignorées (et mémorisées comme vues) ;
    since (secondes) borne la recherche dans le temps côté Riot.
    """
    todo = [(p, r) for p, r in players.items() if not db.player_recently_scanned(conn, p, max_age_h)]
    stats = {"players_total": len(todo), "players_done": 0, "players_skipped": len(players) - len(todo),
             "new_matches": 0, "known_matches": 0, "errors": 0, "other_patch": 0}
    if progress:
        progress(stats)

    for i, (puuid, rank) in enumerate(todo, 1):
        if stop is not None and stop.is_set():
            break

        interrupted = False
        for match_id in client.match_ids(puuid, count=per_player, start_time=since):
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
            if data and allowed_patches and db.patch_of(data) not in allowed_patches:
                stats["other_patch"] += 1  # trop ancienne : ni stockée, ni redemandée
            elif data and db.insert_match(conn, client.platform.upper(), data, rank):
                stats["new_matches"] += 1
            db.mark_match_seen(conn, match_id)  # même ignorée (remake) ou introuvable : ne pas la redemander
            conn.commit()
            if timelines and data and db.match_exists(conn, match_id):
                try:
                    fetch_timeline(conn, client, match_id)  # en cas d'échec : NULL, rattrapé à la prochaine collecte
                    conn.commit()
                except RiotAuthError:
                    raise
                except RiotError as exc:
                    stats["errors"] += 1
                    print(f"  erreur timeline {match_id} : {exc}", file=sys.stderr)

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
    ap.add_argument("--platform", nargs="+", default=["euw1"], choices=sorted(REGION_BY_PLATFORM),
                    help="une ou plusieurs régions, ex. --platform euw1 kr na1")
    ap.add_argument("--tiers", nargs="+", default=["master", "grandmaster", "challenger"],
                    choices=list(db.TIER_RANK))
    ap.add_argument("--players", type=int, default=100, help="nombre max de joueurs par palier (0 = tous)")
    ap.add_argument("--matches", type=int, default=20, help="parties récupérées par joueur (max 100)")
    ap.add_argument("--max-age-h", type=float, default=12,
                    help="ne rescanne pas un joueur déjà scanné depuis moins de N heures")
    ap.add_argument("--last-patches", type=int, default=0, metavar="N",
                    help="ne garder que les parties des N derniers patchs (0 = pas de limite)")
    ap.add_argument("--db", default=os.environ.get("LOL_DB", "lol_stats.db"))
    args = ap.parse_args()

    key, limiter, clients = config.get_api_key(), RateLimiter(), {}  # un seul limiteur : la limite est celle de la clé

    def get_client(platform):
        if platform not in clients:
            clients[platform] = RiotClient(key, platform, limiter)
        return clients[platform]

    try:
        get_client(args.platform[0])  # lève RiotAuthError si la clé est absente
    except RiotAuthError as exc:
        sys.exit(f"Erreur : {exc}")

    conn = db.connect(args.db)
    try:
        n = len(db.matches_missing_details(conn)) + len(db.matches_missing_timeline(conn))
        if n:
            print(f"{n} étapes à compléter (détails, timeline) : rattrapage…")
            backfill_details(conn, get_client)
        allowed = since = None
        if args.last_patches:
            allowed = ddragon.get_recent_patches(args.last_patches)
            if not allowed:
                sys.exit("Impossible de déterminer les derniers patchs (Data Dragon injoignable).")
            since = ddragon.patch_window_start(args.last_patches)
            print(f"Patchs retenus : {', '.join(allowed)}")
        for platform in args.platform:
            print(f"=== {platform} ===")
            client = get_client(platform)
            players = collect_players(client, args.tiers, args.players)
            print(f"{len(players)} joueurs uniques à scanner")
            stats = crawl(conn, client, players, min(args.matches, 100), args.max_age_h,
                          allowed_patches=allowed, since=since)
            print("Terminé :", stats)
        print(f"Base : {db.count_matches(conn)} parties au total")
    except RiotAuthError as exc:
        sys.exit(f"Arrêt : {exc}")
    except RiotError as exc:
        sys.exit(f"Erreur Riot : {exc}. Les données déjà récupérées sont sauvegardées, relance pour reprendre.")
    except KeyboardInterrupt:
        print("\nInterrompu. Les données déjà récupérées sont sauvegardées, relance pour reprendre.")
    finally:
        conn.commit()
        conn.close()


if __name__ == "__main__":
    main()
