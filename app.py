"""Interface web : recherche de matchups ADC/support dans les parties Master+.

L'accès est protégé par une clé API Riot saisie dans un popup : elle est vérifiée
auprès de Riot, puis une session signée est ouverte dans le navigateur.
"""
import os
import re
from urllib.parse import quote

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

import config
import db
import crawl_service
import ddragon
import macro
import replay_db
import rofl
import scoreboard
import team_stats
from riot_client import PLATFORM_LABELS, REGION_BY_PLATFORM, RiotAuthError, RiotClient, RiotError, estimate_seconds

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024  # seuls le début et la fin d'un .rofl sont envoyés
# Secret de session persistant (généré une fois dans .env).
app.secret_key = config.get_secret_key()

DB_PATH = os.environ.get("LOL_DB", "lol_stats.db")
PLATFORM = os.environ.get("RIOT_PLATFORM", "euw1")
crawl_job = crawl_service.CrawlJob(DB_PATH)

TIERS = [
    ("master", "Master+"),
    ("grandmaster", "Grand Master+"),
    ("challenger", "Challenger"),
]
SLOTS = [
    ("ally_adc", "ADC allié", "BOTTOM"),
    ("ally_sup", "Support allié", "UTILITY"),
    ("enemy_adc", "ADC ennemi", "BOTTOM"),
    ("enemy_sup", "Support ennemi", "UTILITY"),
]


def read_filters(args):
    tier = args.get("tier", "master")
    return {
        "tier": tier if tier in db.TIER_RANK else "master",
        "patch": args.get("patch") or None,  # brut : "", "last3" ou "16.24"
        "platform": args.get("platform") if args.get("platform") in REGION_BY_PLATFORM else None,
        "ally_adc": args.get("ally_adc") or None,
        "ally_sup": args.get("ally_sup") or None,
        "enemy_adc": args.get("enemy_adc") or None,
        "enemy_sup": args.get("enemy_sup") or None,
    }


def validate_key(key):
    """Renvoie (ok, message) après un appel réel à l'API Riot."""
    if not key:
        return False, "Saisis une clé API."
    try:
        RiotClient(key, PLATFORM).check_key()
        return True, "Clé valide."
    except RiotAuthError:
        return False, "Cette clé ne fonctionne pas : Riot l'a refusée, elle est probablement expirée."
    except RiotError:
        return False, "Impossible de vérifier la clé : l'API Riot ne répond pas, réessaie dans un instant."


def is_authed():
    """Session ouverte, ou clé déjà présente dans .env et toujours valide (vérifiée une fois par session)."""
    if session.get("authed"):
        return True
    key = config.get_api_key()
    if key and validate_key(key)[0]:
        session["authed"] = True
        return True
    return False


DPM_URL = "https://dpm.lol/{name}-{tag}"


def dpm_url(name, tag):
    """Lien vers le profil dpm.lol d'un joueur (None si le Riot ID est inconnu)."""
    if not name:
        return None
    return DPM_URL.format(name=quote(name, safe=""), tag=quote(tag, safe="")) if tag else \
        "https://dpm.lol/" + quote(name, safe="")


def recent_patches(conn=None):
    """3 derniers patchs du jeu (Data Dragon) ; à défaut, les 3 plus récents présents en base."""
    return ddragon.get_recent_patches(3) or (db.patches(conn)[:3] if conn else [])


def resolve_patch(raw, recent):
    """Valeur du formulaire -> filtre SQL : None (tous), "16.24" ou liste des 3 derniers patchs."""
    if raw == "last3":
        return recent or None
    return raw if raw and re.fullmatch(r"\d+\.\d+", raw) else None


def patch_options(conn, recent):
    """[(valeur, libellé)] : « Tous », « 3 derniers patchs » puis chacun de ces 3 patchs avec son nombre de parties."""
    counts = db.patch_counts(conn)
    opts = [("", "Tous les patchs")]
    if recent:
        opts.append(("last3", f"3 derniers patchs ({sum(counts.get(p, 0) for p in recent)})"))
        opts += [(p, f"{p} ({counts.get(p, 0)})") for p in recent]
    return opts


