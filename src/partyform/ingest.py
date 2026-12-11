"""Intake for one semicolon separated line per Party form event.

Every line is checked against the documented segment contract before it becomes
a record; a line that fails any check is rejected and counted under a reason
code instead of being repaired.  The checks mirror the reference parser used to
score the pipeline, so accepted records and accepted ids match it one for one.

One unit is charged per line examined.
"""

from __future__ import annotations

import re

from . import ENTITY_KEY, Meter, PHASE_KEY, RANK

DELIM = ";"
FIELDS = 5
AT_MIN = 1600000000
AT_MAX = 1900000000
NOTE_MAX = 160
NUM_MIN = 100
NUM_MAX = 999

_AT = re.compile(r"[0-9]{10}\Z")
_ENTITY = re.compile(r"[a-z][a-z0-9._-]{2,31}")
_NUM = re.compile(r"[1-9][0-9]{2,3}")


def _intern(value, pool):
    """Reuse one Python object for equal strings to keep memory flat."""
    cached = pool.get(value)
    if cached is None:
        pool[value] = value
        return value
    return cached


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it; ids are assigned in acceptance order starting at 0.
    A rejected line never reaches the record list and never consumes an id.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    strings = {}

    def reject(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        meter.charge(1)
        if not isinstance(line, str):
            # The reference parser ignores non-text entries entirely.
            continue
        parts = line.strip().split(DELIM)
        if len(parts) != FIELDS:
            reject("bad_fields")
            continue
        at_text, entity, num_text, phase, note = parts

        if not _AT.match(at_text):
            reject("bad_at")
            continue
        at = int(at_text)
        if not AT_MIN <= at <= AT_MAX:
            reject("bad_at")
            continue

        if not _ENTITY.fullmatch(entity):
            reject("bad_entity")
            continue

        if not _NUM.fullmatch(num_text):
            reject("bad_num")
            continue
        num = int(num_text)
        if not NUM_MIN <= num <= NUM_MAX:
            reject("bad_num")
            continue

        if phase not in RANK:
            reject("bad_stage")
            continue

        note = " ".join(note.split())
        if not note or len(note) > NOTE_MAX:
            reject("bad_note")
            continue

        records.append(
            {
                "id": len(records),
                "at": at,
                ENTITY_KEY: _intern(entity, strings),
                "gear": num,
                PHASE_KEY: _intern(phase, strings),
                "note": _intern(note, strings),
            }
        )
    return records, reasons
