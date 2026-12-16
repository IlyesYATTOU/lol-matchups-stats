# LoL · Matchups Master+

Application web Flask qui recherche des parties ranked solo de joueurs Master+ (Master, Grand Master, Challenger) et calcule les statistiques de matchups ADC / support, alliés contre ennemis.

## Fonctionnement

1. **Le crawler** (`crawler.py`) récupère les meilleurs joueurs de chaque palier via l'API Riot, puis leurs dernières parties ranked solo, et les stocke dans une base SQLite locale.
2. **L'interface web** (`app.py`) interroge cette base. Tu choisis les ADC et supports alliés et ennemis, le palier minimum et le patch, puis tu obtiens le nombre de parties, le winrate côté allié, la durée moyenne et la liste des parties.

L'app ne parle à l'API Riot que pour vérifier la clé saisie. Toutes les recherches se font sur la base locale : il faut donc lancer le crawler avant d'utiliser l'interface.

## Structure

```
lol_stats/
├── app.py              # Interface Flask, popup de clé API, routes
├── crawler.py          # Récupération des parties (ligne de commande)
├── config.py           # Lecture/écriture de .env
├── db.py               # Schéma SQLite, insertion, requêtes de matchups
├── riot_client.py      # Client API Riot avec limitation de débit
├── requirements.txt
├── .env.example        # Modèle des variables d'environnement
├── CLAUDE.md           # Consignes pour les agents
├── discussion.md       # Canal de discussion entre agents
└── templates/
    └── index.html      # Interface (formulaire, résultats, popup)
```

## Parties perso : import de replays

Page `/custom`, ou en ligne de commande :

```bash
python import_replays.py "chemin/vers/Replays"
```

Tout le contenu est enregistré dans les tables `replay*` (compter environ la taille du fichier, soit 8 à 27 Mo par partie).

## Installation

Python 3.10 ou plus récent.

```bash
pip install -r requirements.txt
```

Les secrets sont stockés dans `.env` (ignoré par git, voir `.env.example`).

## Utilisation

### 1. Remplir la base avec le crawler

```bash
# la clé est lue dans .env (RIOT_API_KEY) : saisis-la d'abord dans l'interface web,
# ou ajoute RIOT_API_KEY=RGAPI-xxxxxxxx à la main dans .env
python crawler.py --platform euw1 --tiers master grandmaster challenger --players 100 --matches 20
```

Options :

| Option | Défaut | Rôle |
|---|---|---|
| `--platform` | `euw1` | Plateforme Riot (`euw1`, `na1`, `kr`, ...) |
| `--tiers` | les trois paliers | Paliers à scanner |
| `--players` | `100` | Nombre max de joueurs par palier, les meilleurs LP d'abord (`0` = tous) |
| `--matches` | `20` | Parties récupérées par joueur (max 100) |
| `--max-age-h` | `12` | Un joueur déjà scanné depuis moins de N heures est sauté |
| `--db` | `lol_stats.db` | Fichier SQLite (ou variable `LOL_DB`) |

Le crawler peut être relancé à tout moment : les parties déjà connues ne sont pas re-téléchargées. Un Ctrl+C sauvegarde ce qui est déjà récupéré.

> **Durée** : avec une clé de développement (100 requêtes toutes les 2 minutes), un passage complet de 100 joueurs par palier avec 20 parties chacun prend entre 40 minutes et 2 heures.

### 2. Lancer l'interface

```bash
python app.py
```

Puis ouvre [http://127.0.0.1:5000](http://127.0.0.1:5000) : l'accueil liste les outils, « 2v2 Tools » (`/2v2`) contient la recherche de matchups, les duos ADC / support et la collecte des parties.

À l'ouverture, un popup demande la clé API Riot (sauf si `.env` en contient déjà une valide). Elle est vérifiée auprès de Riot : si elle est refusée, le popup l'indique. Une fois validée, elle est enregistrée dans `.env` et les filtres apparaissent. « Changer de clé API » la retire de `.env`.

### Filtres

- **Palier minimum** : Master+ (tous), Grand Master+ ou Challenger.
- **Patch** : tous les patchs, ou un patch précis.
- **ADC allié / Support allié / ADC ennemi / Support ennemi** : optionnels. Sans sélection, le slot n'est pas filtré.

## Points importants

- **Perspective des statistiques** : chaque partie est comptée pour chaque équipe qui respecte les filtres. Le winrate est celui de l'équipe « alliée ». Sans filtre allié, une même partie peut donc apparaître deux fois.
- **Rôles** : le matchup repose sur le champ `teamPosition` de Riot (BOTTOM, UTILITY). Les parties où ce rôle est absent ne sont pas prises en compte pour les filtres.
- **Palier** : une partie est classée selon le palier le plus haut d'un joueur qui l'a trouvée, pas selon le rang de tous ses joueurs.
- **Parties exclues** : seules les parties ranked solo (file 420) de plus de 5 minutes sont conservées.
- **Clé de développement** : elle expire régulièrement. Régénère-la sur le [portail développeur Riot](https://developer.riotgames.com) et ressaisis-la dans le popup.

## Variables d'environnement

| Variable | Utilisée par | Rôle |
|---|---|---|
| `RIOT_API_KEY` | `app.py`, `crawler.py` | Clé Riot, écrite dans `.env` par le popup |
| `LOL_DB` | `crawler.py`, `app.py` | Chemin de la base SQLite (défaut : `lol_stats.db`) |
| `RIOT_PLATFORM` | `app.py` | Plateforme utilisée pour vérifier la clé (défaut : `euw1`) |
| `FLASK_SECRET_KEY` | `app.py` | Clé de signature des sessions. Générée automatiquement dans `.env` au premier lancement |
| `PORT` | `app.py` | Port du serveur (défaut : `5000`) |

## Limites connues

- La clé est stockée en clair dans `.env` (droits 600) : ne le partage ni ne le commite.
- L'interface affiche au maximum 200 parties ; les statistiques portent sur l'ensemble des parties correspondantes.
- Le crawler suppose que l'endpoint league-v4 renvoie un `puuid` pour chaque joueur. Les entrées sans `puuid` sont ignorées et signalées dans la console.

## Dépannage

- **« Cette clé ne fonctionne pas »** : la clé est expirée ou mal copiée. Régénère-la sur le portail Riot.
- **« Impossible de vérifier la clé »** : l'API Riot ne répond pas ou ta connexion est coupée. Réessaie.
- **« La base est vide »** : lance `python crawler.py` avant d'ouvrir l'interface, ou vérifie que `LOL_DB` pointe vers la bonne base.
- **Erreur 429 dans le crawler** : normal, le client attend automatiquement le délai demandé par Riot.
