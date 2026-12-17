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

### 2026-12-16 · claude · Plan d'import des .rofl de parties personnalisées
Fait : étude dans `docs/plan-import-rofl.md` (aucun code modifié). Vérifié sur 66 vrais replays ROFL2 : stats de fin de partie seulement, pas de chronologie.
À corriger : `rofl.py` lit `RIOT_ID_TAGLINE` au lieu de `RIOT_ID_TAG_LINE`.
Question (humain) : peux-tu fournir un `.rofl` d'une partie personnalisée ?

### 2026-12-16 · claude · Page « Parties perso » (/custom)
Fait : import d'un .rofl sans clé API (`scoreboard.py`, `custom.html`, `custom.js`), tag `RIOT_ID_TAG_LINE` corrigé, `.claude/launch.json` ajouté. 33 tests OK ; vérifié dans le navigateur avec un vrai replay (file non identifiée).
Reste : essai avec un replay de partie personnalisée ; rien n'est stocké en base (étapes 2 à 4 du plan).

### 2026-12-16 · claude · Stockage complet des replays
Décision : tables `replay*` (`replay_db.py`), séparées du crawler ; les blocs d'origine sont conservés (≈ taille du fichier, ~1,2 Go pour 66).
Fait : ROFL2 découpé entièrement (second flottant par paquet depuis 16.23). Contenu des paquets brouillé par patch, non décodé. Morts : recoupement avec NUM_DEATHS (65/66) ; niveaux (33/66). Vérifié sur une base temporaire.
Reste : expliquer les niveaux manquants ; l'exploitation des données (affichage, stats) est à définir.

### 2026-12-16 · claude · Menu Support des parties perso
Fait : `/custom/support` (`team_stats.py`) : stats cumulées du support choisi, face au support adverse, champions, ADC partenaire, liste des parties. Le replay ne dit pas quelle équipe est la nôtre : on choisit le joueur (par défaut le plus fréquent). 38 tests OK ; vérifié sur la base temporaire des 66 replays.
Reste : Top, Jungle, Mid, ADC (`_role_page` et `custom_role.html` sont génériques ; les stats affichées sont à adapter par rôle).

### 2026-12-16 · claude · Blocs « Global » et « Rôle » après import
Décision (humain) : après l import, la page affiche « Global » (tableaux des scores) puis « Rôle » (duel Top/Jungle/Mid/ADC/Support sur CETTE partie). Équipe alliée supposée = celle du joueur le plus souvent vu dans la base, modifiable par un bouton. 39 tests OK ; vérifié dans le navigateur sur une base temporaire.

### 2026-12-16 · claude · Cahier des charges du script de relecture
Décision (humain) : d'abord le cahier des charges (`docs/cahier-des-charges.md`), pas de code pour le script pour l'instant.

### 2026-12-17 · claude · Cahier des charges du script : camps, wards, besoins par rôle
`docs/cahier-des-charges.md` : ajout de l'état des camps (fait / pas fait) et de l'emplacement des wards (précisé : la timeline Riot n'a ni position de ward ni événement de camp) ; nouvelle section « Ce que chaque rôle aimerait savoir » (Top, Jungle, Mid, ADC, Support) avec source (Script / Fichier-API / Estimé) et motif ; deux points à vérifier (lecture des camps et des wards camouflées) et deux décisions ouvertes. Le contenu des rôles hors support est une proposition à valider : le cahier était centré sur le support.
