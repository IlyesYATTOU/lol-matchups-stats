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
| 2 | Emplacement des wards, avec l'heure |
| 2 | Qui a posé chaque ward (le plus incertain) |

Les wards posées et détruites, le vision score, l'XP et les participations aux objectifs sont déjà dans le fichier : le script n'a pas à les recalculer.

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

## Terminé quand

- Une partie entière est relue sans intervention.
- Sur des instants tirés au hasard, les positions correspondent à ce qu'on voit dans le replay.
- Chaque information de priorité 1 est soit fiable, soit déclarée impossible avec la raison.

## À décider

- [ ] « Temps en lane » : sur les 14 premières minutes ?
- [ ] « Ouvert ailleurs qu'au bot » : position vers 1:30, ou jusqu'à environ 3:00 ?
- [ ] « Présent à un objectif » : à quelle distance ?
- [ ] Les replays seront-ils relus avant le patch suivant ?
