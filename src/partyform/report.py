"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: intake counters, request tallies, cache tallies and the largest gear seen.
Every value is derived from the pipeline state alone with no wall clock input,
so the same batch renders to identical text on every replay.
"""

from __future__ import annotations

import json

from . import VERSION


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    cache = state["cache"]
    cache_stats = cache.stats()
    records = state["records"]
    largest_gear = max((record["gear"] for record in records), default=0)
    return {
        "accepted": int(stats.get("accepted", 0)),
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": {
            code: stats["reject_reasons"][code]
            for code in sorted(stats.get("reject_reasons", {}))
        },
        "records": len(records),
        "keys": cache.keys(),
        "requests": int(stats.get("requests", 0)),
        "hits": int(stats.get("hits", 0)),
        "cache_hits": cache_stats["hits"],
        "cache_misses": cache_stats["misses"],
        "largest_gear": largest_gear,
        "version": VERSION,
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1)
