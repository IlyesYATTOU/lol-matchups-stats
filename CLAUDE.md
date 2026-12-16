# CLAUDE.md — LoL Matchups Master+

Web app Flask d'aide à League of Legends : un crawler stocke dans SQLite les parties ranked solo de joueurs Master+, l'interface calcule les stats de matchups ADC/support (alliés vs ennemis). Voir `README.md` pour l'usage.

## Commandes

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py                 # interface sur http://127.0.0.1:5000
python crawler.py --platform euw1 --players 100 --matches 20   # remplit la base
```

Pas de suite de tests pour l'instant. Si tu en ajoutes (pytest), mocke l'API Riot : ne fais jamais d'appel réel dans les tests.

## Architecture

| Fichier | Rôle |
|---|---|
| `app.py` | Routes Flask, popup de clé API, session |
| `config.py` | Lecture/écriture de `.env` (clé Riot, secret Flask) |
| `riot_client.py` | Client API Riot + limitation de débit (20 req/s, 100 req/2 min) |
| `crawler.py` | CLI de collecte des parties |
| `db.py` | Schéma SQLite, insertion, requêtes de matchups |
| `templates/index.html` | Interface unique |

## Règles

- **Secrets** : la clé Riot et `FLASK_SECRET_KEY` vivent dans `.env` (ignoré par git, droits 600). Toute écriture passe par `config.set_env_var`. Ne jamais les mettre en dur, les logger, ni les commiter. `.env.example` documente les variables.
- La clé saisie dans le popup est validée auprès de Riot **avant** d'être écrite dans `.env`. Le crawler lit la même clé via `config.get_api_key()`.
- `lol_stats.db` et `.venv/` ne sont pas versionnés.
- Toujours passer par `RiotClient` pour parler à Riot (rate limiting, gestion 429/401).
- Seules les parties ranked solo (queue 420) de plus de 5 min sont conservées.
- Le dépôt git a sa racine dans `~` (pas dans ce dossier) : ne fais `git add` que de fichiers de `lol_stats/`, jamais `git add -A` ni `git add .` depuis `~`.
- Interface et commentaires en français, noms de code en anglais.

## Coordination entre agents

Avant de commencer un travail, lis `discussion.md`. Ajoute-y tes décisions, questions et handoffs (format décrit en tête du fichier). Ne réécris pas les messages des autres, ajoute à la suite.