def region_options(stored):
    """[(clé plateforme, libellé, nb de parties)] : celles en base si `stored`, sinon toutes les régions connues."""
    if stored:
        return [(k.lower(), PLATFORM_LABELS.get(k.lower(), k), n) for k, n in stored.items()]
    return [(k, PLATFORM_LABELS.get(k, k), 0) for k in sorted(REGION_BY_PLATFORM, key=lambda k: PLATFORM_LABELS.get(k, k))]


POSITION_LABEL = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Support"}


def _champ(assets, name):
    c = assets["champions"].get((name or "").lower())
    return {"id": name, "name": c["name"] if c else (name or "—"), "icon": c["icon"] if c else None}


def decorate_duos(duos):
    assets = ddragon.get_assets()
    for key in ("best", "popular"):
        for d in duos[key]:
            d["adc_c"], d["sup_c"] = _champ(assets, d["adc"]), _champ(assets, d["sup"])
    return duos


def decorate_duo_detail(detail, adc, sup):
    assets = ddragon.get_assets()
    spells, items = assets["spells"], assets["items"]
    detail["adc_c"], detail["sup_c"] = _champ(assets, adc), _champ(assets, sup)
    for role in ("adc", "sup"):
        for sp in detail[role]["spells"]:
            sp["objs"] = [spells.get(i, {"name": "?", "icon": None}) for i in sp["key"]]
        for it in detail[role]["item_stats"]:
            it["obj"] = items.get(it["key"], {"name": f"Objet {it['key']}", "icon": None})
    for e in detail["enemies"]:
        e["adc_c"], e["sup_c"] = _champ(assets, e["adc"]), _champ(assets, e["sup"])
    return detail


def decorate(result):
    """Ajoute icônes et libellés (champions, sorts, items) aux parties à afficher."""
    assets = ddragon.get_assets()
    champs, items, spells = assets["champions"], assets["items"], assets["spells"]

    def champ(name):
        c = champs.get((name or "").lower())
        return {"name": c["name"] if c else (name or "—"), "icon": c["icon"] if c else None}

    done = set()  # une partie peut figurer deux fois (une par perspective) et partage alors sa draft
    for m in result["matches"]:
        m["ally"] = [champ(n) for n in m["ally"]]
        m["enemy"] = [champ(n) for n in m["enemy"]]
        if id(m["draft"]) in done:
            continue
        done.add(id(m["draft"]))
        for players in m["draft"].values():
            for p in players:
                p.update(champ=champ(p["champion"]), role=POSITION_LABEL.get(p["position"], "—"),
                         dpm=dpm_url(p["name"], p["tag"]))
                p["kda"] = f"{(p['kills'] + p['assists']) / max(p['deaths'], 1):.2f}"
                if p["build"] is not None:
                    p["spells"] = [spells.get(i, {"name": "?", "icon": None}) for i in p["spells"]]
                    p["build"] = [items.get(i, {"name": f"Objet {i}", "icon": None}) if i else None for i in p["build"]]
    return result


@app.context_processor
def nav_context():
    """Variable utilisée par la navbar (sans appel réseau : seule la session est lue)."""
    return {"authed": bool(session.get("authed"))}


@app.route("/")
def home():
    return render_template("home.html")


