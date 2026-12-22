"""Isolation des tests : ni le .env du projet ni la vraie base ne doivent être lus ou modifiés."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# À définir avant l'import de `app`, qui génère sinon un secret et l'écrit dans .env.
os.environ["FLASK_SECRET_KEY"] = "secret-de-test"

import config  # noqa: E402  (après la variable ci-dessus)


@pytest.fixture(autouse=True)
def env_isole(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("RIOT_API_KEY", "")
