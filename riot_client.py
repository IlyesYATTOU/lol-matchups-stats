"""Client minimal pour l'API Riot (league-v4 + match-v5) avec limitation de débit."""
import threading
import time
from collections import deque

import requests

# Routage régional pour match-v5. league-v4 utilise directement la plateforme.
REGION_BY_PLATFORM = {
    "euw1": "europe", "eun1": "europe", "tr1": "europe", "ru": "europe",
    "na1": "americas", "br1": "americas", "la1": "americas", "la2": "americas",
    "kr": "asia", "jp1": "asia",
    "oc1": "sea", "ph2": "sea", "sg2": "sea", "th2": "sea", "tw2": "sea", "vn2": "sea",
}

PLATFORM_LABELS = {
    "euw1": "EUW", "eun1": "EUNE", "tr1": "TR", "ru": "RU",
    "na1": "NA", "br1": "BR", "la1": "LAN", "la2": "LAS",
    "kr": "KR", "jp1": "JP",
    "oc1": "OCE", "ph2": "PH", "sg2": "SG", "th2": "TH", "tw2": "TW", "vn2": "VN",
}

# Limites d'une clé de développement : 20 requêtes/s et 100 requêtes/2 min.
SHORT_WINDOW = (20, 1.0)
LONG_WINDOW = (100, 120.0)


def estimate_seconds(requests_count):
    """Durée minimale pour émettre N requêtes sans dépasser les limites (la fenêtre de 2 min est la plus contraignante)."""
    per_req = max(SHORT_WINDOW[1] / SHORT_WINDOW[0], LONG_WINDOW[1] / LONG_WINDOW[0])
    return requests_count * per_req


class RiotError(Exception):
    pass


KEY_URL = "https://developer.riotgames.com/"  # page où régénérer la clé de développement (valable 24 h)


class RiotAuthError(RiotError):
    """Clé absente, invalide ou expirée."""


def expired_key_message(status=401):
    """Message affiché quand Riot refuse la clé : dit qu'elle est expirée et où la régénérer."""
    head = "Clé API expirée" if status == 401 else f"Clé API refusée (HTTP {status}), probablement expirée"
    return f"{head}. Régénère-la sur {KEY_URL} puis colle-la dans l'interface (ou dans .env)."


class RateLimiter:
    """Fenêtres glissantes thread-safe pour respecter les deux limites."""

    def __init__(self):
        self._lock = threading.Lock()
        self._short = deque()
        self._long = deque()

    def acquire(self):
        while True:
            with self._lock:
                now = time.monotonic()
                while self._short and now - self._short[0] >= SHORT_WINDOW[1]:
                    self._short.popleft()
                while self._long and now - self._long[0] >= LONG_WINDOW[1]:
                    self._long.popleft()

                wait = 0.0
                if len(self._short) >= SHORT_WINDOW[0]:
                    wait = max(wait, SHORT_WINDOW[1] - (now - self._short[0]))
                if len(self._long) >= LONG_WINDOW[0]:
                    wait = max(wait, LONG_WINDOW[1] - (now - self._long[0]))

                if wait <= 0:
                    self._short.append(now)
                    self._long.append(now)
                    return
            time.sleep(wait + 0.01)


class RiotClient:
    def __init__(self, api_key, platform="euw1", limiter=None):
        if not api_key:
            raise RiotAuthError("RIOT_API_KEY est absente de .env : saisis-la dans l'interface web ou ajoute-la à la main.")
        if platform not in REGION_BY_PLATFORM:
            raise ValueError(f"Plateforme inconnue : {platform}")
        self.platform = platform
        self.region = REGION_BY_PLATFORM[platform]
        self.session = requests.Session()
        self.session.headers["X-Riot-Token"] = api_key
        self.limiter = limiter or RateLimiter()  # partagé entre régions : on reste sous la limite globale de la clé
        self.requests_made = 0  # requêtes réellement émises (sert à l'estimation du temps restant)

    def _get(self, url, params=None):
        for attempt in range(5):
            self.limiter.acquire()
            self.requests_made += 1
            try:
                r = self.session.get(url, params=params, timeout=10)
            except requests.RequestException:
                time.sleep(2 ** attempt)
                continue

            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            if r.status_code in (401, 403):
                raise RiotAuthError(expired_key_message(r.status_code))
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After", 2)) + 0.5)
                continue
            if r.status_code >= 500:
                time.sleep(2 ** attempt)
                continue
            raise RiotError(f"HTTP {r.status_code} sur {url}")

        raise RiotError(f"Échec après plusieurs tentatives : {url}")

    def _platform_url(self, path):
        return f"https://{self.platform}.api.riotgames.com{path}"

    def _regional_url(self, path):
        return f"https://{self.region}.api.riotgames.com{path}"

    def league(self, tier):
        """Entrées de la ligue solo/duo : tier = 'master', 'grandmaster' ou 'challenger'."""
        data = self._get(self._platform_url(f"/lol/league/v4/{tier}leagues/by-queue/RANKED_SOLO_5x5"))
        return (data or {}).get("entries", [])

    def match_ids(self, puuid, count=20, queue=420, start_time=None):
        """start_time : timestamp en secondes, ne renvoie que les parties postérieures."""
        params = {"queue": queue, "start": 0, "count": count}
        if start_time:
            params["startTime"] = int(start_time)
        data = self._get(self._regional_url(f"/lol/match/v5/matches/by-puuid/{puuid}/ids"), params)
        return data or []

    def match(self, match_id):
        return self._get(self._regional_url(f"/lol/match/v5/matches/{match_id}"))

    def timeline(self, match_id):
        """Frames minute par minute (or) et événements (kills) d'une partie."""
        return self._get(self._regional_url(f"/lol/match/v5/matches/{match_id}/timeline"))

    def solo_rank(self, puuid):
        """Rang solo/duo actuel d'un joueur (1 requête league-v4) : {"tier", "division", "lp", "wins", "losses"}.

        {"tier": None} si le joueur n'est pas classé en solo/duo ; ce n'est PAS le rang qu'il avait pendant la partie.
        """
        entries = self._get(self._platform_url(f"/lol/league/v4/entries/by-puuid/{puuid}")) or []
        for e in entries:
            if e.get("queueType") == "RANKED_SOLO_5x5":
                return {"tier": e.get("tier"), "division": e.get("rank"), "lp": e.get("leaguePoints", 0),
                        "wins": e.get("wins", 0), "losses": e.get("losses", 0)}
        return {"tier": None}

    def check_key(self):
        """Appel léger pour vérifier la clé. Lève RiotAuthError si refusée, RiotError si l'API est injoignable."""
        self._get(self._platform_url("/lol/platform/v3/champion-rotations"))
        return True