@app.route("/2v2")
def tools_2v2():
    if not is_authed():
        return render_template("index.html", locked=True, tiers=TIERS, slots=SLOTS,
                               champs=[], patches=[],
                               filters=read_filters({}), result=None, total=0, duos=None, recent=[],
                               regions=[], all_regions=region_options({}))

    filters = read_filters(request.args)
    conn = db.connect(DB_PATH)
    try:
        total = db.count_matches(conn)
        recent = recent_patches(conn)
        patches = patch_options(conn, recent)
        patch_filter = resolve_patch(filters["patch"], recent)
        stored = db.platforms(conn)  # {"EUW1": n, "KR": n}
        submitted = "tier" in request.args  # le formulaire envoie toujours le palier
        result = None
        duos = None
        if total:
            duos = decorate_duos(db.duo_leaderboard(
                conn, db.TIER_RANK[filters["tier"]], patch_filter, platform=filters["platform"]))
        if submitted and total:
            result = db.search_matchups(conn, {
                **{k: filters[k] for k in ("ally_adc", "ally_sup", "enemy_adc", "enemy_sup")},
                "patch": patch_filter,
                "min_tier": db.TIER_RANK[filters["tier"]],
                "platform": filters["platform"],
            })
            decorate(result)
    finally:
        conn.close()

    champs = ddragon.get_champions()["champions"]
    return render_template(
        "index.html",
        locked=False, tiers=TIERS, slots=SLOTS, champs=champs, patches=patches,
        filters=filters, result=result, total=total, duos=duos, recent=recent,
        regions=region_options(stored), all_regions=region_options({}),
    )


@app.route("/2v2/duo/<adc>/<sup>")
def duo(adc, sup):
    """Page d'un duo ADC + support : builds, sorts, dégâts, et adaptation à une botlane ennemie."""
    if not is_authed():
        return redirect(url_for("tools_2v2"))  # affiche le popup de clé API
    filters = read_filters(request.args)
    conn = db.connect(DB_PATH)
    try:
        recent = recent_patches(conn)
        patches = patch_options(conn, recent)
        detail = db.duo_detail(conn, adc, sup, db.TIER_RANK[filters["tier"]], resolve_patch(filters["patch"], recent),
                               filters["enemy_adc"], filters["enemy_sup"], platform=filters["platform"])
    finally:
        conn.close()
    assets = ddragon.get_assets()
    detail = decorate_duo_detail(detail, adc, sup)
    return render_template(
        "duo.html", adc=adc, sup=sup, detail=detail, filters=filters, tiers=TIERS, patches=patches,
        patch_label=dict(patches).get(filters["patch"] or "", filters["patch"] or "Tous les patchs"),
        region_label=PLATFORM_LABELS.get(filters["platform"], "Toutes les régions") if filters["platform"] else "Toutes les régions",
        champs=ddragon.get_champions()["champions"],
        enemy_adc_c=_champ(assets, filters["enemy_adc"]) if filters["enemy_adc"] else None,
        enemy_sup_c=_champ(assets, filters["enemy_sup"]) if filters["enemy_sup"] else None,
    )


MATCH_ID_RE = re.compile(r"^(?:([A-Za-z]{2,4}\d?)[-_])?(\d{6,12})$")
READ_LIMIT = 2 * 1024 * 1024
REPLAY_LIMIT = 100 * 1024 * 1024


@app.route("/macro")
def macro_page():
    return render_template("macro.html", locked=not is_authed(), regions=region_options({}))


@app.route("/api/macro", methods=["POST"])
def macro_load():
    """Identifie la partie (replay ou identifiant saisi) puis renvoie positions et événements depuis l'API Riot."""
    if not is_authed():
        return jsonify({"ok": False, "message": "Non authentifié."}), 401
    form = request.form
    replay = None
    if "head" in request.files:
        try:
            replay = rofl.parse_rofl(
                request.files["head"].read(READ_LIMIT),
                request.files["tail"].read(READ_LIMIT) if "tail" in request.files else b"",
                form.get("filename", ""))
        except rofl.RoflError as exc:
            return jsonify({"ok": False, "message": str(exc)}), 400

    hint, game_id = None, None
    manual = (form.get("match_id") or "").strip()
    if manual:
        m = MATCH_ID_RE.match(manual)
        if not m:
            return jsonify({"ok": False, "message": "Identifiant invalide : attendu EUW1_1234567890 ou 1234567890."}), 400
        hint, game_id = (m.group(1) or "").lower() or None, int(m.group(2))
    elif replay and replay["game_id"]:
        hint, game_id = replay["platform_hint"], replay["game_id"]
    if game_id is None:
        return jsonify({"ok": False, "need_match_id": True, "message":
                        "Identifiant de partie introuvable dans ce replay : saisis-le ci-dessous (ex. EUW1_1234567890)."}), 422

    chosen = form.get("platform", "")
    platform = chosen if chosen in REGION_BY_PLATFORM else hint if hint in REGION_BY_PLATFORM else PLATFORM
    match_id = f"{platform.upper()}_{game_id}"
    try:
        client = RiotClient(config.get_api_key(), platform)
        data = macro.build_macro(client, match_id, replay, ddragon.get_assets())
    except macro.MacroError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 404
    except RiotAuthError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 401
    except RiotError as exc:
        return jsonify({"ok": False, "message": f"Erreur Riot : {exc}"}), 502
    data["map"] = ddragon.map_url()
    data["source"] = (replay or {}).get("game_id_source") if not manual else "saisie manuelle"
    return jsonify({"ok": True, **data})


