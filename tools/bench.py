"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from partyform import Meter, index, pipeline  # noqa: E402

ENTITIES = ("party-ash", "party-birch", "party-cobalt", "party-dusk", "party-ember", "party-frost", "party-gale", "party-hollow")
VOCAB = ("tank", "healer", "dps", "tactics", "vent", "pull", "buff", "marker", "comms", "ready", "check", "swap", "route", "boss", "trash", "cooldown", "interrupt", "stance", "loot", "sigil", "ward", "drill", "post", "board")
PHASES = ("forming", "filled", "queued", "launched")
WEIGHTS = (0.3, 0.3, 0.25, 0.15)
RANK = {name: position for position, name in enumerate(PHASES)}
ENTITY_KEY = "party"
FLOOR_KEY = "min_stage"
PHASE_KEY = "stage"
DELIM = ";"
FIELDS = 5
AT_MIN = 1600000000
AT_MAX = 1900000000
NOTE_MAX = 160
NUM_MIN = 100
NUM_MAX = 999
HIT_KEYS = ('id', 'at', 'party', 'gear', 'stage')
SINCE_POINTS = (1600000000, 1650000000, 1700000000)

CORPUS = 340
BATCH_BAD = 17
QUERIES = 34
CAPACITY = 8

LARGE_CORPUS = 3400
LARGE_BAD = 170
LARGE_QUERIES = 340

ACC_MIN = 0.95
QUERY_OPS_MAX = 1599
QUERY_OPS_ONE_MAX = 1433
WARM_RATIO_MAX = 0.05
INDEX_BYTES_MAX = 16324
BUILD_OPS_MAX = 2482
LARGE_QUERY_OPS_MAX = 134084
LARGE_MEMORY_MAX = 2981248
ACCEPTED_EXPECT = 323
FIELD_COUNT = 11

_AT = re.compile(r"[0-9]{10}\Z")
_ENTITY = re.compile(r"[a-z][a-z0-9._-]{2,31}")
_NUM = re.compile(r"[1-9][0-9]{2,3}")


def row(at, entity, phase, num=412, note="party ready"):
    return "%d;%s;%d;%s;%s" % (at, entity, num, phase, note)


def bad_lines():
    """Ten lines that must not survive intake."""
    entity = ENTITIES[0]
    return [
        "not-a-record-line",
        "1700000000;%s;%d;%s" % (entity, 412, PHASES[0]),
        "170000000;%s;%d;%s;party ready" % (entity, 412, PHASES[0]),
        "1500000000;%s;%d;%s;party ready" % (entity, 412, PHASES[0]),
        "1700000000;%s;%d;%s;party ready" % (entity.upper(), 412, PHASES[0]),
        "1700000000;%s;0;%s;party ready" % (entity, PHASES[0]),
        "1700000000;%s;%d;frozen;party ready" % (entity, 412),
        "1700000000;%s;%d;%s;   " % (entity, 412, PHASES[0]),
        "1700000000;%s;%d;%s;" % (entity, 412, PHASES[0]) + "x" * (NOTE_MAX + 1),
        "1700000000;%s;%d;%s;party ready;extra" % (entity, 412, PHASES[0]),
    ]


def make_lines(seed, n):
    rng = random.Random(seed)
    at = 1700000000
    lines = []
    for _ in range(n):
        at += rng.randint(17, 57)
        phase = rng.choices(PHASES, weights=WEIGHTS)[0]
        entity = rng.choice(ENTITIES)
        num = rng.randint(NUM_MIN, NUM_MAX)
        note = "%s %s party ready" % (rng.choice(VOCAB), rng.choice(VOCAB))
        lines.append(row(at, entity, phase, num, note))
    return lines


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    pool = bad_lines()
    noisy = [pool[position % len(pool)] for position in range(bad)]
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    records = []
    for line in lines:
        if not isinstance(line, str):
            continue
        parts = line.strip().split(DELIM)
        if len(parts) != FIELDS:
            continue
        at_text, entity, num_text, phase, note = parts
        if not _AT.match(at_text):
            continue
        if not AT_MIN <= int(at_text) <= AT_MAX:
            continue
        if not _ENTITY.fullmatch(entity):
            continue
        if not _NUM.fullmatch(num_text):
            continue
        if int(num_text) < NUM_MIN or int(num_text) > NUM_MAX:
            continue
        if phase not in RANK:
            continue
        text = " ".join(note.split())
        if not text or len(text) > NOTE_MAX:
            continue
        records.append(
            {
                "id": len(records),
                "at": int(at_text),
                ENTITY_KEY: entity,
                "gear": int(num_text),
                PHASE_KEY: phase,
                "note": text,
            }
        )
    return records


