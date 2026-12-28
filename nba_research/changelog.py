"""Diff observed values against currently open change-log rows.

A row stays open while its values are unchanged. A changed value closes the old row ('changed')
and opens a new one; a key that is no longer observed is closed ('removed') — but only inside the
scope that was fully observed this run, so a failed or partial fetch never reads as removals.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Hashable, Iterable

Key = tuple


@dataclass
class Diff:
    unchanged: list[tuple[int, Key]] = field(default_factory=list)   # (row id, key)
    inserts: list[Key] = field(default_factory=list)
    closes: list[tuple[int, str]] = field(default_factory=list)      # (row id, reason)


def _canon(v: Any) -> Any:
    # Compare 1.50 and 1.5 as equal; treat DB Decimals and parsed Decimals alike.
    if isinstance(v, Decimal):
        return v.normalize()
    if isinstance(v, float):
        return Decimal(str(v)).normalize()
    return v


def same_values(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(_canon(a[k]) == _canon(b[k]) for k in a)


def diff(open_rows: dict[Key, tuple[int, dict]], observed: dict[Key, dict],
         in_scope: Callable[[Key], bool] | None = None) -> Diff:
    """open_rows: key -> (row id, values) for rows with closed_at IS NULL.
    observed: key -> values from this run.
    in_scope: which open keys this run fully observed (defaults to all)."""
    d = Diff()
    for key, values in observed.items():
        current = open_rows.get(key)
        if current is None:
            d.inserts.append(key)
        elif same_values(current[1], values):
            d.unchanged.append((current[0], key))
        else:
            d.closes.append((current[0], "changed"))
            d.inserts.append(key)
    for key, (row_id, _) in open_rows.items():
        if key not in observed and (in_scope is None or in_scope(key)):
            d.closes.append((row_id, "removed"))
    return d


def scope_by_first(values: Iterable[Hashable]) -> Callable[[Key], bool]:
    """Scope helper: keys whose first element (e.g. game_id) is in `values`."""
    allowed = set(values)
    return lambda key: key[0] in allowed
