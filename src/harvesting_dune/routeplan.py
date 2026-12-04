"""Farm routes made from the item data: an item's containers grouped into sites, and its best sites.

The detector makes one for an item you search when the server's routes dataset has none for your map
(an auto route, so every item with fixed places can be farmed); scripts/build_map_runs.py writes the
same choice into the research runs, with sites named after the companion's map places. Every position
is the item data's own, never made up.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from .routes import SITE_CM, Route, Site, Stop

MAX_SITES = 6
KEEP_SHARE = 0.3  # a site worth at least this share of the item's best site
AUTO_PREFIX = "auto-"


def group_sites(points: Sequence[tuple[float, float, float]]) -> list[list[tuple[float, float, float]]]:
    """Containers linked by a chain of neighbours within SITE_CM (150 m) form one site."""
    parent = list(range(len(points)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    grid: dict[tuple[int, int], list[int]] = {}
    for i, (x, y, _) in enumerate(points):
        grid.setdefault((math.floor(x / SITE_CM), math.floor(y / SITE_CM)), []).append(i)
    for (gx, gy), members in grid.items():
        near = [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in grid.get((gx + dx, gy + dy), ())]
        for i in members:
            for j in near:
                if j > i and math.dist(points[i][:2], points[j][:2]) <= SITE_CM:
                    parent[root(i)] = root(j)
    groups: dict[int, list] = {}
    for i, p in enumerate(points):
        groups.setdefault(root(i), []).append(p)
    return list(groups.values())


def site_value(rows: Sequence[Sequence]) -> float:
    """The amount a visit is worth: chance x average quantity, summed over item-data rows
    (x, y, z, container, chance, min, max)."""
    return sum(r[4] * (r[5] + r[6]) / 2 for r in rows)


def best_sites(values: dict[int, float], centres: Sequence[tuple[float, float]]) -> list[int]:
    """The best sites, at most MAX_SITES and each worth KEEP_SHARE of the best one: best first, then
    nearest next from the site you just left."""
    best = sorted(values, key=lambda k: -values[k])
    kept = [k for k in best if values[k] >= KEEP_SHARE * values[best[0]]][:MAX_SITES]
    order = [kept.pop(0)]
    while kept:
        nxt = min(kept, key=lambda k: math.dist(centres[k], centres[order[-1]]))
        kept.remove(nxt)
        order.append(nxt)
    return order


def auto_route(iid: str, name: str, world: str, rows: Sequence[Sequence],
               site_names: Callable[[list[tuple[float, float]]], list[str]]) -> Route | None:
    """A route for one item through its best sites on this map, from its fixed item-data rows; None
    without any. `site_names` names the sites from their centres."""
    if not rows:
        return None
    sites = group_sites(sorted({(r[0], r[1], r[2]) for r in rows}))
    site_at = {p[:2]: k for k, s in enumerate(sites) for p in s}
    by_site: dict[int, list] = {}
    for r in rows:
        by_site.setdefault(site_at[(r[0], r[1])], []).append(r)
    centres = [(sum(p[0] for p in s) / len(s), sum(p[1] for p in s) / len(s)) for s in sites]
    order = best_sites({k: site_value(rs) for k, rs in by_site.items()}, centres)
    names = site_names([centres[k] for k in order])
    out = []
    for k, site_name in zip(order, names, strict=True):
        stops = {(round(r[0]), round(r[1])): Stop(r[0], r[1], r[2], "chest", r[3], None) for r in by_site[k]}
        z = sum(p[2] for p in sites[k]) / len(sites[k])
        out.append(Site(site_name, world, (*centres[k], z), None, tuple(stops.values()), False))
    return Route(AUTO_PREFIX + iid, f"{name} (auto route)", (iid,), tuple(out), None, "data only",
                 "auto: from the item data", ("gaming.tools item data",))
