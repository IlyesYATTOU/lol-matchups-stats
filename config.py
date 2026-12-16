"""Configuration : chargement et écriture du fichier .env (clé API Riot, secret Flask...)."""
import os
import re
import secrets
from pathlib import Path

from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parent / ".env"

load_dotenv(ENV_PATH)


def set_env_var(name, value):
    """Écrit ou remplace NAME=value dans .env (droits 600) et met à jour os.environ."""
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
        raise ValueError(f"Nom de variable invalide : {name}")
    if "\n" in value or "\r" in value:
        raise ValueError("Valeur invalide : retour à la ligne interdit")

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    new_line = f"{name}={value}"
    for i, line in enumerate(lines):
        if re.match(rf"\s*{name}\s*=", line):
            lines[i] = new_line
            break
    else:
        lines.append(new_line)

    tmp = ENV_PATH.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, ENV_PATH)
    os.environ[name] = value


def remove_env_var(name):
    """Supprime NAME de .env et de os.environ."""
    if ENV_PATH.exists():
        lines = [l for l in ENV_PATH.read_text(encoding="utf-8").splitlines()
                 if not re.match(rf"\s*{name}\s*=", l)]
        ENV_PATH.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    os.environ.pop(name, None)


def get_secret_key():
    """Secret Flask persistant : généré une fois, stocké dans .env."""
    key = os.environ.get("FLASK_SECRET_KEY")
    if not key:
        key = secrets.token_hex(32)
        set_env_var("FLASK_SECRET_KEY", key)
    return key


def get_api_key():
    return os.environ.get("RIOT_API_KEY", "").strip()
