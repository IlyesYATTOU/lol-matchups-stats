# LoL Matchups — Statistiques des duos ADC / support en Master+

Application web Flask qui collecte des parties classées de *League of Legends* de niveau Master, Grandmaster et Challenger, puis calcule les statistiques des duos ADC / support.

**Technologies** : Python, Flask, SQLite, JavaScript, API Riot

## Aperçu

**2v2 Tools** : classement des duos par taux de victoire et par popularité.

![Classement des duos ADC et support](captures/classement-duos.png)

**Rofl2Macro** : position des dix joueurs, écart d'or et objectifs à chaque instant de la partie.

![Carte animée des déplacements d'une partie](captures/rofl2macro.png)

<details>
<summary><b>Page de duo</b> : écart d'or, KDA, sorts et objets de Jinx et Lulu</summary>

![Statistiques détaillées du duo Jinx et Lulu](captures/page-duo.png)

</details>

Ces captures utilisent des parties simulées : les statistiques affichées ne sont pas réelles. Les images de *League of Legends* appartiennent à Riot Games, qui n'est pas associé à ce projet.

## Fonctionnalités

- **2v2 Tools** (`/2v2`) : taux de victoire et durée moyenne des matchups ADC / support, avec filtres par champion, palier et patch
- **Page de duo** (`/2v2/duo/<adc>/<support>`) : sorts, objets, dégâts, écart d'or et KDA avant et après 15 minutes, au global ou contre une botlane choisie
- **Rofl2Macro** (`/macro`) : carte animée des déplacements d'une partie, à partir d'un fichier `.rofl` ou d'un identifiant de partie
- **Collecte** : depuis l'interface ou en ligne de commande, dans une base SQLite locale

## Installation

Prérequis : Python 3.10 ou plus récent et une clé du [portail développeur Riot](https://developer.riotgames.com).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Lancement

```bash
python app.py
```

Ouvrez http://127.0.0.1:5000 et saisissez votre clé Riot. Elle est vérifiée, puis enregistrée dans `.env`, qui n'est pas versionné. Une clé de développement expire régulièrement : il faut alors la renouveler. « Changer de clé API » l'efface de `.env`.

La base est vide au départ. Remplissez-la depuis l'interface ou avec le crawler :

```bash
python crawler.py --platform euw1 --players 100 --matches 20
```

| Option | Rôle | Défaut |
|---|---|---|
| `--platform` | Une ou plusieurs plateformes Riot (`euw1`, `na1`, `kr`…) | `euw1` |
| `--tiers` | Paliers à parcourir | les trois |
| `--players` | Joueurs par palier (`0` = tous) | 100 |
| `--matches` | Parties par joueur (100 au maximum) | 20 |
| `--max-age-h` | Ignore les joueurs déjà parcourus depuis moins de N heures | 12 |
| `--last-patches` | Ne garde que les parties des N derniers patchs (`0` = pas de limite) | 0 |
| `--db` | Fichier SQLite | `LOL_DB`, sinon `lol_stats.db` |

Une clé de développement est limitée à 100 requêtes toutes les 2 minutes. Avec les valeurs par défaut, l'interface annonce au pire 12 303 requêtes, soit environ 4 heures. Les parties communes à plusieurs joueurs ne sont téléchargées qu'une fois. La collecte peut être interrompue et reprise.

## Exemple

1. Dans **2v2 Tools**, choisissez `Jinx` comme ADC allié et `Lulu` comme support ennemi, puis **Rechercher**. La page affiche le nombre de parties, le taux de victoire et la durée moyenne ; un clic sur une partie ouvre sa draft complète.
2. Cliquez sur un duo du classement pour ouvrir sa page, par exemple `/2v2/duo/Jinx/Lulu`, puis choisissez une botlane ennemie pour recalculer les statistiques.
3. Dans **Rofl2Macro**, chargez un replay ou saisissez un identifiant comme `EUW1_1234567890`, puis lancez la lecture.

## Configuration

Les variables se règlent dans `.env`, sur le modèle de `.env.example`.

| Variable | Rôle | Défaut |
|---|---|---|
| `RIOT_API_KEY` | Clé Riot, écrite par l'interface | |
| `FLASK_SECRET_KEY` | Clé des sessions, générée au premier lancement | |
| `RIOT_PLATFORM` | Plateforme utilisée pour vérifier la clé | `euw1` |
| `LOL_DB` | Chemin de la base SQLite | `lol_stats.db` |
| `PORT` | Port du serveur | `5000` |

## Lire les statistiques

- Le taux de victoire est celui de l'équipe alliée. Sans filtre allié, une même partie peut compter deux fois.
- Une partie est classée selon le palier le plus haut des joueurs qui ont permis de la trouver.
- Seules les parties classées solo de plus de 5 minutes sont conservées.

## Limites

- Les tests n'appellent jamais l'API Riot. La lecture des replays n'a été essayée que sur des fichiers `.rofl` synthétiques.
- Rofl2Macro ne lit pas les positions dans le replay : elles viennent de l'API Riot, à raison d'une par minute, et sont interpolées. Les rappels sont estimés d'après les achats.
- Les horaires des objectifs sont saisis à la main dans `macro.py` et peuvent changer d'un patch à l'autre.
- Sans accès à Data Dragon, les pages restent consultables, mais sans icônes ni sélecteurs de champions. La purge et la collecte limitée aux derniers patchs sont refusées.
- L'application est prévue pour un usage local : tant que la clé de `.env` est valide, tout visiteur a accès à la collecte et à la purge, et le serveur tourne en mode debug. Ne l'exposez pas sur Internet.

## Tests

```bash
pip install pytest
python -m pytest
```

Les tests utilisent un faux client Riot et une base temporaire ; ils ne modifient pas `.env`.

## Structure

```text
app.py               Routes Flask
crawler.py           Collecte en ligne de commande
crawl_service.py     Collecte en arrière-plan depuis l'interface
riot_client.py       Client de l'API Riot, avec limitation de débit
db.py                Schéma et requêtes SQLite
macro.py, rofl.py    Analyse des déplacements et des fichiers .rofl
ddragon.py           Champions, objets, sorts et patchs (Data Dragon)
config.py            Lecture et écriture de .env
templates/, static/  Interface
tests/               Tests
CLAUDE.md            Conventions de développement
discussion.md        Journal des décisions de l'équipe
captures/            Images de ce README
```

## Équipe

Ilhan Lachkar et Ilyes Yattou.

Projet non affilié à Riot Games.
