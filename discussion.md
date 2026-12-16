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
