# Cahier des charges : script de relecture de replay

## Le script en bref

Un script en ligne de commande qui **relit un replay dans le client LoL**, observe la **minimap**, et en tire les informations de position que le fichier `.rofl` ne donne pas. Objectif : comparer **notre support** au **support adverse**. Pas d'interface pour l'instant.

## Ce qu'il doit fournir (moi et mon opposant)

| Priorité | Information |
|---|---|
| 1 | Positions des deux supports au fil de la partie, avec l'heure de jeu |
| 1 | Temps passé en lane |
| 1 | Si la partie a été ouverte ailleurs qu'au bot |
| 1 | Présence aux objectifs neutres, même sans participer |
| 2 | Emplacement des wards (jaunes, balises de contrôle, balises bleues), avec l'heure et l'équipe |
| 2 | Qui a posé chaque ward (le plus incertain) |
| 2 | État des camps de jungle : **fait / pas fait** (et depuis quand), pour les deux côtés de la jungle |

Les wards posées et détruites (nombre, heure, joueur), le vision score, l'XP et les participations aux objectifs sont déjà dans le fichier : le script n'a pas à les recalculer. Ce qu'il apporte en plus, et que ni le fichier ni la timeline Riot ne donnent : **où** les wards sont posées (la timeline n'a que l'heure et le joueur, pas la position) et **si les camps sont faits** (la timeline ne contient aucun événement de camp, seulement les monstres épiques).

## Ce que chaque rôle aimerait savoir

Une catégorie par rôle. « Fichier / API » = déjà disponible sans le script ; « Script » = à tirer de la minimap ; « Estimé » = déduit, donc à présenter comme approximatif.

### Top

| Information | Source | Pourquoi |
|---|---|---|
| Où est le jungler adverse (côté top, bot ou en jungle) au fil du temps | Script | Savoir si le top était gank-able et s'il a été surveillé |
| Wards posées dans la rivière et la jungle haute (emplacement, heure) | Script | Voir si la vision a protégé la lane, et celle de l'adversaire |
| Téléportations (qui, quand, où) | Estimé | Comprendre les échanges de TP, présence aux combats d'objectifs |
| Camps du côté top (fait / pas fait) | Script | Savoir si le jungler adverse est passé farmer de son côté |
| Position au moment des objectifs (Héraut, dragon) | Script | Rejoint-il le combat ou pousse-t-il seul |

### Jungle

| Information | Source | Pourquoi |
|---|---|---|
| **État de chaque camp (fait / pas fait)**, des deux côtés de la jungle | Script | Reconstituer le parcours de farm, le tempo, les invades et le vol de camps |
| Heure et emplacement de chaque passage dans la jungle adverse | Script | Détecter invades, contre-jungle, vol de buffs |
| Gank : lane visée, heure, résultat | Script + Fichier (kills) | Équilibre des ganks entre les lanes |
| Wards posées et détruites dans la jungle (emplacement) | Script | Contrôle de vision autour des objectifs, ou jungler adverse repéré |
| Temps d'arrivée à Dragon / Héraut / Baron | Script | Qui est là le premier, qui prend l'objectif |
| Larves, Héraut, Dragon : pris ou non, par qui | Fichier / API | Déjà dans les données, à croiser avec les camps |

### Mid

| Information | Source | Pourquoi |
|---|---|---|
| Roams : départs de la lane, heure, destination | Script | Le mid quitte-t-il la lane pour aider, et à quel prix en farm |
| Position du jungler adverse quand le mid est parti | Script | Mesurer le risque pris |
| Wards posées dans les entrées de jungle et la rivière (emplacement) | Script | Vision autour de la lane, rotations adverses vues ou non |
| Camps de jungle voisins (fait / pas fait) | Script | Le mid a-t-il aidé son jungler, ou le camp adverse est-il à prendre |
| Participation aux combats d'objectifs | Script | Présence sans nécessairement participer |

### ADC

