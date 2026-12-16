"""Interface web : recherche de matchups ADC/support dans les parties Master+.

L'accès est protégé par une clé API Riot saisie dans un popup : elle est vérifiée
auprès de Riot, puis une session signée est ouverte dans le navigateur.
"""
import os
from urllib.parse import quote

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

import config
import db
import crawl_service
import ddragon
from riot_client import RiotAuthError, RiotClient, RiotError, estimate_seconds

app = Flask(__name__)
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
        "patch": args.get("patch") or None,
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


@app.route("/")
def index():
    if not is_authed():
        return render_template("index.html", locked=True, tiers=TIERS, slots=SLOTS,
                               champs=[], patches=[],
                               filters=read_filters({}), result=None, total=0, duos=None)

    filters = read_filters(request.args)
    conn = db.connect(DB_PATH)
    try:
        total = db.count_matches(conn)
        patches = db.patches(conn)
        submitted = "tier" in request.args  # le formulaire envoie toujours le palier
        result = None
        duos = None
        if total:
            duos = decorate_duos(db.duo_leaderboard(conn, db.TIER_RANK[filters["tier"]], filters["patch"]))
        if submitted and total:
            result = db.search_matchups(conn, {
                **{k: filters[k] for k in ("ally_adc", "ally_sup", "enemy_adc", "enemy_sup", "patch")},
                "min_tier": db.TIER_RANK[filters["tier"]],
            })
            decorate(result)
    finally:
        conn.close()

    champs = ddragon.get_champions()["champions"]
    return render_template(
        "index.html",
        locked=False, tiers=TIERS, slots=SLOTS, champs=champs, patches=patches,
        filters=filters, result=result, total=total, duos=duos,
    )


@app.route("/duo/<adc>/<sup>")
def duo(adc, sup):
    """Page d'un duo ADC + support : builds, sorts, dégâts, et adaptation à une botlane ennemie."""
    if not is_authed():
        return redirect(url_for("index"))
    filters = read_filters(request.args)
    conn = db.connect(DB_PATH)
    try:
        detail = db.duo_detail(conn, adc, sup, db.TIER_RANK[filters["tier"]], filters["patch"],
                               filters["enemy_adc"], filters["enemy_sup"])
        patches = db.patches(conn)
    finally:
        conn.close()
    assets = ddragon.get_assets()
    detail = decorate_duo_detail(detail, adc, sup)
    return render_template(
        "duo.html", adc=adc, sup=sup, detail=detail, filters=filters, tiers=TIERS, patches=patches,
        champs=ddragon.get_champions()["champions"],
        enemy_adc_c=_champ(assets, filters["enemy_adc"]) if filters["enemy_adc"] else None,
        enemy_sup_c=_champ(assets, filters["enemy_sup"]) if filters["enemy_sup"] else None,
    )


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


@app.route("/api/crawl/estimate")
def crawl_estimate():
    """Durée maximale prévue (aucune partie déjà connue, aucun joueur déjà scanné)."""
    if not is_authed():
        return jsonify({"ok": False}), 401
    tiers = [t for t in request.args.getlist("tier") if t in db.TIER_RANK] or list(db.TIER_RANK)
    players = _int_arg(request.args, "players", 100, 1, crawl_service.MAX_PLAYERS_PER_TIER)
    matches = _int_arg(request.args, "matches", 20, 1, crawl_service.MAX_MATCHES_PER_PLAYER)
    n = crawl_service.estimate_requests(len(tiers), players, matches)
    return jsonify({"ok": True, "requests": n, "seconds": int(estimate_seconds(n))})


@app.route("/api/crawl/start", methods=["POST"])
def crawl_start():
    if not is_authed():
        return jsonify({"ok": False, "message": "Non authentifié."}), 401
    data = request.get_json(silent=True) or {}
    tiers = [t for t in data.get("tiers", []) if t in db.TIER_RANK] or list(db.TIER_RANK)
    players = _int_arg(data, "players", 100, 1, crawl_service.MAX_PLAYERS_PER_TIER)
    matches = _int_arg(data, "matches", 20, 1, crawl_service.MAX_MATCHES_PER_PLAYER)
    ok, message = crawl_job.start(PLATFORM, tiers, players, matches)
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
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True, use_reloader=False, port=int(os.environ.get("PORT", 5000)))
