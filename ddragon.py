"""Liste des champions jouables via Data Dragon (CDN statique public, sans clé API)."""
import time

import requests

BASE = "https://ddragon.leagueoflegends.com"
CACHE_TTL = 6 * 3600

_cache = {"at": 0.0, "data": None}


def get_champions():
    """Renvoie {"version": str, "champions": [{"id", "name", "icon"}]} trié par nom.

    `id` est le championName stocké en base (ex. "MissFortune", "Kaisa").
    En cas d'échec réseau, renvoie le dernier cache connu, sinon une liste vide.
    """
    now = time.time()
    if _cache["data"] and now - _cache["at"] < CACHE_TTL:
        return _cache["data"]
    try:
        version = requests.get(f"{BASE}/api/versions.json", timeout=5).json()[0]
        raw = requests.get(f"{BASE}/cdn/{version}/data/fr_FR/champion.json", timeout=5).json()["data"]
        champs = sorted(
            ({"id": c["id"], "name": c["name"], "icon": f"{BASE}/cdn/{version}/img/champion/{c['image']['full']}"}
             for c in raw.values()),
            key=lambda c: c["name"].casefold(),
        )
        _cache.update(at=now, data={"version": version, "champions": champs})
    except (requests.RequestException, KeyError, IndexError, ValueError):
        if not _cache["data"]:
            return {"version": None, "champions": []}
    return _cache["data"]


_assets = {"at": 0.0, "data": None}


def get_assets():
    """Icônes et noms pour l'affichage des parties : champions (clé en minuscules), items, sorts d'invocateur.

    Les noms de champion de l'API de parties diffèrent parfois d'une casse de Data Dragon (FiddleSticks),
    d'où la clé en minuscules.
    """
    now = time.time()
    if _assets["data"] and now - _assets["at"] < CACHE_TTL:
        return _assets["data"]
    try:
        info = get_champions()
        version = info["version"]
        if not version:
            raise ValueError("pas de version")
        champs = {c["id"].lower(): {"name": c["name"], "icon": c["icon"]} for c in info["champions"]}
        items_raw = requests.get(f"{BASE}/cdn/{version}/data/fr_FR/item.json", timeout=8).json()["data"]
        items = {int(k): {"name": v["name"], "icon": f"{BASE}/cdn/{version}/img/item/{v['image']['full']}"}
                 for k, v in items_raw.items()}
        spells_raw = requests.get(f"{BASE}/cdn/{version}/data/fr_FR/summoner.json", timeout=8).json()["data"]
        spells = {int(v["key"]): {"name": v["name"], "icon": f"{BASE}/cdn/{version}/img/spell/{v['image']['full']}"}
                  for v in spells_raw.values()}
        _assets.update(at=now, data={"champions": champs, "items": items, "spells": spells})
    except (requests.RequestException, KeyError, IndexError, ValueError):
        if not _assets["data"]:
            return {"champions": {}, "items": {}, "spells": {}}
    return _assets["data"]
