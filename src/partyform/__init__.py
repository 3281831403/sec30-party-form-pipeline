"""Party form ledger pipeline.

Stages exchange plain dicts, and the shapes below are the contract; they do not
move between versions:

    Record = {"id": int, "at": int, "party": str, "gear": int, "stage": str, "note": str}
    Hit    = {"id": int, "at": int, "party": str, "gear": int, "stage": str}
    Spec   = {"party": str, "min_stage": str, "since": int, "limit": int}

Stages run from forming through launched; a floor names one of them. A condition limit stops at 50.

Work is counted in abstract units: a stage charges for every item it examines.
A caller may hand in a meter; otherwise the stage charges a throw-away one, so
nothing depends on module level state and a replay costs the same every time.
"""

__all__ = ["Meter", "__version__"]

__version__ = "party-1"
VERSION = "party-1"

PHASES = ("forming", "filled", "queued", "launched")
RANK = {name: position for position, name in enumerate(PHASES)}
PHASE_KEY = "stage"
ENTITY_KEY = "party"
FLOOR_KEY = "min_stage"
LIMIT_MAX = 50
POSITIONAL = ("id", "at", "party", "gear", "stage")
NOTE_SUFFIX = " party ready"


class Meter:
    """Accumulates abstract work units."""

    __slots__ = ("ops",)

    def __init__(self):
        self.ops = 0

    def charge(self, units=1):
        units = int(units)
        if units > 0:
            self.ops += units

    def reset(self):
        self.ops = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Meter(ops=%d)" % self.ops
