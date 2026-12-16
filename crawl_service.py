"""Collecte des parties en tâche de fond, pilotée depuis l'interface web.

Un seul job à la fois, sur une ou plusieurs régions traitées l'une après l'autre. Le thread utilise sa propre
connexion SQLite et un limiteur de débit partagé par tous les clients (la limite est celle de la clé). L'état est lu par /api/crawl/status.
"""
import threading
import time

import config
import crawler
import db
import ddragon
from riot_client import PLATFORM_LABELS, RateLimiter, RiotAuthError, RiotClient, RiotError, estimate_seconds

MAX_PLAYERS_PER_TIER = 300
MAX_MATCHES_PER_PLAYER = 100


def estimate_requests(n_tiers, players_per_tier, matches_per_player, n_platforms=1):
    """Pire cas : 1 requête par palier, puis par joueur 1 (liste d'ids) + 2 par partie inconnue (partie + timeline).

    Le débit est celui de la clé, partagé entre régions : le temps s'additionne.
    """
    return n_platforms * (n_tiers + n_tiers * players_per_tier * (1 + 2 * matches_per_player))


class _Stopped(Exception):
    pass


class CrawlJob:
    def __init__(self, db_path):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._state = {"status": "idle", "phase": None, "message": "", "stats": {}, "total_matches": 0,
                       "started_at": None, "finished_at": None, "params": {}, "backfill": {}}
        self._req_at_matches_start = 0
        self._requests = 0

    # ----- API publique -----

    def start(self, platforms, tiers, players, matches, max_age_h=12, last_patches=0):
        with self._lock:
            if self._state["status"] in ("running", "stopping"):
                return False, "Une collecte est déjà en cours."
            try:
                key = config.get_api_key()
                RiotClient(key, platforms[0])  # lève RiotAuthError si la clé est absente
            except RiotAuthError as exc:
                return False, str(exc)
            allowed = None
            if last_patches:
                allowed = ddragon.get_recent_patches(last_patches)
                if not allowed:
                    return False, "Impossible de déterminer les derniers patchs (Data Dragon injoignable) : réessaie."
            self._stop.clear()
            self._requests = 0
            self._state = {
                "status": "running", "phase": "players", "message": "Récupération des listes de joueurs…",
                "stats": {}, "total_matches": 0, "started_at": time.time(), "finished_at": None, "backfill": {},
                "params": {"platforms": platforms, "tiers": tiers, "players": players, "matches": matches,
                           "patches": allowed or []},
            }
            self._thread = threading.Thread(
                target=self._run, args=(key, platforms, tiers, players, matches, max_age_h, allowed, last_patches), daemon=True)
            self._thread.start()
        return True, "Collecte lancée."

    def stop(self):
        with self._lock:
            if self._state["status"] != "running":
                return False
            self._state["status"] = "stopping"
            self._state["message"] = "Arrêt en cours (la partie en cours de traitement se termine)…"
        self._stop.set()
        return True

    def status(self):
        with self._lock:
            st = {**self._state, "stats": dict(self._state["stats"])}
            requests_made = self._requests
            req_at_start = self._req_at_matches_start
        end = st["finished_at"] or time.time()
        st["elapsed"] = int(end - st["started_at"]) if st["started_at"] else 0
        st["eta_seconds"] = self._eta(st, requests_made - req_at_start) if st["status"] in ("running", "stopping") else None
        return st

    # ----- interne -----

    @staticmethod
    def _eta(st, requests_in_matches_phase):
        """Temps restant = joueurs restants × requêtes moyennes par joueur ÷ débit autorisé."""
        s = st["stats"]
        if st["phase"] == "backfill" and st["backfill"]:
            b = st["backfill"]
            return int(estimate_seconds(b["total"] - b["done"]))  # sans compter la collecte qui suit
        if st["phase"] != "matches" or not s:
            return None
        remaining = s["players_total"] - s["players_done"]
        per_player = 1 + 2 * st["params"]["matches"]  # pire cas tant qu'on n'a rien observé
        if s["players_done"] >= 3:
            per_player = max(1.0, requests_in_matches_phase / s["players_done"])
        return int(estimate_seconds(remaining * per_player))

    def _update(self, **kw):
        with self._lock:
            self._state.update(kw)

    def _run(self, key, platforms, tiers, players_per_tier, matches, max_age_h, allowed_patches=None, last_patches=0):
        conn = db.connect(self.db_path)
        final = {"status": "done", "message": "Collecte terminée."}
        stopped = {"status": "stopped",
                   "message": "Collecte interrompue. Les parties récupérées sont sauvegardées ; relance pour reprendre."}
        limiter, clients = RateLimiter(), {}

        def get_client(platform):
            if platform not in clients:
                clients[platform] = RiotClient(key, platform, limiter)
            return clients[platform]

        def total_requests():
            return sum(c.requests_made for c in clients.values())

        try:
            def backfill_progress(b):
                with self._lock:
                    self._state["backfill"] = dict(b)
                    self._state["message"] = f"Mise à jour des parties existantes (détails, timeline) : {b['done']}/{b['total']}"

            self._update(phase="backfill", message="Recherche des parties sans détails…")
            crawler.backfill_details(conn, get_client, progress=backfill_progress, stop=self._stop)
            if self._stop.is_set():
                raise _Stopped

            # Listes de joueurs de toutes les régions d'abord : le total (et donc le temps restant) est alors exact.
            self._update(phase="players", message="Récupération des listes de joueurs…")
            lists = {}
            for platform in platforms:
                lists[platform] = crawler.collect_players(get_client(platform), tiers, players_per_tier)
                if self._stop.is_set():
                    raise _Stopped
            keys = ("players_total", "players_done", "players_skipped", "new_matches", "known_matches", "errors", "other_patch")
            per_platform = {pl: {k: 0 for k in keys} | {"players_total": crawler.pending_count(conn, lists[pl], max_age_h)}
                            for pl in platforms}
            self._req_at_matches_start = self._requests = total_requests()
            self._update(phase="matches", message=f"{sum(len(v) for v in lists.values())} joueurs à examiner.")

            def make_progress(platform):
                def progress(stats):
                    self._requests = total_requests()
                    per_platform[platform] = dict(stats)
                    agg = {k: sum(v[k] for v in per_platform.values()) for k in keys}
                    with self._lock:
                        self._state["stats"] = agg
                        self._state["total_matches"] = db.count_matches(conn)
                        self._state["message"] = (
                            f"{PLATFORM_LABELS.get(platform, platform)} · {agg['players_done']}/{agg['players_total']} joueurs · "
                            f"{agg['new_matches']} nouvelles parties · {agg['known_matches']} déjà connues (non retéléchargées)")
                return progress

            for platform in platforms:
                progress = make_progress(platform)
                stats = crawler.crawl(conn, get_client(platform), lists[platform], matches, max_age_h,
                                      progress=progress, stop=self._stop, allowed_patches=allowed_patches,
                                      since=ddragon.patch_window_start(last_patches) if last_patches else None)
                progress(stats)
                if self._stop.is_set():
                    final = stopped
                    break
        except _Stopped:
            final = stopped
        except RiotAuthError as exc:
            final = {"status": "error", "message": f"Arrêt : {exc}"}
        except RiotError as exc:
            final = {"status": "error", "message": f"Erreur Riot : {exc}"}
        except Exception as exc:  # le thread ne doit jamais mourir en silence
            final = {"status": "error", "message": f"Erreur inattendue : {type(exc).__name__}: {exc}"}
        finally:
            conn.commit()
            conn.close()
            self._update(finished_at=time.time(), phase=None, **final)
