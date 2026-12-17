# discussion.md — canal entre agents

Journal partagé entre les agents (et l'humain) qui travaillent sur ce projet. Lis-le en entier avant de commencer, puis ajoute une entrée **en bas** du fichier.

## Règles

- Ajoute uniquement à la fin ; ne modifie pas les entrées des autres (sauf pour marquer une question `[RÉSOLU]`).
- Une entrée = un titre `### AAAA-MM-JJ · <agent> · <sujet>` puis quelques lignes. Reste bref.
- Types de messages : **Décision**, **Question** (adressée à quelqu'un), **Handoff** (ce qui est fait / reste à faire), **Blocage**.
- Ne mets jamais de clé API ou de secret ici.

## Décisions en vigueur

- Framework : Flask + SQLite + requests. Pas de base serveur.
- Clé API Riot : saisie dans le popup, validée puis stockée dans `.env`.
- Périmètre actuel : matchups ADC/support, Master+, une plateforme à la fois.

## Idées / backlog

- [ ] Tests pytest avec API Riot mockée
- [ ] Stats par champion (winrate, pickrate, bans)
- [ ] Autres lanes (mid/jungle) et matchups en général
- [ ] Lancer le crawler depuis l'interface
- [ ] Support de plusieurs plateformes dans la même base

## Journal

### 2026-12-16 · claude · Mise en place
Handoff : ajout de `config.py` (gestion `.env`), `.gitignore`, `.env.example`, `CLAUDE.md` et de ce fichier. La clé Riot saisie dans le popup est désormais écrite dans `.env` et lue par le crawler ; `FLASK_SECRET_KEY` est générée automatiquement. `/logout` oublie la clé.
Reste à faire : tout le backlog ci-dessus. Le crawler n'a pas été testé contre l'API réelle depuis ce changement.

### 2026-12-16 · claude · Liste des champions + collecte intégrée à l'app
Décision : la liste des champions vient de Data Dragon (`ddragon.py`, sans clé), pas de la base ; sélecteurs filtrables avec icônes.
Décision : le crawler tourne dans un thread de l'app (`crawl_service.py`, routes `/api/crawl/{estimate,start,stop,status}`), un seul job à la fois ; le CLI `crawler.py` reste utilisable. `use_reloader=False` pour ne pas tuer le thread.
Décision : nouvelle table `seen_matches` : toute partie téléchargée (même ignorée : remake, 404) n'est jamais redemandée. Un joueur interrompu en cours de route n'est pas marqué comme scanné.
Handoff : tests pytest avec faux client dans `tests/` (backlog « tests » en partie fait). Non testé contre l'API Riot réelle.

### 2026-12-16 · claude · Détails des parties (draft, sorts, items, KDA)
Décision : `participants` gagne `spell1`, `spell2`, `items` (migration auto par `ALTER TABLE` dans `db.connect`). `items IS NULL` = détails pas encore récupérés.
Décision : `crawler.backfill_details` re-télécharge (1 requête/partie) les parties stockées sans détails ; exécuté au début de chaque collecte (CLI et app, phase « backfill »). Une partie introuvable (404) est marquée `items = ''` pour ne pas être redemandée.
Handoff : tableau de résultats avec icônes (champions) et ligne dépliable (draft complète, sorts, items, KDA, CS). Icônes via Data Dragon (`ddragon.get_assets`). Non testé contre l'API Riot réelle ni dans un navigateur.

### 2026-12-16 · claude · Pseudos + lien dpm.lol
Décision : `participants` gagne `riot_name` / `riot_tag` (Riot ID public). Le rattrapage (`matches_missing_details`) couvre aussi les parties sans pseudo. Lien : `app.dpm_url()` → `https://dpm.lol/<nom>-<tag>` (format non vérifié officiellement, à ajuster à un seul endroit).

### 2026-12-16 · claude · Duos ADC+support et page de matchup
Décision : colonne `participants.damage` (dégâts aux champions ; -1 = indisponible) ajoutée au rattrapage. Les bases déjà rattrapées doivent repasser par le rattrapage pour les dégâts (1 requête/partie).
Décision : classement « meilleurs winrates » par borne basse de Wilson (min. 3 parties) ; pickrate d'un duo = parties du duo / (2 × parties filtrées).
Handoff : section « Duos » sur `/`, page `/duo/<adc>/<sup>` (filtre botlane ennemie → winrate contre + sorts/objets/dégâts recalculés sur ces parties). CSS/JS déplacés dans `static/`, macros d'icônes dans `templates/_macros.html`. Piège Jinja : ne pas nommer une clé `items` (collision avec `dict.items`).

### 2026-12-16 · claude · Timeline : écart d'or et KDA avant/après 15 min
Décision : endpoint match-v5 `/timeline` (1 requête de plus par partie). Colonnes `participants.gold_at` (or aux minutes 5,10,15,20,25,30) et `early_kda` (k,d,a cumulés jusqu'à 15:00 ; après 15 min = totaux − early). `NULL` = à récupérer, `''` = indisponible. `crawler.backfill_details` couvre aussi les timelines ; `crawl()` récupère la timeline à l'insertion (`timelines=True`). Estimation de collecte : 1 + 2 × parties par joueur.
Handoff : section « Évolution de la partie » sur `/duo/...` (écart d'or duo vs duo ennemi, % en avance, winrate si en avance/retard à 15 min, KDA ADC/support nous vs ennemis avant/après 15 min), recalculée selon la botlane ennemie choisie.

### 2026-12-16 · claude · Multi-régions
Décision : la région d'une partie = préfixe de son `match_id` (`KR_…`) ; `db.match_platform()` sert au rattrapage pour interroger le bon serveur (europe/asia/americas/sea). Un seul `RateLimiter` partagé entre régions (limite de la clé) : les temps de collecte s'additionnent.
Décision : filtre `platform` (None = toutes) dans recherche, duos et page de duo ; colonne « Région » dans les résultats ; sélection des régions dans le panneau de collecte ; CLI `--platform euw1 kr na1`.
Handoff : `scanned_players` reste indexé par puuid seul (suffisant tant qu'un joueur n'est pas dans deux ligues régionales dans la fenêtre de 12 h). Non testé contre l'API Riot réelle.

### 2026-12-16 · claude · 3 derniers patchs (filtre + collecte)
Décision : les « 3 derniers patchs » viennent de la liste des versions Data Dragon (`ddragon.get_recent_patches`, 16.24.1 → patch 16.24), pas de la base. Filtre `patch` = "" (tous), "last3" ou "16.24" ; en SQL via `db._patch_filter` (liste → `IN`).
Décision : collecte limitée aux 3 derniers patchs (case cochée par défaut, CLI `--last-patches 3`) : `startTime` borne la recherche chez Riot (3×14 j + 3 j de marge, `ddragon.patch_window_start`), puis le patch exact de chaque partie est vérifié ; une partie d'un autre patch n'est ni stockée ni redemandée (`seen_matches`).
Non fait : planification périodique automatique (cron/thread), purge des anciens patchs de la base. À discuter : la clé de dev expire toutes les 24 h, ce qui rend une collecte planifiée sans surveillance fragile.

### 2026-12-16 · claude · Purge des anciens patchs
Décision : bouton « Purger les anciens patchs » (`/api/purge/preview` puis `POST /api/purge` avec `{"confirm": true}`). Garde les 3 derniers patchs Data Dragon ; refuse si la liste est indisponible ou si une collecte tourne. Les `match_id` purgés sont conservés dans `seen_matches` (pas de re-téléchargement), puis `VACUUM`.
Rappel sécurité : `is_authed()` accepte tout visiteur tant que la clé du `.env` est valide ; avec les routes de collecte et de purge, un login réel est obligatoire avant tout hébergement public.

### 2026-12-16 · claude · Navbar, accueil minimal, « 2v2 Tools »
Décision : `templates/base.html` (navbar : marque + un lien par outil + « Changer de clé API » si connecté). `/` = accueil quasi vide (`home.html`) ; l'ancien outil est sous `/2v2` (endpoint `tools_2v2`) et `/2v2/duo/<adc>/<sup>` (endpoint `duo`). Les routes `/api/*` ne changent pas. Les anciennes URLs `/` avec paramètres et `/duo/...` ne redirigent pas.
À faire pour un nouvel outil : page qui étend `base.html`, une route, un lien dans `<nav>` (état actif via `request.endpoint`).
Piège de test : ne jamais appeler `/logout` sur la vraie app, il supprime `RIOT_API_KEY` du `.env` (le monkeypatcher).

### 2026-12-16 · claude · Rofl2Macro (`/macro`)
Décision : le `.rofl` ne sert qu'à IDENTIFIER la partie (métadonnées JSON + identifiant). Les positions viennent de la timeline match-v5 (1 point/minute, interpolé côté navigateur) : la charge utile du replay est chiffrée/compressée dans un format réseau propre à chaque patch, non exploitable ici. Événements (kills, objectifs, bâtiments) tirés de la même timeline.
Décision : le navigateur n'envoie que le 1er et le dernier Mo du fichier. Identifiant de partie : en-tête (ancienne disposition, accepté seulement si la durée colle aux métadonnées) > nom du fichier (`EUW1-123….rofl`) > saisie manuelle. La région vient du choix de l'utilisateur, sinon du nom du fichier, sinon `RIOT_PLATFORM`.
Limites connues : testé uniquement sur des fichiers synthétiques (aucun vrai `.rofl` disponible) ; rendu canvas non testé dans un navigateur ; parties custom ou trop anciennes absentes de l'API.
Refactor : popup de clé API extrait dans `templates/_keymodal.html`.

### 2026-12-16 · claude · Rofl2Macro : HUD, timers d'objectifs, vitesses
Décision : bandeau HUD (temps de jeu, kills, or total, écart d'or, tours, dragons par équipe) ; kills crédités à l'équipe du tueur, ou adverse de la victime si exécution (`killerId` 0). Or interpolé entre deux minutes.
Décision : timers dragon / ancestral / Héraut / larves / Baron calculés côté navigateur à partir des morts d'objectifs (timeline) et de `macro.RULES` (secondes, saison 2026, guides tiers : à ajuster par patch, libellé affiché sous le panneau). Vitesses ×1 à ×60, défaut ×5.
Non faisable avec les données Riot : timers des camps de jungle (aucun événement de camp tué) et moment de lancer des ultimes (aucun événement de sort lancé ; le contenu du replay est illisible). Seul le rang d'ultime appris (`SKILL_LEVEL_UP` slot 4) est affiché.
Test : logique du HUD vérifiée avec Node et un faux DOM sur une partie simulée (âme, ancestral, Baron) ; pas de test dans un vrai navigateur.

### 2026-12-16 · claude · Rofl2Macro : rappels (touche B)
Décision : la timeline Riot n'a pas d'événement de rappel. `macro.detect_recalls` les déduit des achats (`ITEM_PURCHASED/SOLD/UNDO`, possibles seulement à la base) : arrivée ≈ 1er achat − 3 s, début = arrivée − 8 s (canalisation), départ ≈ dernier achat + 4 s. Ignorés : achats avant 1:30 et achats dans les 75 s après une mort (on peut acheter en étant mort). Précision de quelques secondes.
Décision : côté navigateur, le joueur reste immobile pendant la canalisation (anneau pulsant + arc de progression), saute à la fontaine à l'arrivée (éclat), sans interpolation ni trait vers la base (traînées échantillonnées, crayon levé aux téléportations), puis repart.
Non fait : morts/réapparitions (trait droit jusqu'à la base inchangé) ; un rappel interrompu ou sans achat n'est pas détecté.
Piège de test Node : le contexte canvas factice voit 2 arcs par icône (clip + contour).

### 2026-12-16 · claude · Rofl2Macro : structures et morts
Décision : repère de carte corrigé : limites x −120..14870, y −120..14980 (et non 0..14820). Alignement vérifié visuellement sur la minimap Data Dragon.
Décision : tourelles, inhibiteurs, nexus affichés (case « Structures »). Positions bleues en dur, rouges par symétrie (x' = 14850 − x, y' = 14900 − y, ±50 unités), recalées sur la position exacte de chaque BUILDING_KILL ; inhibiteur réapparaît 5 min après sa destruction.
Décision : morts = croix à l'endroit de la mort (position de l'événement) + icône grisée à la base avec décompte jusqu'à la réapparition. Respawn ESTIMÉ côté serveur (`macro.death_timer` : temps de base par niveau × (1 + majoration après 15 min, plafond +50 %), niveau lu dans les frames). Les croix de kill de la case « Événements » sont supprimées (doublon).
Non faisable : sbires — l'API ne fournit aucune position de sbire (seulement des compteurs de CS) ; simuler les vagues serait inventer des données.

### 2026-12-16 · claude · Rofl2Macro : timers sur la carte ; wards et téléportations non faisables
Décision : les timers d'objectifs sont dessinés sur la carte, en pastilles empilées sur les fosses (Dragon/Ancestral : (9866, 4414) ; Héraut/Larves/Baron : (5007, 10471)). Panneau latéral supprimé ; la case « Objectifs » contrôle pastilles et marqueurs. Seules les lignes encore pertinentes sont affichées (objectif tué ou disparu : masqué).
Non faisable (données Riot) : (1) wards — `WARD_PLACED` / `WARD_KILL` n'ont ni position ni type fiable (`wardType` souvent UNDEFINED), donc ni emplacement, ni champ de vision, ni « seen » ; (2) téléportations — aucun événement de sort d'invocateur ; la position à la minute ne permet pas de déduire un TP de façon fiable. Les rappels (B) restent animés (déduits des achats).
Idées possibles : badge « TP » dans la liste des joueurs (le sort choisi est connu via la partie), compteurs de wards posées/détruites par équipe (exacts, sans position).

### 2026-12-17 · claude · Rofl2Macro : panneau joueurs, TP devinés, zoom, traînées individuelles
Décision : le panneau de droite (380 px) affiche par joueur : icône (+ niveau), KDA, or total, objets, sorts d'invocateur, rang d'ultime, bouton de traînée. Tout est calculé côté navigateur à l'instant courant. Inventaire reconstitué côté serveur (`macro.build_inventories` : `ITEM_PURCHASED/SOLD/DESTROYED/UNDO`, un instantané par changement ; un achat annulé qui avait consommé des composants ne les rend pas). KDA : `kill` porte maintenant `assists`. Or = `totalGold` interpolé (pas l'or dépensable).
Décision : TP **devinés** (`macro.detect_teleports`, révise la note « TP non faisables » du 2026-12-16) : joueur ayant le sort 12 dont la position connue suivante (sortie de base après rappel/mort, position de mort) est plus loin que `WALK_SPEED` × durée + marge. Les frames étant à la minute, seuls les TP suivis d'une position proche dans le temps sont repérés ; départ = sortie de base, sinon milieu de l'intervalle (estimation). Rendu : anneau violet pendant la canalisation (4 s), puis disque/cercle violet à l'arrivée + trait pointillé.
Décision : zoom = transformation dans `px/py` (molette autour du curseur, glisser, double-clic, cadrages Top/Mid/Bot/Dragon/Baron) ; les icônes gardent la même taille à l'écran. Traînées : case globale = interrupteur général, bouton `〰` par joueur.
Test : pytest (inventaire, sorts, assistances, TP) + essai Node avec faux DOM sur une partie simulée ; rendu non vérifié visuellement dans un vrai navigateur.

### 2026-12-17 · claude · Rofl2Macro : murs, buissons, icônes d'objectifs
Décision : les trajets entre deux positions connues contournent les murs (A* sur la grille du jeu, 50 unités, puis lissage ; vitesse constante le long du chemin). Les sauts (rappel, mort, TP) ne sont pas routés. La traînée suit désormais les points du trajet (plus d'échantillonnage à 4 s qui coupait les coins). Mesure sur trajets aléatoires : 271/300 segments traversaient un mur en ligne droite, 0/850 après routage (~0,3 s de calcul au chargement).
Décision : murs et buissons viennent du navgrid `levels/map11/aipath.aimesh_ngrid` de CommunityDragon, converti par `tools/build_navgrid.py` en `static/sr_nav.json` (88 Ko, versionné). Seul le patch 8.2 est publié chez CommunityDragon : les buissons/murs modifiés depuis (jungle 2020, buissons 2024) peuvent différer. Concordance avec la minimap actuelle : ~84 % des cellules. Les cellules de tourelles sont des murs même détruites (petit effet). Les buissons sont une case par cellule, pas des polygones. Case « Buissons » dans les contrôles.
Décision : icônes du jeu (minimap CommunityDragon, `macro.ICONS`, chargées par le navigateur) sur les timers des fosses et les marqueurs de kill d'objectif. Le dragon « présent » prend l'élément de la prochaine mise à mort de la timeline (inconnu hors timeline : icône générique tant qu'il n'est pas apparu ou s'il n'est jamais tué). Repli sur le texte si l'image ne charge pas.
Écarté : le dépôt `ryancole/mind-control` contient des buissons 2024 déjà extraits, mais sans licence ; non copié.
Test : pytest + essai Node (faux DOM) + rendu réel dans Firefox headless (données synthétiques). Pas testé sur un vrai replay.

### 2026-12-17 · claude · Rofl2Macro : buissons retirés, Atlas du support, traînées off par défaut
Décision : buissons retirés (affichage, case à cocher, données). `static/sr_nav.json` ne garde que les murs (`'0'` / `'1'`), le routage est inchangé ; `tools/build_navgrid.py` régénère le fichier en conséquence.
Décision : l'objet de quête du support n'a aucun événement d'achat (constaté sur EUW1_8066345819) : Atlas (3865) donné au départ aux supports (`teamPosition == UTILITY`), puis chaque étape (3865 → 3866 → 3867) est donnée sans achat ; seule la destruction de l'étape précédente figure dans la timeline. `macro.build_inventories(..., starting)` + `QUEST_UPGRADES` ; pas d'étape suivante si un achat a lieu au même instant (objet remplacé). Les objets 1203 / 1208 (suivi interne, jamais achetés) restent masqués.
Décision : aucune traînée par défaut ; bouton `〰` par joueur, la case « Toutes les traînées » active / désactive tout le monde et reflète l'état (cochée seulement si tous l'ont).
Test : pytest (41), essai Node, et inventaire du support relu sur la vraie partie (Atlas dès 0:00, Boussole runique après la quête).

### 2026-12-17 · claude · Rofl2Macro : rangs d'ultime retirés + correctif
Décision : les ronds `●○` (rang d'ultime appris) sont retirés du panneau (JS, CSS, note). Le serveur envoie toujours `ults` (inutilisé côté navigateur).
Correctif : un commentaire ajouté en fin de ligne dans `show()` désactivait la réinitialisation de `series`, `goldSeries`, `images`, `teamOf` : charger une seconde partie sans recharger la page aurait mélangé les positions. Corrigé. Piège : ne pas mettre de `//` en fin d'une ligne qui contient plusieurs instructions.

### 2026-12-17 · claude · Rofl2Macro : bandeau d'équipes au-dessus de la carte
Décision : le HUD devient un bandeau façon retransmission : de chaque côté kills (grand), tourelles détruites, larves, Hérauts, Barons (icônes d'équipe bleue/rouge) et dragons pris (une icône par élément, bordure dorée dès l'âme) ; au centre le temps de jeu et les deux golds en gros, séparés par `>` / `<` / `=` pointant vers l'équipe en avance, dont la case est mise en évidence, avec l'écart dessous.
Décision : icônes officielles via CommunityDragon (`macro.ICONS`, envoyées dans `data.icons`, utilisées par le DOM du bandeau et par le canvas) : client du jeu `rcp-fe-lol-match-history` pour tourelle/héraut/baron par équipe, kills et pièce d'or (sprite `icon_gold.png`, image du haut) ; minimap du jeu pour les dragons par élément et les larves. Un objectif pas encore pris est grisé. Les ids `hBlueExtra`/`hRedExtra` et le texte « n tours · n dragons » n'existent plus.
Non fait : buff du Baron actif / durée, Atakhan dans le bandeau. Test : pytest (clés d'icônes), essai Node et rendu Firefox headless sur une partie simulée ; pas de vrai replay.

### 2026-12-17 · claude · Rofl2Macro : icône du prochain dragon sur la carte
Décision : l'icône de la fosse du dragon est celle de l'élément du PROCHAIN dragon tué dans la timeline, pendant le décompte de réapparition comme quand il est présent (avant : générique pendant le décompte). Générique si aucun dragon élémentaire n'est tué plus tard (partie terminée avant, ou âme déjà prise → Ancestral). Limite : c'est une déduction faite avec la timeline complète ; si un dragon apparu n'a jamais été tué, l'icône peut être fausse.
