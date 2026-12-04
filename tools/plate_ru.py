# -*- coding: utf-8 -*-
"""
ANPR post-processing for the Russian plate format (GOST R 50577).

OCR (fast-alpr) emits Latin letters with per-character jitter: digit lookalikes
appear in letter positions (8 instead of B, 0 instead of O, 1 instead of T) and
the other way around. Two steps:
  1) coerce() — fit the raw string to a Russian template, repairing only
                unambiguous substitutions; if it does not fit, return None
                (the DB keeps the raw string);
  2) vote()   — from the frames of one passage, build ONE plate by
                confidence-weighted per-character voting.

Safety principle: it is worse to silently turn junk into a plausible plate
than to leave a rare format un-normalized. Therefore:
  - symbol substitutions are only the pairs commonly produced by this OCR;
  - the region code must be a real issued series;
  - the vote result must itself pass coerce() (no "franken-plates");
  - a single unrepaired frame is not enough to accept a repaired reading.
The raw OCR string is ALWAYS stored — a rare format (moto, diplomatic,
military, transit) is not discarded, it is just not normalized.
"""
from collections import defaultdict

LETTERS = "ABEKMHOPCTYX"   # 12 GOST letters (Cyrillic = Latin lookalikes)
DIGITS = "0123456789"
SEPARATORS = " -_."        # separators OCR sometimes inserts

# OCR substitutions. The list is intentionally short: only unambiguous pairs.
# Adding a pair without evidence turns junk into a plausible plate.
TO_LETTER = {"0": "O", "8": "B", "1": "T", "4": "A"}
TO_DIGIT = {"O": "0", "B": "8", "I": "1", "Z": "2", "S": "5"}

# L=letter, D=digit; the tail is the region code (2 or 3 digits).
TEMPLATES = (
    ("LDDDLL", "частный"),    # A000AA77
    ("LLDDD", "такси"),        # AA00077
    ("LLDDDD", "прицеп"),    # AB000077
)
REGION_LENS = (2, 3)


# Three-digit region codes — a closed list of series issued by the traffic police.
# A "first digit is 1/7/9" rule is too wide: OCR may append an extra digit,
# and junk would pass as a valid three-digit region (e.g. synthetic
# K000AA759 or C000AA998, whose 759/998 series were never issued).
REGIONS3 = {
    "102", "113", "116", "118", "121", "122", "123", "124", "125", "126", "134", "136",
    "138", "142", "147", "150", "152", "154", "156", "159", "161", "163", "164", "173",
    "174", "177", "178", "186", "190", "193", "196", "197", "198", "199",
    "702", "716", "750", "761", "763", "774", "777", "790", "797", "799", "977",
    # 778 is an issued three-digit series (alongside the two-digit series 78).
    "778",
}


def valid_region(code):
    """A real Russian region code: 01-99, or a three-digit issued series."""
    if len(code) == 2:
        return code != "00"
    return code in REGIONS3


def normalize(raw):
    """Raw OCR -> A-Z0-9 string, or None if there are foreign characters."""
    if not raw:
        return None
    out = []
    for ch in str(raw).upper():
        if ch in SEPARATORS:
            continue
        if ch.isalnum() and ch.isascii():
            out.append(ch)
        else:
            return None          # do not silently drop junk — this is not a plate
    return "".join(out)


def _fit(raw, body, region_len):
    """Fit body+region. -> (plate, repair_count) or None."""
    if len(raw) != len(body) + region_len:
        return None
    out, repairs = [], 0
    for ch, kind in zip(raw, body + "D" * region_len):
        if kind == "L":
            if ch in LETTERS:
                out.append(ch)
            elif ch in TO_LETTER:
                out.append(TO_LETTER[ch])
                repairs += 1
            else:
                return None
        else:
            if ch in DIGITS:
                out.append(ch)
            elif ch in TO_DIGIT:
                out.append(TO_DIGIT[ch])
                repairs += 1
            else:
                return None
    plate = "".join(out)
    if not valid_region(plate[len(body):]):
        return None
    return plate, repairs


def coerce(raw):
    """-> (plate, kind, repair_count) or None. Kind keeps different templates
    of the same length (private/taxi/trailer) from being voted together."""
    raw = normalize(raw)
    if not raw:
        return None
    best = None
    for body, kind in TEMPLATES:
        for rlen in REGION_LENS:
            fit = _fit(raw, body, rlen)
            # fewer repairs is better; ties keep the first template
            if fit and (best is None or fit[1] < best[2]):
                best = (fit[0], kind, fit[1])
    return best


