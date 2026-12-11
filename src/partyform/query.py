"""Condition checks and hit assembly.

A condition carries an entity, a ladder floor, a starting timestamp and a
limit.  Every field is type- and range-checked up front; an invalid condition is
refused as a whole and never touches the cache, the counters or the meter.

Assembly reads only the entity's posting list instead of walking every record.
Candidates are ranked, the ladder floor is applied *before* the limit so the
cut never drops rows that belong in the answer, and the survivors are ordered
newest first with the id as a tie breaker.
"""

from __future__ import annotations

import re

from . import (
    ENTITY_KEY,
    FLOOR_KEY,
    LIMIT_MAX,
    PHASES,
    POSITIONAL,
    RANK,
    Meter,
)

_ENTITY = re.compile(r"[a-z][a-z0-9._-]{2,31}")
_ALLOWED = frozenset((ENTITY_KEY, FLOOR_KEY, "since", "limit"))


def validate(spec):
    """Return ``(ok, reason)`` for a condition."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != _ALLOWED:
        return False, "bad_fields"

    entity = spec[ENTITY_KEY]
    if not isinstance(entity, str) or not _ENTITY.fullmatch(entity):
        return False, "bad_entity"

    if spec[FLOOR_KEY] not in RANK:
        return False, "bad_floor"

    since = spec["since"]
    if isinstance(since, bool) or not isinstance(since, int):
        return False, "bad_since"

    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= LIMIT_MAX:
        return False, "bad_limit"

    return True, ""


def _hit(record):
    return {name: record[name] for name in POSITIONAL}


def run(index, cache, spec, meter=None):
    """Assemble the hits for an already validated condition."""
    meter = meter if meter is not None else Meter()
    entity = spec[ENTITY_KEY]
    floor_rank = RANK[spec[FLOOR_KEY]]
    since = spec["since"]
    limit = spec["limit"]

    key = (entity, floor_rank, since, limit)
    cached = cache.get(key)
    if cached is not None:
        # A copy keeps caller edits out of the resident answer.
        return [dict(hit) for hit in cached]

    records = index["records"]
    ranks = index["ranks"]
    chosen = []
    for identifier in index["postings"].get(entity, ()):
        meter.charge(1)
        record = records[identifier]
        if record["at"] < since or ranks[identifier] < floor_rank:
            continue
        chosen.append(_hit(record))

    chosen.sort(key=lambda hit: (-hit["at"], hit["id"]))
    hits = chosen[:limit]
    cache.put(key, hits)
    return [dict(hit) for hit in hits]
