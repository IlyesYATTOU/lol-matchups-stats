# Import des replays `.rofl` de parties personnalisées : faisabilité et plan

Rédigé le 2026-12-16. Aucun code de l'application n'a été modifié.

> **Mise à jour (même jour)** : les blocs du fichier se décompressent (zstd) et se découpent en paquets. Les heures des morts (65 replays sur 66) et les montées de niveau (33 sur 66) se retrouvent par recoupement avec le score final. La mention « pas de chronologie » ci-dessous n'est donc plus exacte pour ces deux données. Étapes 1 et 2 faites (`rofl_payload.py`, `replay_db.py`).

## 1. Ce qui a été vérifié sur de vrais fichiers

66 replays EUW de `Documents/League of Legends/Replays`. La file (classée, normale, personnalisée) n'apparaît pas dans les métadonnées : **aucun n'est identifié comme une partie personnalisée**.

- Format `ROFL2` sur les 66. Le JSON de métadonnées est en fin de fichier, et les 4 derniers octets donnent sa longueur.
- Version du jeu lisible en clair au début du fichier (ex. `16.24.846.9498`).
- Métadonnées : `gameLength`, `lastGameChunkId`, `lastKeyFrameId`, `statsJson` (10 joueurs).
- 257 champs communs à tous les joueurs de tous les fichiers (313 par joueur sur le dernier). La liste varie selon le patch.
- PUUID et tag Riot présents sur 65 fichiers sur 66 (tous les joueurs).
- L'identifiant de partie n'est plus lisible dans l'en-tête (0 / 66) : il vient du nom du fichier.

**Défaut dans le code actuel** : `rofl.py` lit `RIOT_ID_TAGLINE`, le vrai champ est `RIOT_ID_TAG_LINE`. Aucun tag n'est donc lu.

## 2. Stats extractibles directement (fin de partie uniquement)

| Famille | Champs principaux | Usage possible |
|---|---|---|
| Identité | `PUUID`, `RIOT_ID_GAME_NAME`, `RIOT_ID_TAG_LINE`, `SKIN`, `TEAM`, `TEAM_POSITION`, `WIN` | suivi par joueur, winrate par champion et rôle |
| Combat | kills, morts, assists, multikills, séries, temps mort, `LAST_TAKEDOWN_TIME` | KDA, participation aux kills |
| Dégâts | infligés/subis par type, aux champions, aux bâtiments, aux objectifs, atténués, soins, boucliers, contrôles | DPM, part des dégâts, profil tank/dps |
| Économie | or gagné/dépensé, sbires, monstres (dont jungle adverse), XP, niveau | GPM, CS/min, rendement de l'or |
| Vision | score, wards posées/détruites, pinks | score de vision par minute |
| Objectifs | tours, inhibiteurs, dragons, Héraut, larves, Baron, vols | contrôle d'objectifs par équipe |
| Build | 7 objets (état final), runes et leurs valeurs, sorts d'invocateur | builds les plus joués |
| Usage | nombre de lancers Q/W/E/R et sorts d'invocateur, pings détaillés | fréquence des ultimes, communication |
| Comportement | AFK, redditions, déconnexions | exclure les parties non représentatives |

À ignorer : les champs `Missions_*`, `Event_*` et `2026_*` (suivi des quêtes).

**Absent du `.rofl` lisible** : positions, chronologie (quand un kill ou un achat a eu lieu), écart d'or par minute, ordre de compétences, ordre de draft et bans, date de la partie.

## 3. Autres sources pour aller plus loin

| Voie | Apporte | Conditions et limites |
|---|---|---|
| A. Métadonnées du `.rofl` | tout le tableau ci-dessus | local, sans clé. Recommandée |
| B. API locale du client (LCU) `/lol-match-history/v1/games/{id}` | détail d'une partie personnalisée (probablement bans) | client lancé, non officiel. La timeline serait vide en custom (témoignage d'un projet tiers, non vérifié) |
| C. RSO match-v1 | parties personnalisées avec consentement du joueur | clé de production obligatoire |
| D. Code tournoi | partie et timeline via match-v5 | la partie doit être créée avec le code ; accès Tournament API à demander |
| E. Replay API locale (`EnableReplayApi=1`) | piloter la lecture du replay, caméra, données d'interface | client ouvert, replay du patch courant ; aucune source ne montre un export des positions |
| F. Vision par ordinateur sur la minimap pendant la lecture | positions approximatives | gros chantier, replay du patch courant (cf. projet pyLoL) |
| G. Décodage des paquets du replay | positions, wards | obfuscation changée à chaque patch, fragile ; conformité aux règles Riot non vérifiée |

Match-v5 avec une simple clé API ne renvoie pas les parties personnalisées (issue developer-relations n° 472). Rofl2Macro ne peut donc pas les animer aujourd'hui.

## 4. Plan proposé

**Étape 0 : un échantillon.** Fournir au moins un `.rofl` d'une partie personnalisée. Vérifier qu'on peut bien le télécharger, puis comparer ses champs (rôles `TEAM_POSITION` vides ? bots ? moins de 10 joueurs ?).

**Étape 1 : lecteur.** Étendre `rofl.py` : corriger le tag, lire le pied de fichier par sa longueur, lire la version, renvoyer les stats utiles. Tests pytest sur fichiers synthétiques.

**Étape 2 : stockage.** Tables séparées `custom_games` et `custom_players`, pour ne pas mélanger avec les stats Master+. Clé unique : identifiant de partie (nom du fichier), sinon empreinte du contenu. Saisie manuelle de la date, des équipes et des rôles manquants.

**Étape 3 : page « Parties perso »** (`/custom`, avec lien dans la navbar) : import de plusieurs fichiers, scoreboard d'une partie.

**Étape 4 : analyses** : fiche joueur (par PUUID), winrate par champion et rôle, duos, comparaison d'équipes.

**Plus tard, selon les besoins** : voie B pour les bans, voie D si vous organisez les parties vous-mêmes et voulez la timeline.

## 5. À savoir

- D'après la documentation Riot, les données de parties personnalisées obtenues via leur API ne peuvent être affichées qu'avec RSO, sauf accord du joueur pour un affichage public. Garder l'outil local ou privé, et demander l'accord des joueurs avant de publier leurs stats.
- Des articles de presse annoncent des restrictions sur le téléchargement des replays et l'accès au jeu par des outils tiers (patch 26.20 ou 26.21 selon la source). Non vérifié : les pages étaient inaccessibles. Importer un fichier déjà présent sur le disque ne télécharge rien.
- L'envoi actuel du navigateur (premier et dernier Mo) suffit pour l'import.

## 6. Sources

- [ROFL-X, format et décodage](https://github.com/Toastaspiring/ROFL-X)
- [Mowokuma/ROFL, positions et wards (archivé)](https://github.com/Mowokuma/ROFL)
- [lol-replay-stats](https://github.com/amirormir/lol-replay-stats)
- [Parties personnalisées absentes de match-v5, issue 472](https://github.com/RiotGames/developer-relations/issues/472)
- [Documentation développeur LoL](https://developer.riotgames.com/docs/lol)
- [Projet relevant l'absence de timeline LCU en custom](https://github.com/NinjaGoldfinch/ninja-recorder/issues/64)
- [Tutoriel Replay API](https://infinitecreation.io/tutorial-observe-league-of-legends-replay-api)
- [pyLoL, analyse par vision](https://github.com/league-of-legends-replay-extractor/pyLoL)
- [Restrictions des replays (presse)](https://dotesports.com/league-of-legends/news/riot-delays-league-replay-changes-patch-26-21)
