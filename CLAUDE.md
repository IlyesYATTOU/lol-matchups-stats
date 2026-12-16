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
| `crawl_service.py` | Collecte en tâche de fond (thread), pilotée par l'interface |
| `rofl.py` | Lecture minimale d'un `.rofl` (métadonnées + identifiant de partie), jamais les positions |
| `rofl_payload.py` | Contenu binaire ROFL2 (blocs zstd, paquets) ; morts et niveaux retrouvés par recoupement avec le score |
| `replay_db.py` | Tables `replay*` : tout le contenu des replays importés (fichier reconstructible à l'octet près) |
| `import_replays.py` | CLI d'import d'un fichier ou d'un dossier de replays |
| `scoreboard.py` | Tableau des scores d'un replay importé (page Parties perso) |
| `team_stats.py`, `templates/custom_role.html` | Menus par rôle de « Parties perso » (`/custom/support`) : stats cumulées d'un joueur face au même rôle adverse |
| `templates/custom.html`, `static/custom.js` | Outil « Parties perso » (`/custom`) : import d'un `.rofl`, sans clé API |
| `macro.py` | Positions/événements d'une partie depuis la timeline Riot (page Rofl2Macro) |
| `ddragon.py` | Champions, items, sorts et derniers patchs via Data Dragon (sans clé) |
| `templates/base.html` | Layout commun + navbar (un lien par outil) |
| `templates/home.html` | Accueil minimal (`/`) |
| `templates/macro.html`, `static/macro.js` | Outil « Rofl2Macro » (`/macro`) : carte animée des déplacements |
| `templates/index.html`, `duo.html` | Outil « 2v2 Tools » (`/2v2`, `/2v2/duo/<adc>/<sup>`) |
| `static/` | `style.css` (partagé), `combo.js` (sélecteur de champion) |

## Règles

- **Secrets** : la clé Riot et `FLASK_SECRET_KEY` vivent dans `.env` (ignoré par git, droits 600). Toute écriture passe par `config.set_env_var`. Ne jamais les mettre en dur, les logger, ni les commiter. `.env.example` documente les variables.
- La clé saisie dans le popup est validée auprès de Riot **avant** d'être écrite dans `.env`. Le crawler lit la même clé via `config.get_api_key()`.
- `lol_stats.db` et `.venv/` ne sont pas versionnés.
- Toujours passer par `RiotClient` pour parler à Riot (rate limiting, gestion 429/401).
- Seules les parties ranked solo (queue 420) de plus de 5 min sont conservées.
- Le dépôt git a sa racine dans `~` (pas dans ce dossier) : ne fais `git add` que de fichiers de `lol_stats/`, jamais `git add -A` ni `git add .` depuis `~`.
- Nouvel outil = nouvelle page qui étend `base.html`, avec son lien dans la navbar.
- Interface et commentaires en français, noms de code en anglais.

## Coordination entre agents

Avant de commencer un travail, lis `discussion.md`. Ajoute-y tes décisions, questions et handoffs (format décrit en tête du fichier). Ne réécris pas les messages des autres, ajoute à la suite.