def _conf_ok(conf):
    try:
        conf = float(conf)
    except (TypeError, ValueError):
        return None
    if conf != conf or conf in (float("inf"), float("-inf")) or not 0.0 <= conf <= 1.0:
        return None
    return conf


def vote(detections, min_frames=2, min_margin=0.0):
    """
    detections: [(OCR string, confidence), ...] — frames of ONE passage.
    -> dict(plate, conf, frames, repairs, margin) or None.

    Vote inside one hypothesis (template kind + length): 8 characters can be
    either a private plate with a two-digit region or a trailer — do not mix.
    The result must itself pass coerce(), or it is a assembled franken-plate.
    """
    groups = defaultdict(list)
    for raw, conf in detections:
        conf = _conf_ok(conf)
        if conf is None:
            continue
        got = coerce(raw)
        if not got:
            continue
        plate, kind, repairs = got
        # a frame that needed repair weighs less than an untouched one
        groups[(kind, len(plate))].append((plate, conf * (0.6 ** repairs), repairs))
    if not groups:
        return None

    # heaviest hypothesis; ties are broken deterministically by the key
    key = max(groups, key=lambda k: (sum(w for _, w, _ in groups[k]), k))
    cands = groups[key]

    chars, margins = [], []
    for i in range(key[1]):
        score = defaultdict(float)
        for plate, w, _ in cands:
            score[plate[i]] += w
        ranked = sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))  # ties -> alphabet
        chars.append(ranked[0][0])
        margins.append(ranked[0][1] - (ranked[1][1] if len(ranked) > 1 else 0.0))
    voted = "".join(chars)

    if not coerce(voted):
        return None
    clean = [c for c in cands if c[2] == 0]
    # a single frame is accepted only if it was read with no symbol repair
    if len(cands) < min_frames and not clean:
        return None
    total = sum(w for _, w, _ in cands)
    if total and min(margins) / total < min_margin:
        return None
    return {
        "plate": voted,
        "kind": key[0],
        "conf": sum(_conf_ok(c) or 0 for c in [d[1] for d in detections if _conf_ok(d[1])]) / max(
            len([d for d in detections if _conf_ok(d[1])]), 1),
        "frames": len(cands),
        "repairs": min(c[2] for c in cands),
        "margin": min(margins) / total if total else 0.0,
    }


def remember_frame(by_raw, raw, conf, frame, slots=4):
    """
    Keep the best frame SEPARATELY for each raw string, so an out-of-format
    row is stored with a snapshot of that same vehicle, not of a random spike.
    by_raw: string -> [frame count, max conf, frame]; mutated in place.
    The first sighting of a string does not keep a frame (most singletons are
    junk). The slots limit applies only to FRAMES — counters stay for all keys.
    """
    key = normalize(raw)
    if not key:
        return
    slot = by_raw.get(key)
    if slot is None:
        by_raw[key] = [1, conf, None]
        return
    slot[0] += 1
    if frame is not None and (slot[2] is None or conf > slot[1]):
        slot[2] = frame          # an empty frame must not overwrite a good one
    slot[1] = max(slot[1], conf)
    withframe = [k for k, v in by_raw.items() if v[2] is not None]
    if len(withframe) > slots:
        # drop the frame of the rarest string; a winner is not affected —
        # it has the most matches and will get its frame back on the next sighting
        by_raw[min(withframe, key=lambda k: by_raw[k][0])][2] = None


def pick_unformatted(detections, min_frames=5, min_conf=0.75):
    """
    The passage did not fit the Russian format (vote returned None) — should
    the raw string be stored, and which one? Rare formats must not be lost,
    but a short random flare produces junk like `___0`, `000000`, `XXXX00`
    (1-4 frames, conf ~0.55). Take not the most confident frame, but the
    string that collected the most AGREEING frames: one spike at conf 0.95
    must not override five identical reads.
    -> (string, max confidence) or None.
    """
    groups = {}
    for raw, conf in detections:
        key = normalize(raw)
        if not key:                      # junk / non-ASCII: normalize is None —
            continue                     # do not lump those frames into one "string"
        got = groups.setdefault(key, [])
        got.append(conf)
    if not groups:
        return None
    plate, confs = max(groups.items(), key=lambda kv: (len(kv[1]), max(kv[1])))
    if len(confs) < min_frames or max(confs) < min_conf:
        return None
    return plate, max(confs)


def group_passages(rows, gap_sec=3.0):
    """rows: [(ts_epoch, raw, conf), ...] of one camera -> list of passages."""
    passages, cur, last = [], [], None
    for ts, raw, conf in sorted(rows):
        if last is not None and ts - last > gap_sec:
            passages.append(cur)
            cur = []
        cur.append((raw, conf))
        last = ts
    if cur:
        passages.append(cur)
    return passages


