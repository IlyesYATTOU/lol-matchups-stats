"""Contenu binaire d'un replay ROFL2 : enregistrements compressés (zstd) et paquets réseau.

Disposition (relevée sur de vrais fichiers, patchs 16.1 à 16.24 ; specs communautaires : projet ROFL-X) :
  en-tête « RIOT » + version | enregistrements | signature (256 o) | JSON de métadonnées | longueur du JSON (u32)

Seul le découpage en paquets est lisible (heure, type, entité, taille). Le CONTENU des paquets est brouillé différemment
à chaque patch : on ne le décode pas. Les morts et montées de niveau sont retrouvées en cherchant, fichier par fichier,
le type de paquet dont le nombre d'occurrences par champion égale exactement le score final des dix joueurs.
"""
import json
import struct
from collections import Counter, defaultdict

try:
    from compression import zstd  # Python 3.14+
except ImportError:  # pragma: no cover
    import zstandard

    class zstd:  # même interface minimale
        decompress = staticmethod(lambda data: zstandard.ZstdDecompressor().decompress(data))
        compress = staticmethod(lambda data: zstandard.ZstdCompressor().compress(data))
        ZstdError = zstandard.ZstdError

from rofl import MAGIC, RoflError

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
SIGNATURE_LEN = 256
STREAM_GAME, STREAM_KEYFRAME = 1, 2   # 3 = image-clé initiale, 4 = marqueur de départ
ENTITY_MIN, ENTITY_MAX = 0x40000000, 0x40001000  # identifiants réseau des objets du jeu
_F32, _U32, _U16, _I8 = (struct.Struct(f).unpack_from for f in ("<f", "<I", "<H", "<b"))


def split_file(data):
    """Découpe un .rofl entier : {"header", "records", "signature", "metadata_raw", "metadata"}."""
    if not data.startswith(MAGIC) or len(data) < 300:
        raise RoflError("Ce fichier n'est pas un replay .rofl (signature RIOT absente).")
    try:
        meta_len = _U32(data, len(data) - 4)[0]
        meta_start = len(data) - 4 - meta_len
        end = meta_start - SIGNATURE_LEN
        pos = 15 + data[14]  # juste après la chaîne de version
        if not pos <= end:
            raise ValueError("longueurs incohérentes")
        metadata_raw = data[meta_start:-4].decode("utf-8")
        metadata = json.loads(metadata_raw)
        header, records = data[:pos], []
        while pos < end:
            chunk_id, chunk_type, stream, raw_len, packed_len = struct.unpack_from("<IBIII", data, pos)
            start = pos
            pos += 17
            if data[pos:pos + 4] != ZSTD_MAGIC and data[pos] == 4:
                pos += 1  # octet supplémentaire présent depuis le patch 16.23 environ
            size = packed_len or raw_len
            record_header, body = data[start:pos], data[pos:pos + size]
            pos += size
            records.append({"chunk_id": chunk_id, "chunk_type": chunk_type, "stream": stream >> 24,
                            "raw_len": raw_len, "compressed": bool(packed_len), "header": record_header, "data": body})
        if pos != end:
            raise ValueError("enregistrements incomplets")
    except (struct.error, IndexError, ValueError) as exc:
        raise RoflError(f"Format de replay non reconnu : {exc}.") from exc
    return {"header": header, "records": records, "signature": data[end:meta_start],
            "metadata_raw": metadata_raw, "metadata": metadata}


def record_body(record):
    return zstd.decompress(record["data"]) if record["compressed"] else record["data"]


def packets(body, extra_float):
    """Paquets d'un bloc de jeu : (heure_s, type, entité, taille).

    Depuis le patch 16.23, chaque paquet porte un second flottant après l'heure (`extra_float`).
    """
    pos, time, packet_id, entity, end = 0, 0.0, 0, 0, len(body)
    while pos < end:
        marker = body[pos]
        pos += 1
        if marker & 0x80:
            time += body[pos] / 1000
            pos += 1
        else:
            time = _F32(body, pos)[0]
            pos += 4
        if extra_float:
            pos += 4
        if marker & 0x10:
            length = body[pos]
            pos += 1
        else:
            length = _U32(body, pos)[0]
            pos += 4
        if not marker & 0x40:
            packet_id = _U16(body, pos)[0]
            pos += 2
        if marker & 0x20:
            entity = (entity + _I8(body, pos)[0]) & 0xFFFFFFFF
            pos += 1
        else:
            entity = _U32(body, pos)[0]
            pos += 4
        pos += length
        if pos > end:
            raise ValueError("paquet tronqué")
        yield time, packet_id, entity, length


