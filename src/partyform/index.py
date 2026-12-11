"""Lookup structures over accepted records.

Records are filed into an entity posting list in acceptance order, and each
record keeps the numeric rank of its ladder name so a floor question never
compares strings.

Serialisation is a compact, deterministic payload.  Strings are interned into
small sorted tables (entities, ladder names, note words), every record is a
short array of integer indices, timestamps are delta encoded against their
predecessor and the constant note suffix is written once.  Nothing carries a
wall clock stamp, so two builds of the same batch export byte-identical
payloads and a deserialised index re-serialises to the exact bytes it came
from.

One unit is charged per record filed.
"""

from __future__ import annotations

import json

from . import ENTITY_KEY, NOTE_SUFFIX, PHASES, PHASE_KEY, RANK, Meter

_MAGIC = "PTY1"


def rank_of(name):
    """Numeric rank for a ladder name; unknown names sort with the lowest one."""
    return RANK.get(name, 0)


def _structure(records, postings):
    return {
        "records": records,
        "postings": postings,
        "ranks": [rank_of(record[PHASE_KEY]) for record in records],
    }


def build(records, meter=None):
    """Build the lookup structures; one unit is charged per record filed."""
    meter = meter if meter is not None else Meter()
    postings = {}
    for record in records:
        meter.charge(1)
        postings.setdefault(record[ENTITY_KEY], []).append(record["id"])
    return _structure(records, postings)


def _note_parts(note):
    if note.endswith(NOTE_SUFFIX):
        head = note[: -len(NOTE_SUFFIX)]
        return head.split(" ", 1)
    return note.split(" ", 2)[:2]


def serialize(index):
    """Write the lookup structures out as deterministic compact bytes."""
    records = index["records"]
    entities = sorted({record[ENTITY_KEY] for record in records})
    stages = sorted({record[PHASE_KEY] for record in records})
    words = sorted(
        {
            part
            for record in records
            for part in _note_parts(record["note"])
            if part
        }
    )
    entity_pos = {text: i for i, text in enumerate(entities)}
    stage_pos = {text: i for i, text in enumerate(stages)}
    word_pos = {text: i for i, text in enumerate(words)}

    encoded = []
    previous = 1700000000
    for record in records:
        first, second = _note_parts(record["note"])
        encoded.append(
            [
                record["at"] - previous,
                entity_pos[record[ENTITY_KEY]],
                record["gear"],
                stage_pos[record[PHASE_KEY]],
                word_pos[first],
                word_pos[second],
            ]
        )
        previous = record["at"]

    payload = {
        "m": _MAGIC,
        "e": entities,
        "g": stages,
        "w": words,
        "n": NOTE_SUFFIX,
        "r": encoded,
        "p": [
            [entity_pos[name], list(ids)]
            for name, ids in sorted(
                index["postings"].items(), key=lambda item: entity_pos[item[0]]
            )
        ],
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def deserialize(data):
    """Rebuild lookup structures from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    entities = payload["e"]
    stages = payload["g"]
    words = payload["w"]
    suffix = payload["n"]

    records = []
    at = 1700000000
    for identifier, row in enumerate(payload["r"]):
        delta, entity_pos, gear, stage_pos, first_pos, second_pos = row
        at += delta
        note = words[first_pos] + " " + words[second_pos] + suffix
        records.append(
            {
                "id": identifier,
                "at": at,
                ENTITY_KEY: entities[entity_pos],
                "gear": gear,
                PHASE_KEY: stages[stage_pos],
                "note": note,
            }
        )

    postings = {
        entities[entity_pos]: list(ids) for entity_pos, ids in payload["p"]
    }
    return _structure(records, postings)