def _demo():
    # Synthetic examples only (A000AA77 and obvious variants). Not from a live camera.
    assert coerce("A000A177") == ("A000AT77", "частный", 1)   # 1 -> T
    assert coerce("A000AZ77") is None        # Z in a letter position is not a RU plate
    assert coerce("6000AA77") is None        # 6 in a letter position
    assert coerce("A000") is None            # truncated
    assert coerce("K000AA77") == ("K000AA77", "частный", 0)
    assert coerce("X000AA123")[0] == "X000AA123"   # issued three-digit region
    assert coerce("K000AA759") is None             # 759 was never issued — do not stretch junk
    assert coerce("C000AA998") is None             # 998 was never issued
    assert coerce("A000AA778")[0] == "A000AA778"   # 778 is an issued three-digit series
    # Cost of listing 778: an extra trailing 7 on region 78 is also valid.
    # There is no local way to tell them apart; voting across frames does that.
    assert coerce("A000AA778")[0] == "A000AA778"
    assert coerce("A000AA78")[0] == "A000AA78"
    assert coerce("AB0000 77")[0] == "AB000077"    # trailer, separator allowed

    # A foreign character or a non-issued region is not a plate.
    assert coerce("A!000AA77") is None
    assert coerce("A000AA00") is None
    assert coerce("A000AA318") is None       # 318 was never issued
    assert coerce("A000AА77") is None        # Cyrillic A from OCR is not accepted

    one_pass = [("A000AZ77", 0.63), ("A000A177", 0.67), ("A000A178", 0.67),
                ("A000AV7", 0.82), ("A000AT77", 0.66), ("A000AT78", 0.64)]
    v = vote(one_pass)
    assert v["plate"] == "A000AT77", v
    assert v["frames"] == 4, v                # AZ77 and AV7 dropped before the vote

    assert vote([("6447KK", 0.72), ("C447", 0.79)]) is None
    assert vote([("A000A177", 0.67)]) is None            # one repaired frame — do not trust
    assert vote([("A000AT77", 0.67)])["plate"] == "A000AT77"   # one clean frame — trust
    assert vote([("A000AT77", None), ("A000AT77", 2.5)]) is None  # bad confidence
    # Short-passage threshold: synthetic junk is dropped, long agreeing
    # reads of a rare format are kept.
    assert pick_unformatted([("000000", 0.59)]) is None                  # 1 frame
    assert pick_unformatted([("___0", 0.66)] * 2) is None                # 2 frames
    assert pick_unformatted([("XXXX00", 0.56)] * 4) is None              # 4 frames
    stable = [("M000AA", 0.91)] + [("M000AA", 0.8)] * 6
    assert pick_unformatted(stable) == ("M000AA", 0.91)                  # 7 agreeing frames
    assert pick_unformatted([("M000AA", 0.60)] * 9) is None              # many frames, weak read
    # 9 frames, but the same string was read only 3 times — jitter, not a plate
    jitter = [("M000AA", 0.91)] * 3 + [("M00OAA", 0.9)] * 3 + [("M000AW", 0.9)] * 3
    assert pick_unformatted(jitter) is None
    # a max-confidence spike must not override five agreeing frames
    outlier = [("M000AA", 0.80)] * 5 + [("ZZZZZZ", 0.99)]
    assert pick_unformatted(outlier) == ("M000AA", 0.80)
    # mixed junk is not "the same string": normalize is None, frames are not grouped
    assert pick_unformatted([("@@@", 0.9), ("!!!", 0.9), ("???", 0.9),
                             ("###", 0.9), ("%%%", 0.9)]) is None
    assert pick_unformatted([(None, 0.9)] * 6) is None

    # Junk B/C/D/E first (B has conf .99), then five real A frames.
    # The winner must be stored WITH ITS OWN frame, not with the spike's frame.
    seq = ([("BBBBBB", 0.99)] * 2 + [("CCCCCC", 0.9)] * 3 + [("DDDDDD", 0.9)] * 4
           + [("EEEEEE", 0.9)] * 2 + [("AAAAAA", 0.80)] * 5)
    slots = {}
    for i, (r, c) in enumerate(seq):
        remember_frame(slots, r, c, "frame-%s-%d" % (r, i), 4)
    win = pick_unformatted(seq)
    assert win == ("AAAAAA", 0.80), win
    assert slots["AAAAAA"][2].startswith("frame-AAAAAA"), slots["AAAAAA"]
    assert sum(1 for v in slots.values() if v[2] is not None) <= 4

    print("plate_ru: OK")


if __name__ == "__main__":
    _demo()