def _game_packets(bodies):
    """Choisit la disposition des paquets qui découpe tous les blocs exactement ; None si aucune."""
    for extra_float in (False, True):
        try:
            return [p for body in bodies for p in packets(body, extra_float)]
        except (ValueError, IndexError, struct.error):
            continue
    return None


def _int(stats, key):
    try:
        return int(stats.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _match_counts(times, targets, base=None):
    """Types de paquets dont le nombre d'instants distincts par champion égale `targets` (10 valeurs consécutives).

    times : {type: {entité: {instants}}}. Renvoie [(type, première entité)].
    """
    found = []
    for packet_id, by_entity in sorted(times.items()):
        bases = [base] if base is not None else sorted({e - i for e in by_entity for i in range(len(targets))})
        for b in bases:
            if all(len(by_entity.get(b + i, ())) == n for i, n in enumerate(targets)):
                found.append((packet_id, b))
    return found


def _earliest(entity_times, matches, count):
    """Parmi plusieurs types candidats, le plus précoce : ex. passive de Sion, coup fatal puis mort définitive."""
    return min(matches, key=lambda m: sum(sum(entity_times[m[0]].get(m[1] + i, ())) for i in range(count)))


def find_events(entity_times, players_stats):
    """Retrouve morts et montées de niveau : (première entité des champions ou None, [événements]).

    Chaque événement : {"slot", "kind": "death" | "level_up", "time", "level", "packet_id"}.
    Rien n'est renvoyé si le compte ne tombe pas juste pour les dix joueurs.
    """
    deaths = [_int(s, "NUM_DEATHS") for s in players_stats]
    if len(players_stats) < 2 or len(set(deaths)) < 3:  # trop peu discriminant pour être fiable
        return None, []
    matches = _match_counts(entity_times, deaths)
    if not matches or len({b for _, b in matches}) != 1:
        return None, []
    packet_id, base = _earliest(entity_times, matches, len(deaths))
    events = [{"slot": i, "kind": "death", "time": t, "level": None, "packet_id": packet_id}
              for i in range(len(deaths)) for t in sorted(entity_times[packet_id].get(base + i, ()))]

    levels = [max(_int(s, "LEVEL") - 1, 0) for s in players_stats]
    level_matches = _match_counts(entity_times, levels, base) if sum(levels) >= 30 else []
    if level_matches:
        packet_id = _earliest(entity_times, level_matches, len(levels))[0]
        events += [{"slot": i, "kind": "level_up", "time": t, "level": n + 2, "packet_id": packet_id}
                   for i in range(len(levels)) for n, t in enumerate(sorted(entity_times[packet_id].get(base + i, ())))]
    return base, sorted(events, key=lambda e: (e["time"], e["slot"]))


def analyze(records, players_stats):
    """Statistiques de paquets et événements retrouvés.

    Renvoie {"decoded": bool, "entity_base", "events", "packets": [(flux, type, slot|None, nb, octets, début, fin)]}.
    """
    totals = defaultdict(lambda: [0, 0, None, None])  # (flux, type, entité champion ou None)
    entity_times = defaultdict(lambda: defaultdict(set))
    per_stream, decoded = {}, True
    for stream in (STREAM_GAME, STREAM_KEYFRAME):
        try:
            found = _game_packets([record_body(r) for r in records if r["stream"] == stream])
        except zstd.ZstdError as exc:
            raise RoflError("Replay endommagé : un bloc ne se décompresse pas.") from exc
        if found is None:
            decoded = decoded and stream != STREAM_GAME  # les images-clés ont souvent une autre disposition
            continue
        per_stream[stream] = found
    for time, packet_id, entity, _ in per_stream.get(STREAM_GAME, []):
        if ENTITY_MIN <= entity < ENTITY_MAX:
            entity_times[packet_id][entity].add(round(time, 2))

    base, events = find_events(entity_times, players_stats)
    champions = Counter() if base is None else {base + i: i for i in range(len(players_stats))}
    for stream, found in per_stream.items():
        for time, packet_id, entity, length in found:
            row = totals[(stream, packet_id, champions.get(entity))]
            row[0] += 1
            row[1] += length
            row[2] = time if row[2] is None else min(row[2], time)
            row[3] = time if row[3] is None else max(row[3], time)
    rows = [(*key, *value) for key, value in totals.items()]
    return {"decoded": decoded, "entity_base": base, "events": events, "packets": rows}