@app.route("/custom")
def custom_page():
    """Import d'un replay : tout est lu dans le fichier, aucune clé API n'est nécessaire."""
    return render_template("custom.html")


@app.route("/custom/support")
def custom_support():
    """Stats cumulées du support allié (choisi dans la liste) sur les replays importés."""
    return _role_page("UTILITY")


def _role_page(position):
    conn = replay_db.connect(DB_PATH)
    try:
        players = team_stats.players(conn, position)
        wanted = request.args.get("player")
        selected = next((p["key"] for p in players if p["key"] == wanted), players[0]["key"] if players else None)
        stats = team_stats.role_stats(conn, selected, position) if selected else None
    finally:
        conn.close()
    return render_template("custom_role.html", role_label=POSITION_LABEL[position], players=players, selected=selected,
                           stats=stats, champs=ddragon.get_assets()["champions"] if stats else {})


@app.route("/api/custom", methods=["POST"])
def custom_import():
    """Enregistre un replay complet en base et renvoie son tableau des scores (fragment HTML)."""
    request.max_content_length = REPLAY_LIMIT  # seule route qui reçoit un fichier entier
    upload = request.files.get("file")
    if upload is None:
        return jsonify({"ok": False, "message": "Choisis un fichier .rofl."}), 400
    conn = replay_db.connect(DB_PATH)
    try:
        result = replay_db.import_replay(conn, upload.read(), upload.filename or "replay.rofl")
    except rofl.RoflError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    else:
        roles = team_stats.game_roles(conn, result["replay_id"])
        allied = team_stats.allied_team(conn, result["replay_id"])
    finally:
        conn.close()
    game = scoreboard.build(result["replay"], ddragon.get_assets())
    status = "Enregistrée" if result["new"] else "Déjà en base"
    message = f"{status} : {result['deaths']} morts et {result['level_ups']} montées de niveau horodatées."
    return jsonify({"ok": True, "message": message, "html": render_template(
        "_scoreboard.html", game=game, roles=roles, allied=allied, role_labels=POSITION_LABEL,
        by_slot={p["slot"]: p for p in game["columns"]})})


@app.route("/api/key", methods=["POST"])
def submit_key():
    key = ((request.get_json(silent=True) or {}).get("key") or "").strip()
    ok, message = validate_key(key)
    if ok:
        config.set_env_var("RIOT_API_KEY", key)  # persistée dans .env, lue aussi par le crawler
        session.clear()
        session["authed"] = True
        session.permanent = False
    return jsonify({"ok": ok, "message": message}), (200 if ok else 401)


def _int_arg(data, name, default, lo, hi):
    try:
        return max(lo, min(hi, int(data.get(name, default))))
    except (TypeError, ValueError):
        return default


@app.route("/api/patches")
def patches_info():
    if not is_authed():
        return jsonify({"ok": False}), 401
    return jsonify({"ok": True, "recent": ddragon.get_recent_patches(3)})


