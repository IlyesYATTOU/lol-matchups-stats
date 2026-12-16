"""Collecte des parties en tâche de fond, pilotée depuis l'interface web.

Un seul job à la fois. Le thread utilise sa propre connexion SQLite et un RiotClient
(donc le même rate limiting que le CLI). L'état est lu par /api/crawl/status.
"""
import threading
import time

import config
import crawler
import db
from riot_client import RiotAuthError, RiotClient, RiotError, estimate_seconds

MAX_PLAYERS_PER_TIER = 300
MAX_MATCHES_PER_PLAYER = 100


def estimate_requests(n_tiers, players_per_tier, matches_per_player):
    """Pire cas : 1 requête par palier, puis par joueur 1 (liste d'ids) + 1 par partie inconnue."""
    return n_tiers + n_tiers * players_per_tier * (1 + matches_per_player)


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

    def start(self, platform, tiers, players, matches, max_age_h=12):
        with self._lock:
            if self._state["status"] in ("running", "stopping"):
                return False, "Une collecte est déjà en cours."
            try:
                client = RiotClient(config.get_api_key(), platform)
            except RiotAuthError as exc:
                return False, str(exc)
            self._stop.clear()
            self._requests = 0
            self._state = {
                "status": "running", "phase": "players", "message": "Récupération des listes de joueurs…",
                "stats": {}, "total_matches": 0, "started_at": time.time(), "finished_at": None, "backfill": {},
                "params": {"platform": platform, "tiers": tiers, "players": players, "matches": matches},
            }
            self._thread = threading.Thread(
                target=self._run, args=(client, tiers, players, matches, max_age_h), daemon=True)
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
        per_player = 1 + st["params"]["matches"]  # pire cas tant qu'on n'a rien observé
        if s["players_done"] >= 3:
            per_player = max(1.0, requests_in_matches_phase / s["players_done"])
        return int(estimate_seconds(remaining * per_player))

    def _update(self, **kw):
        with self._lock:
            self._state.update(kw)

    def _run(self, client, tiers, players_per_tier, matches, max_age_h):
        conn = db.connect(self.db_path)
        final = {"status": "done", "message": "Collecte terminée."}
        try:
            def backfill_progress(b):
                with self._lock:
                    self._state["backfill"] = dict(b)
                    self._state["message"] = f"Mise à jour des parties existantes (sorts, items) : {b['done']}/{b['total']}"

            self._update(phase="backfill", message="Recherche des parties sans détails…")
            crawler.backfill_details(conn, client, progress=backfill_progress, stop=self._stop)
            if self._stop.is_set():
                raise _Stopped
            self._update(phase="players", message="Récupération des listes de joueurs…")
            players = crawler.collect_players(client, tiers, players_per_tier)
            self._req_at_matches_start = client.requests_made
            self._requests = client.requests_made
            self._update(phase="matches", message=f"{len(players)} joueurs à examiner.")

            def progress(stats):
                self._requests = client.requests_made
                with self._lock:
                    self._state["stats"] = dict(stats)
                    self._state["total_matches"] = db.count_matches(conn)
                    self._state["message"] = (
                        f"{stats['players_done']}/{stats['players_total']} joueurs · "
                        f"{stats['new_matches']} nouvelles parties · {stats['known_matches']} déjà connues (non retéléchargées)")

            stats = crawler.crawl(conn, client, players, matches, max_age_h, progress=progress, stop=self._stop)
            progress(stats)
            if self._stop.is_set():
                final = {"status": "stopped", "message": "Collecte interrompue. Les parties récupérées sont sauvegardées ; relance pour reprendre."}
        except _Stopped:
            final = {"status": "stopped", "message": "Collecte interrompue. Les parties récupérées sont sauvegardées ; relance pour reprendre."}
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

