"""Lecture minimale d'un replay .rofl : métadonnées de la partie et identifiant de partie.

Ce qu'on lit (et rien de plus) :
- la signature « RIOT » ;
- le JSON de métadonnées (durée, joueurs, champions), cherché par motif pour tolérer les variantes de format
  (au début du fichier pour les anciens replays, en pied de fichier pour les plus récents) ;
- l'identifiant de partie dans l'en-tête de charge utile (ancienne disposition), accepté seulement si la durée
  qu'il contient colle à celle des métadonnées ; sinon on se rabat sur le nom du fichier.

Les positions des joueurs NE sont PAS lues dans le replay : la charge utile est chiffrée et compressée dans un format
réseau propre à chaque patch. Elles viennent de la timeline de l'API Riot (voir macro.py).
"""
import json
import re
import struct

MAGIC = b"RIOT"
SIGNATURE_END = 6 + 256  # 6 octets de signature de format + 256 octets de signature numérique
HEADER_FORMAT = "<HIIIIII"  # longueur d'en-tête, longueur fichier, offset/longueur métadonnées, offset/longueur
#                             en-tête de charge utile, offset charge utile
FILENAME_RE = re.compile(r"^([A-Za-z]{2,4}\d?)[-_](\d{6,12})(?:\D|$)")  # EUW1-7234567890.rofl
VERSION_RE = re.compile(rb"\d{1,2}\.\d{1,2}\.\d{3,4}\.\d{3,5}")  # version du jeu, en clair près du début
_METADATA_MARKERS = ('{"gameLength"', '{"lastGameChunkId"', '{"lastKeyFrameId"')


class RoflError(ValueError):
    """Fichier illisible ou qui n'est pas un replay."""


def _find_metadata(data):
    text = data.decode("utf-8", errors="ignore")
    decoder = json.JSONDecoder()
    starts = [m.start() for marker in _METADATA_MARKERS for m in re.finditer(re.escape(marker), text)]
    stats_at = text.find('"statsJson"')
    if stats_at != -1:
        brace = text.rfind("{", 0, stats_at)
        if brace != -1:
            starts.append(brace)
    for start in sorted(set(starts)):
        try:
            obj, _ = decoder.raw_decode(text, start)
        except ValueError:
            continue
        if isinstance(obj, dict) and ("statsJson" in obj or "gameLength" in obj):
            return obj
    return None


def _footer_metadata(data):
    """Replays récents (ROFL2) : les 4 derniers octets donnent la longueur du JSON qui les précède."""
    if len(data) < 8:
        return None
    length = struct.unpack("<I", data[-4:])[0]
    if not 0 < length <= len(data) - 4:
        return None
    try:
        obj = json.loads(data[-4 - length:-4].decode("utf-8"))
    except ValueError:
        return None
    return obj if isinstance(obj, dict) and ("statsJson" in obj or "gameLength" in obj) else None


def _players(metadata):
    raw = metadata.get("statsJson")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = []
    players = []
    for p in raw if isinstance(raw, list) else []:
        if not isinstance(p, dict):
            continue
        players.append({
            "champion": str(p.get("SKIN") or p.get("CHAMPION") or ""),
            "name": str(p.get("RIOT_ID_GAME_NAME") or p.get("NAME") or ""),
            "tag": str(p.get("RIOT_ID_TAG_LINE") or ""),
            "team": str(p.get("TEAM") or ""),
            "position": str(p.get("TEAM_POSITION") or p.get("INDIVIDUAL_POSITION") or ""),
            "stats": p,  # tous les champs bruts du replay
        })
    return players


def _payload_game_id(head, game_length_ms):
    """Identifiant de partie lu dans l'en-tête de charge utile, ou None s'il n'est pas fiable."""
    if len(head) < SIGNATURE_END + struct.calcsize(HEADER_FORMAT):
        return None
    try:
        _, _, _, _, payload_header_offset, _, _ = struct.unpack_from(HEADER_FORMAT, head, SIGNATURE_END)
        game_id, match_length_ms = struct.unpack_from("<QI", head, payload_header_offset)
    except struct.error:
        return None
    if not 10**6 <= game_id < 10**12:
        return None
    if not game_length_ms or abs(match_length_ms - game_length_ms) > 5000:
        return None  # durée incohérente : on n'a probablement pas la bonne disposition d'en-tête
    return game_id


def parse_filename(filename):
    """'EUW1-7234567890.rofl' -> ('euw1', 7234567890) ; (None, None) si le nom ne suit pas ce modèle."""
    m = FILENAME_RE.match((filename or "").rsplit("/", 1)[-1])
    return (m.group(1).lower(), int(m.group(2))) if m else (None, None)


def parse_rofl(head, tail=b"", filename=""):
    """Analyse le début (et la fin) d'un .rofl.

    Renvoie {"game_length_ms", "players", "game_id", "game_id_source", "platform_hint"} ; game_id peut être None
    (l'appelant demandera alors l'identifiant à l'utilisateur).
    """
    if not head.startswith(MAGIC):
        raise RoflError("Ce fichier n'est pas un replay .rofl (signature RIOT absente).")

    metadata = _footer_metadata(tail or head) or _find_metadata(head) or (_find_metadata(tail) if tail else None)
    if metadata is None:
        raise RoflError("Métadonnées introuvables : format de replay non reconnu.")

    try:
        length_ms = int(metadata.get("gameLength") or 0)
    except (TypeError, ValueError):
        length_ms = 0

    game_id, source = _payload_game_id(head, length_ms), "en-tête du replay"
    platform_hint, name_id = parse_filename(filename)
    if game_id is None and name_id is not None:
        game_id, source = name_id, "nom du fichier"
    if game_id is None:
        source = None

    version = VERSION_RE.search(head[:64])

    return {"version": version.group().decode() if version else None, "game_length_ms": length_ms, "players": _players(metadata), "game_id": game_id,
            "game_id_source": source, "platform_hint": platform_hint}
