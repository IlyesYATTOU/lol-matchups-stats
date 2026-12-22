"""Tests des pages web et de la ligne de commande sur une base vide, sans aucun appel réseau."""
import sys

import pytest

import app as appmod
import crawler
import ddragon
from riot_client import RiotError


@pytest.fixture
def client(monkeypatch, tmp_path):
    """Session ouverte, Data Dragon injoignable."""
    def injoignable(*args, **kwargs):
        raise ddragon.requests.ConnectionError("hors ligne")

    monkeypatch.setattr(ddragon.requests, "get", injoignable)
    monkeypatch.setattr(ddragon, "_cache", {"at": 0.0, "data": None})
    monkeypatch.setattr(ddragon, "_assets", {"at": 0.0, "data": None})
    monkeypatch.setattr(ddragon, "_patch_cache", {"at": 0.0, "data": []})
    monkeypatch.setattr(appmod, "DB_PATH", str(tmp_path / "t.db"))
    c = appmod.app.test_client()
    with c.session_transaction() as s:
        s["authed"] = True
    return c


@pytest.mark.parametrize("url", ["/", "/2v2", "/2v2?tier=master&patch=last3", "/2v2/duo/Jinx/Lulu", "/macro"])
def test_pages_utilisables_sans_data_dragon(client, url):
    r = client.get(url)
    assert r.status_code == 200
    assert 'src="None"' not in r.get_data(as_text=True)


def test_purge_refusee_sans_data_dragon(client):
    assert client.post("/api/purge", json={"confirm": True}).status_code == 503


def test_cli_erreur_riot_sans_trace(monkeypatch, tmp_path):
    class ClientEnPanne:
        def __init__(self, key, platform, limiter=None):
            pass

        def league(self, tier):
            raise RiotError("HTTP 400")

    monkeypatch.setattr(crawler, "RiotClient", ClientEnPanne)
    monkeypatch.setattr(sys, "argv", ["crawler.py", "--db", str(tmp_path / "t.db")])
    with pytest.raises(SystemExit) as exc:
        crawler.main()
    assert "Erreur Riot : HTTP 400" in str(exc.value)