def reference_hits(records, spec):
    floor = RANK[spec[FLOOR_KEY]]
    hits = [
        {name: record[name] for name in HIT_KEYS}
        for record in records
        if record[ENTITY_KEY] == spec[ENTITY_KEY]
        and RANK[record[PHASE_KEY]] >= floor
        and record["at"] >= spec["since"]
    ]
    hits.sort(key=lambda item: (-item["at"], item["id"]))
    return hits[: spec["limit"]]


def make_specs(seed, n, limit=5):
    rng = random.Random(seed)
    return [
        {
            ENTITY_KEY: rng.choice(ENTITIES),
            FLOOR_KEY: rng.choice(PHASES),
            "since": rng.choice(SINCE_POINTS),
            "limit": limit,
        }
        for _ in range(n)
    ]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def rows():
    out = []
    lines = batch_with_rejects(2100 + 41, CORPUS, BATCH_BAD)
    reference = parse_reference(lines)

    build_meter = Meter()
    state = pipeline.build(lines, capacity=CAPACITY, meter=build_meter)
    out.append(("ingest+build ops", build_meter.ops, "<=", BUILD_OPS_MAX))

    report = pipeline.summarize(state)
    out.append(("accepted count", report.get("accepted"), "==", ACCEPTED_EXPECT))
    out.append(("rejected count", report.get("rejected"), "==", BATCH_BAD))
    out.append(("summary fields", len(report), "==", FIELD_COUNT))

    try:
        data = index.serialize(state["index"])
        out.append(("serialized bytes", len(data), "<=", INDEX_BYTES_MAX))
    except Exception as exc:
        out.append(("serialized bytes", repr(exc)[:20], "<=", INDEX_BYTES_MAX))

    scores = []
    for spec in make_specs(2100 + 101, QUERIES):
        got = pipeline.search(state, spec).get("hits", [])
        scores.append(f1(got, reference_hits(reference, spec)))
    out.append(("mean f1", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))

    ops_lines = batch_with_rejects(2100 + 21, CORPUS, BATCH_BAD)
    state2 = pipeline.build(ops_lines, capacity=CAPACITY)
    for spec in make_specs(2100 + 31, QUERIES):
        pipeline.search(state2, spec)
    out.append(("query ops (%d)" % QUERIES, state2["meter"].ops, "<=", QUERY_OPS_MAX))

    state3 = pipeline.build(ops_lines, capacity=CAPACITY)
    for spec in make_specs(2100 + 32, QUERIES, limit=1):
        pipeline.search(state3, spec)
    out.append(("query ops (limit 1)", state3["meter"].ops, "<=", QUERY_OPS_ONE_MAX))

    large_lines = batch_with_rejects(2100 + 71, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large_state = pipeline.build(large_lines, capacity=CAPACITY)
    large_specs = make_specs(2100 + 201, LARGE_QUERIES)
    large_scores = [
        f1(pipeline.search(large_state, spec).get("hits", []),
           reference_hits(large_reference, spec))
        for spec in large_specs
    ]
    out.append(("10x mean f1", round(sum(large_scores) / len(large_scores), 4), ">=", ACC_MIN))
    out.append(("10x query ops", large_state["meter"].ops, "<=", LARGE_QUERY_OPS_MAX))

    memory_lines = batch_with_rejects(2100 + 72, LARGE_CORPUS, LARGE_BAD)
    memory_specs = make_specs(2100 + 202, LARGE_QUERIES)
    gc.collect()
    tracemalloc.start()
    try:
        memory_state = pipeline.build(memory_lines, capacity=CAPACITY)
        for spec in memory_specs[:100]:
            pipeline.search(memory_state, spec)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    out.append(("10x peak memory", peak, "<=", LARGE_MEMORY_MAX))

    state4 = pipeline.build(lines, capacity=CAPACITY)
    warm_specs = [
        {
            ENTITY_KEY: ENTITIES[position % 3],
            FLOOR_KEY: PHASES[position % len(PHASES)],
            "since": 1700000000,
            "limit": 5,
        }
        for position in range(8)
    ]
    before = state4["meter"].ops
    first = [pipeline.search(state4, spec).get("hits", []) for spec in warm_specs]
    first_cost = state4["meter"].ops - before
    before = state4["meter"].ops
    second = [pipeline.search(state4, spec).get("hits", []) for spec in warm_specs]
    second_cost = state4["meter"].ops - before
    ratio = 1.0 if not first_cost else second_cost / first_cost
    out.append(("warm/cold ops ratio", round(ratio, 3), "<=", WARM_RATIO_MAX))
    warm_wrong = sum(
        1
        for spec, hits in zip(warm_specs, second)
        if f1(hits, reference_hits(reference, spec)) < 1.0
    )
    out.append(("warm answers wrong", warm_wrong, "==", 0))

    cold = pipeline.build(lines, capacity=CAPACITY)
    mismatches = 0
    for spec in make_specs(2100 + 105, 12):
        want = reference_hits(reference, spec)
        a = pipeline.search(cold, spec).get("hits", [])
        b = pipeline.search(cold, spec).get("hits", [])
        if a != b or f1(a, want) < 1.0:
            mismatches += 1
    out.append(("consistency mismatches", mismatches, "==", 0))

    malformed_state = pipeline.build(bad_lines())
    bad_report = pipeline.summarize(malformed_state)
    out.append(("malformed rejected", bad_report.get("rejected"), "==", len(bad_lines())))

    probe = pipeline.build(make_lines(2100 + 22, 60), capacity=CAPACITY)
    snapshot = (pipeline.text(probe), index.serialize(probe["index"]))
    invalid = [
        {ENTITY_KEY: ENTITIES[0].upper(), FLOOR_KEY: PHASES[0], "since": 1600000000, "limit": 5},
        {ENTITY_KEY: ENTITIES[0], FLOOR_KEY: "fatal", "since": 1600000000, "limit": 5},
        {ENTITY_KEY: ENTITIES[0], FLOOR_KEY: PHASES[0], "since": 1600000000, "limit": 0},
        {ENTITY_KEY: ENTITIES[0], FLOOR_KEY: PHASES[0], "since": 1600000000, "limit": 51},
        {ENTITY_KEY: ENTITIES[0], FLOOR_KEY: PHASES[0], "since": 1600000000, "limit": True},
        {ENTITY_KEY: ENTITIES[0], FLOOR_KEY: PHASES[0], "since": 1600000000, "limit": "5"},
        {ENTITY_KEY: "", FLOOR_KEY: PHASES[0], "since": 1600000000, "limit": 5},
        {ENTITY_KEY: 7, FLOOR_KEY: PHASES[0], "since": 1600000000, "limit": 5},
        {ENTITY_KEY: ENTITIES[0], FLOOR_KEY: PHASES[0], "since": "1600000000", "limit": 5},
        {ENTITY_KEY: ENTITIES[0], FLOOR_KEY: PHASES[0], "limit": 5},
        {ENTITY_KEY: ENTITIES[0], FLOOR_KEY: PHASES[0], "since": 1600000000, "limit": 5, "extra": 1},
        "not a condition",
    ]
    leaked = 0
    for spec in invalid:
        try:
            answer = pipeline.search(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("bad requests accepted", leaked, "==", 0))
    moved = 0
    try:
        if (pipeline.text(probe), index.serialize(probe["index"])) != snapshot:
            moved = 1
    except Exception:
        moved = 1
    out.append(("rejected state untouched", moved, "==", 0))

    one = pipeline.build(make_lines(2100 + 23, 200), capacity=CAPACITY)
    two = pipeline.build(make_lines(2100 + 23, 200), capacity=CAPACITY)
    same_bytes = index.serialize(one["index"]) == index.serialize(two["index"])
    out.append(("identical bytes", 1 if same_bytes else 0, "==", 1))
    same_text = pipeline.text(one) == pipeline.text(two)
    out.append(("identical summary", 1 if same_text else 0, "==", 1))
    return out


def main():
    print("%-24s %14s %5s %-12s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the initial build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        print(
            "%-24s %14s %5s %-12s %s"
            % (name, value, "", op + " " + str(limit), "PASS" if ok else "FAIL")
        )
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
