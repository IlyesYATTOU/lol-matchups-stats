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

### 2026-12-17 · claude · Rofl2Macro : duels par rôle, balise + score de vision
Décision : le panneau de droite (640 px) est organisé en duels de rôle : joueur bleu | rôle, golds et `>` `<` `=` | joueur rouge (tri par rôle des deux équipes puis appariement par rang ; une équipe sans rôles renseignés est appariée dans l'ordre). L'or n'est plus dans les cartes joueur (il est au milieu, en k avec le détail exact au survol).
Décision : chaque joueur a un emplacement de balise (ward 3340, balise bleue 3363, deward 3364 ; la dernière présente dans l'inventaire) séparé des autres objets, avec le score de vision posé dessus.
Décision : le score de vision en cours de partie est une ESTIMATION (`macro.build_vision`) : la timeline n'a que les événements `WARD_PLACED` / `WARD_KILL` (poids : 1 ward, 2 balise de contrôle, 1 ward détruite, choisis à la main) ; la courbe cumulée est mise à l'échelle pour finir sur `visionScore` du résumé de partie. Exact seulement en fin de partie ; indiqué sous la carte et au survol.
Test : pytest (43), essai Node, rendu Firefox headless sur une partie simulée (objets et icônes réels via Data Dragon). La clé Riot de développement a expiré pendant le test (401) : pas de vérification sur la partie réelle cette fois.

### 2026-12-17 · claude · Clé expirée : message clair + lien
Décision : un refus de Riot (401) affiche « Clé API expirée. Régénère-la sur https://developer.riotgames.com/ puis colle-la dans l'interface (ou dans .env). » (403 : « refusée, probablement expirée »). Texte unique dans `riot_client.expired_key_message`, repris par `app.validate_key`, `/api/macro`, la collecte (message d'arrêt) et le CLI.
Décision : `static/linkify.js` (`setMessage(el, texte)`) rend les URL https cliquables sans `innerHTML`, utilisé par le popup de clé, Rofl2Macro et le panneau de collecte. Au chargement d'une page, si la clé du `.env` est refusée, le popup s'ouvre déjà avec ce message (`is_authed` → `g.key_error` → `data-initial`) ; le texte d'aide du popup renvoie aussi vers developer.riotgames.com.
Constat : pendant les tests, `RIOT_API_KEY` a disparu du `.env` (modifié à 09:01:53). Les tests ne touchent pas au `.env` (vérifié par mtime avant/après) ; probablement « Changer de clé API » (`/logout`) dans l'app lancée à côté. À ressaisir via le popup.
Test : pytest (45), vrai refus de Riot avec une clé bidon, rendu Firefox du popup.

### 2026-12-17 · claude · Bouton de clé API toujours visible, popup graphique
Cause du « bouton qui disparaît » : le lien « Changer de clé API » n'était affiché que si la session était déjà authentifiée (absent sur l'accueil, et quand la clé est expirée), et `GET /logout` SUPPRIMAIT la clé du `.env` au simple clic (ou préchargement).
Décision : bouton rond « ● Clé valide / expirée / Aucune clé » dans la navbar de toutes les pages (`base.html`), état lu en asynchrone via `GET /api/key/status` (session déjà validée : aucun appel à Riot). Il ouvre le popup (`_keymodal.html`, inclus par `base.html`, logique dans `static/keymodal.js`) : état, lien « Générer une clé », champ avec Voir/Cacher, « Vérifier et enregistrer » (remplace la clé sans rien effacer), « Oublier la clé enregistrée » (confirmation + `POST /logout`). Fermeture par ✕, Échap ou clic à côté, sauf quand la page exige une clé valide (`locked`).
Décision : `/logout` est désormais POST seulement (GET → 405). Les ids : bouton navbar `navKeyBtn`, bouton de validation `keyBtn`.
Test : pytest (48, sans toucher au `.env`), rendu Firefox (états expirée / valide, popup).

### 2026-12-17 · claude · Rofl2Macro : score de vision retiré, type de balise, Smite primordial
Décision : le score de vision estimé est supprimé (`build_vision`, `WARD_WEIGHTS`, courbe, pastille, note) : remplace la décision « score de vision estimé » du même jour.
Décision : l'emplacement de balise indique seulement le type : ward 3340 (bordure jaune), deward 3364 (violette), balise bleue 3363 (bleue). Les balises de contrôle (2055) sortent de la ligne d'objets et sont comptées dans une pastille rose sur l'emplacement.
Décision : Smite primordial détecté par `macro.detect_primal_smites` : à l'évolution finale du familier de jungle l'objet est CONSOMMÉ (wiki ; confirmé par la base : le familier est absent de l'inventaire final de 933 junglers sur 940), soit un `ITEM_DESTROYED` d'un des ids 1101-1103 / 1105-1107 (un `ITEM_SOLD` ne compte pas). L'icône du sort Châtiment (id 11) devient celle du Smite primordial du familier (feu 1101, vent 1102, mousse 1103, icônes CommunityDragon `icons2d/110x_smite.png`) à partir de cet instant.
Limite : le Smite « déchaîné » (1re amélioration, ~15 friandises) ne produit aucun événement (l'objet ne change pas) : non détectable. Riot garde l'id 11 du sort pendant toute la partie, il n'y a donc rien à lire côté sort. Seuils de friandises variables selon les patchs, non utilisés.
Test : pytest (48), rendu Firefox sur une partie simulée. Non vérifié sur une vraie timeline de jungler (clé Riot expirée) : à confirmer que l'`ITEM_DESTROYED` du familier apparaît bien.

### 2026-12-17 · claude · Rofl2Macro : joueur mort grisé, farm
Décision : farm = `minionsKilled + jungleMinionsKilled` de chaque frame de la timeline (`frames[].cs`, une valeur par minute, interpolée côté client) ; affiché « N cs » sous le KDA du panneau. Ce n'est pas le CS exact à la seconde.
Décision : joueur mort (`deaths`, avec `respawn` estimé) → carte du panneau en `.dead` : icône du champion en gris, nom assombri, décompte de réapparition (secondes) par-dessus l'icône. Même source que l'affichage sur la carte.
Test : pytest (49), rendu Firefox sur une partie simulée (morts et farm injectés).

### 2026-12-17 · claude · Rofl2Macro : objectif présent sans texte, logos de rôle
Décision : un objectif présent (dragon, baron) n'affiche plus que son icône sur la carte, sans « présent ». Le Héraut garde seulement le compte à rebours avant sa disparition.
Décision : au centre de chaque duel, le nom du rôle (TOP, ADC…) est remplacé par le logo officiel du rôle du client (`icons.role_<POSITION>`, SVG CommunityDragon `position-*-light.svg`, ajoutés à `macro.ICONS`) ; le nom reste en infobulle et sert de repli si l'icône manque.
Test : pytest (49), rendu Firefox. L'affichage « icône seule » d'un objectif présent n'a pas été capturé à l'écran, seulement lu dans le code.

### 2026-12-17 · claude · Rofl2Macro : balise de départ
Problème : avant l'achat de la balise (pas à 0:00), l'emplacement restait vide (rond pointillé).
Décision : chaque joueur commence avec la ward (3340) dans `build_inventories` ; acheter une autre balise (3364, 3363) REMPLACE l'ancienne (un seul emplacement), même si Riot n'émet pas de vente. Hypothèse : tout le monde démarre avec la ward, non vérifiée sur une vraie timeline (clé expirée). Tests mis à jour (inventaires de départ) + `test_balise_de_depart_et_remplacement`.

### 2026-12-17 · claude · Rofl2Macro : recharge estimée de la balise (ward / deward)
Constat : les événements `WARD_PLACED` / `WARD_KILL` de la timeline n'ont AUCUNE position (vérifié sur EUW1_8075681016) : pas de wards sur la carte. Ils donnent seulement l'heure, le joueur et `wardType` (YELLOW_TRINKET = ward de balise, BLUE_TRINKET = balise bleue, CONTROL_WARD, SIGHT_WARD = objet de quête du support, UNDEFINED = ignoré). Mon message précédent le disait à tort ; corrigé auprès de l'utilisateur.
Décision : `macro.build_trinket_states` (envoyé dans `trinkets`) simule par joueur les charges de la balise : ward 3340 (2 charges, recharge 210 s → 90 s), deward 3364 (2 charges, 160 → 100 s), balise bleue 3363 (1 charge, 198 → 99 s), valeurs Data Dragon 16.24, interpolées linéairement sur le niveau MOYEN des 10 champions. Usage : `WARD_PLACED` YELLOW/BLUE_TRINKET posé par le joueur ; deward = `WARD_KILL` dont le joueur tient le deward (il a peut-être simplement attaqué la ward : estimation). Changer de balise conserve les charges (plafonnées).
Affichage (panneau de droite) : icône de balise assombrie avec le décompte en secondes quand il n'y a plus de charge, pastilles jaunes (pleines/vides) au-dessus pour les charges, infobulle « n/2 charges · prochaine dans X s ».
Limites : hâte d'aptitude ignorée (non fournie par la timeline) ; les balises de contrôle ne comptent pas ; la charge de l'objet de quête du support n'est pas suivie.
Test : pytest (52), simulation vérifiée sur une vraie partie (rendu Firefox à 11:12 : décomptes 88 s et 14 s).

### 2026-12-17 · claude · Rofl2Macro : balise comme dans le jeu (1 charge au départ, balayage)
Correction : les joueurs commencent avec UNE seule ward ; la 2e charge arrive à la 1re recharge (≈ 3:30 niv. 1). `build_trinket_states` démarre à 1 charge avec la recharge déjà lancée (une balise à 1 charge max n'a pas de minuteur).
Affichage : le compteur de charges est un badge numérique (1 ou 2) sur l'emplacement, comme le jeu, à la place des pastilles ; sans charge, balayage horaire sombre (conic-gradient) + secondes restantes, calculé avec le temps écoulé depuis le début de la recharge. Vérifié sur EUW1_8075681016 à 2:10 : wards à 1 charge ou en recharge (80 s), jamais 2 au départ. Tests mis à jour (52).

### 2026-12-17 · claude · Rofl2Macro : recharge de balise ANNULÉE
Décision de l'utilisateur : retour au premier rendu, l'emplacement montre seulement la balise tenue (ward / deward / balise bleue, pastille rose = balises de contrôle), sans charges, sans animation ni décompte. Retirés : `build_trinket_states`, `trinkets` dans les données, `updateTrinketCooldown`, styles `.cd`/badge. Conservé : la ward est donnée dès 0:00 (pas de rond vide avant l'achat). Les wards restent sans position (timeline) donc absentes de la carte. Tests : 50.

### 2026-12-17 · claude · Rofl2Macro : rang solo/duo à côté des pseudos
Décision : `RiotClient.solo_rank(puuid)` (league-v4 `entries/by-puuid`, file RANKED_SOLO_5x5) appelé par `macro.fetch_rank` pour les 10 joueurs ; l'échec d'un joueur (RiotError) donne `rank: None` sans bloquer la page (RiotAuthError remonte). Le `puuid` n'est jamais envoyé au navigateur. Badge coloré à côté du nom du champion (ex. « GM 2274 LP », « E2 54 LP », « — » = non classé), infobulle avec V/D.
Coût en requêtes Riot de /macro : 2 (match + timeline) avant, 12 maintenant (+10 ranks), mesuré avec `requests_made`. Data Dragon n'est pas compté (sans clé). La clé de dev autorise 100 requêtes/2 min : ~8 parties par fenêtre.
Limite : c'est le rang ACTUEL, pas celui de la partie. Tests : 52.

### 2026-12-17 · claude · Rofl2Macro : fenêtres de kill, points de combat
Constat précision : la timeline n'a qu'UNE position par joueur et par minute. Sur EUW1_8075681016, aucun segment minute à minute n'exige plus de 450 u/s en ligne droite : les vitesses moyennes sont plausibles, mais le mouvement est reconstruit à vitesse constante (un vrai joueur attend, puis fonce), d'où l'impression de « super vite » surtout quand le trajet routé est long.
Décision : `applyFights` (macro.js) ajoute, pour le tueur et les assistants, la position de la victime (exacte) à l'instant du kill comme point du trajet, si elle est à < 1500 u de la position estimée et si la vitesse avec les points voisins reste ≤ 650 u/s ; ignoré si le joueur est mort ou en rappel. Reste une estimation (portée des sorts).
Décision : « Fenêtres de kill » (case `#mFeed`, activée par défaut) : en haut à gauche de la carte, 5 kills max pendant 6 s après chaque kill : icône du tueur, assistants en petit, épées officielles (`icons.kills`), victime ; bordure à la couleur de l'équipe ; tueur absent (tour/sbire) = pastille ⌂. Reconstruit seulement quand la liste change (`updateFeed`).
Test : pytest (52), rendu Firefox sur EUW1_8075681016 à 2:08.

### 2026-12-17 · claude · Rofl2Macro : notifications plus longues + tourelles / inhibiteurs / monstres
Cause de « elles disparaissent trop vite » : la durée était en temps de JEU (6 s) alors que la lecture est à ×5 par défaut (≈ 1 s réelle), et 5 notifications max. Désormais : durée en temps RÉEL (9 s × vitesse de lecture, donc ≈ 9 s à l'écran quelle que soit la vitesse), 7 notifications max, les lignes déjà affichées sont conservées (pas d'animation relancée à chaque nouveau kill).
Ajout : tourelles (« Tourelle T1 mid détruite »), inhibiteurs (« Inhibiteur bot détruit ») et monstres épiques (dragon + élément, Baron, Héraut, larves, Atakhan) avec le tueur (⌂ si sbires/monstres), les assistants et l'icône officielle (`tower_*`, nouveau `inhib_100/200`, icônes de minimap pour les monstres). `macro.py` envoie désormais `assists` sur tous les événements. Case renommée « Notifications » (`#mFeed`). Test : pytest (52), rendu Firefox sur EUW1_8075681016 à 25:38.

### 2026-12-17 · claude · Rofl2Macro : audit des positions (vitesses impossibles) et corrections
Veille : JustMapControl (React/Symfony) affiche la position de chaque minute telle quelle, sans interpolation ; 3DHeat-Ext-Riot (et son « Watcher ») confirme que les positions d'un `.rofl` sont chiffrées et prend lui aussi les positions de l'API Riot ; pyLoL / LAVA font de la vision par ordinateur sur une vidéo ; lol-ops-sim lit l'API de replay du client (port 2999) pendant la lecture. Aucun projet ouvert trouvé ne fait mieux que l'API + interpolation : la routine de chemin A* est plus poussée.
Audit (script Node chargeant `macro.js` sur 4 vraies parties, vitesse de chaque segment de la série finale) : 41 segments > 700 u/s dont 8 > 1500 u/s (jusqu'à 2900 u/s) sur la 1re partie. Causes : (1) `leave` d'un rappel = dernier achat + 4 s alors que la position connue suivante est déjà loin ; (2) réapparition estimée par la formule alors que la position suivante prouve que le joueur est revenu plus tôt ; (3) points de combat insérés avec un contrôle de vitesse en ligne droite (le trajet routé est plus long).
Corrections (macro.js) : le départ de base est avancé pour que la position suivante soit atteignable à 450 u/s (×1,15 de détour), jamais avant le dernier achat + 0,5 s (`last_buy` envoyé par `detect_recalls`) ; la réapparition est avancée de la même façon, jamais sous 60 % du temps estimé ; contrôle des points de combat sur la longueur du trajet routé (≤ 550 u/s). Résultat sur 4 parties : plus aucun segment > 800 u/s (avant : jusqu'à 2900), reste ≤ 7 segments > 700 u/s, plausibles avec Flash ou bottes.
Limites : la position reste au pas d'une minute ; TP non détectés quand aucune position proche ne suit ; le départ de base n'est jamais connu précisément. Tests : 52.