@app.route("/api/purge/preview")
def purge_preview():
    """Ce qu'une purge supprimerait : parties des patchs autres que les 3 derniers."""
    if not is_authed():
        return jsonify({"ok": False}), 401
    keep = ddragon.get_recent_patches(3)
    if not keep:
        return jsonify({"ok": False, "message": "Impossible de déterminer les 3 derniers patchs (Data Dragon injoignable)."}), 503
    conn = db.connect(DB_PATH)
    try:
        old = db.old_patch_counts(conn, keep)
    finally:
        conn.close()
    return jsonify({"ok": True, "keep": keep, "old": old, "matches": sum(old.values())})


@app.route("/api/purge", methods=["POST"])
def purge():
    if not is_authed():
        return jsonify({"ok": False}), 401
    if not (request.get_json(silent=True) or {}).get("confirm"):
        return jsonify({"ok": False, "message": "Confirmation manquante."}), 400
    if crawl_job.status()["status"] in ("running", "stopping"):
        return jsonify({"ok": False, "message": "Une collecte est en cours : arrête-la avant de purger."}), 409
    keep = ddragon.get_recent_patches(3)
    if not keep:
        return jsonify({"ok": False, "message": "Impossible de déterminer les 3 derniers patchs : purge annulée."}), 503
    conn = db.connect(DB_PATH)
    try:
        result = db.purge_old_patches(conn, keep)
    finally:
        conn.close()
    return jsonify({"ok": True, "keep": keep, **result})


@app.route("/api/crawl/estimate")
def crawl_estimate():
    """Durée maximale prévue (aucune partie déjà connue, aucun joueur déjà scanné)."""
    if not is_authed():
        return jsonify({"ok": False}), 401
    tiers = [t for t in request.args.getlist("tier") if t in db.TIER_RANK] or list(db.TIER_RANK)
    platforms = [p for p in request.args.getlist("platform") if p in REGION_BY_PLATFORM] or [PLATFORM]
    players = _int_arg(request.args, "players", 100, 1, crawl_service.MAX_PLAYERS_PER_TIER)
    matches = _int_arg(request.args, "matches", 20, 1, crawl_service.MAX_MATCHES_PER_PLAYER)
    n = crawl_service.estimate_requests(len(tiers), players, matches, len(platforms))
    return jsonify({"ok": True, "requests": n, "seconds": int(estimate_seconds(n))})


@app.route("/api/crawl/start", methods=["POST"])
def crawl_start():
    if not is_authed():
        return jsonify({"ok": False, "message": "Non authentifié."}), 401
    data = request.get_json(silent=True) or {}
    tiers = [t for t in data.get("tiers", []) if t in db.TIER_RANK] or list(db.TIER_RANK)
    players = _int_arg(data, "players", 100, 1, crawl_service.MAX_PLAYERS_PER_TIER)
    matches = _int_arg(data, "matches", 20, 1, crawl_service.MAX_MATCHES_PER_PLAYER)
    platforms = list(dict.fromkeys(p for p in data.get("platforms", []) if p in REGION_BY_PLATFORM)) or [PLATFORM]
    ok, message = crawl_job.start(platforms, tiers, players, matches, last_patches=3 if data.get("last_patches") else 0)
    return jsonify({"ok": ok, "message": message}), (200 if ok else 409)


@app.route("/api/crawl/stop", methods=["POST"])
def crawl_stop():
    if not is_authed():
        return jsonify({"ok": False}), 401
    return jsonify({"ok": crawl_job.stop()})


@app.route("/api/crawl/status")
def crawl_status():
    if not is_authed():
        return jsonify({"ok": False}), 401
    return jsonify({"ok": True, **crawl_job.status()})


@app.route("/logout")
def logout():
    """Oublie la clé : retire-la du .env et ferme la session."""
    crawl_job.stop()
    config.remove_env_var("RIOT_API_KEY")
    session.clear()
    return redirect(url_for("home"))


if __name__ == "__main__":
    app.run(debug=True, use_reloader=False, port=int(os.environ.get("PORT", 5000)))