| Information | Source | Pourquoi |
|---|---|---|
| Position du support adverse et de l'ADC adverse au fil de la partie | Script | Comparaison directe avec notre bot |
| Temps passé en lane, premières minutes | Script | Savoir si l'ADC a farmé ou a été renvoyé à la base |
| Wards posées côté bot (emplacement, par qui) | Script | Vision autour des buissons, de la rivière et du dragon |
| Camps côté bot (fait / pas fait) | Script | Savoir si le jungler est venu aider le bot |
| Présence à Dragon | Script | Rejoint-il les objectifs, ou farme-t-il seul |

### Support

Rôle pour lequel le script est d'abord conçu (voir « Le script en bref »). Les informations de priorité 1 sont les siennes.

| Information | Source | Pourquoi |
|---|---|---|
| Positions des deux supports, avec l'heure de jeu | Script | Comparer les deux, base du script |
| Temps passé en lane | Script | Roam précoce ou lane tenue |
| Partie ouverte ailleurs qu'au bot | Script | Invade, rotation d'ouverture |
| Présence aux objectifs neutres, même sans participer | Script | Support présent ou absent |
| **Emplacement des wards (jaune, balise de contrôle, balise bleue), avec l'heure** | Script | Cœur du rôle : où la vision est posée, et où elle manque |
| Qui a posé chaque ward | Script (incertain) | Attribution à notre support |
| Camps du côté bot et du dragon (fait / pas fait) | Script | Support présent quand le jungler farme, ou support qui vole des camps |
| Nombre de wards posées / détruites, vision score | Fichier / API | Déjà disponible |
TEMPS PASSÉ A COTE DE L'ADC

## Fonctionnement attendu

1. L'utilisateur ouvre un replay dans le client, puis lance le script.
2. L'utilisateur désigne son support. Le script ne suppose rien.
3. Le script relit la partie depuis le début, en accéléré, sans souris ni clavier (API locale de replay du jeu, `https://127.0.0.1:2999`).
4. Il capture la minimap, associée à l'heure de jeu.
5. Il analyse les images et écrit le résultat.

## Entrées et sorties

- **Entrées** : le replay ouvert, le support désigné, la vitesse de relecture.
- **Sorties**, dans un dossier par partie : positions horodatées, wards repérées, résumé des stats, et les images capturées pour pouvoir vérifier.
- Le dossier de sortie n'est pas versionné (il contient des pseudos).

## Contraintes

- `EnableReplayApi=1` dans `Config/game.cfg` du jeu (actuellement à `0` sur la machine).
- Un replay ne se rejoue que sur le **patch où il a été joué**.
- Le PC reste allumé et le jeu ouvert ; on ne joue pas à LoL en même temps.
- Le script ne parle qu'au jeu local : aucune clé API, aucun envoi à l'extérieur.
- Une donnée que le script n'arrive pas à lire est marquée inconnue, jamais mise à 0.

## À vérifier sur une vraie partie

- La capture fonctionne quand la fenêtre du jeu est cachée derrière d'autres.
- La vitesse utilisable : comparer 1×, 4× et 8× sur la même partie.
- La précision des positions et des wards sur la minimap.
- La possibilité d'attribuer chaque ward à un joueur.
- Si l'état des camps (fait / pas fait) se lit sur la minimap (timers visibles, icônes qui disparaissent), et avec quelle fiabilité selon la vision de l'équipe.
- Si l'emplacement des wards se lit même quand elles sont camouflées pour notre équipe (une ward ennemie invisible ne s'affichera pas).

## Terminé quand

- Une partie entière est relue sans intervention.
- Sur des instants tirés au hasard, les positions correspondent à ce qu'on voit dans le replay.
- Chaque information de priorité 1 est soit fiable, soit déclarée impossible avec la raison.

## À décider

- [ ] « Temps en lane » : sur les 14 premières minutes ?
- [ ] « Ouvert ailleurs qu'au bot » : position vers 1:30, ou jusqu'à environ 3:00 ?
- [ ] « Présent à un objectif » : à quelle distance ?
- [ ] Les replays seront-ils relus avant le patch suivant ?
- [ ] « Camp fait » : à partir de quel signe sur la minimap, et faut-il aussi savoir qui l'a pris ?
- [ ] Quelles informations par rôle entrent dans la première version (le support seul, ou aussi la jungle) ?
