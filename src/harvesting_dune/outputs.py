"""Companion-facing output (a mixin of app.Detector; it shares the detector's state).

Contract with bridge.js (`__dd.set(page_state())`):
    dest: {hasDestination, x, y, z, title, detail} | None   -> the companion's destination marker
    route: {mapId, stops: [{x, y, z, houseName}]} | None      -> the main (cyan) line
    alternatives: [{x, y, size, kind, color, weight}]        -> thin extra lines (their colour is the depth hue when an area is in a cave or up a cliff);
                                                              kind "peer" / "member" draw a ring only (ring in cm, default 4000), never pulsed;
                                                              kind "depth": a ring in the depth hue around the main target;
                                                              farm route: "route-stop" rings carry `num` (drawn inside), "route-done" rings are dim
    stale: [row key]                                          -> scan rows the page must drop
    extraActors: [actor]                                      -> overlay markers we add
    objects: [{id, kind, x, y, z, body, mine, by}]            -> guild objects for this map (objects.py); bridge.js draws known kinds only;
                                                              no ages: a ticking value would make every push differ and redraw
    problem: {id, text} | None                                -> notice in the map window after an error
`badge()` is the one-line minimap text; `picker()` feeds the map window's picker.
With the gate closed (gate.py) every key is empty and the badge is None: the detector draws nothing.
"""

from __future__ import annotations

import colorsys
import math
import statistics
import time

from . import logsetup
from .areas import AREA_RADIUS_CM, PATCH_CM, Area
from .catalog import NEVER_TARGET
from .ranking import ALT_LIMIT, ROUTED_AREAS
from .store import REMEMBER_SPICE_S, Status
from .terrain import VEHICLES
from .vehicle import VEHICLE_CHOICES
from .zones import is_pvp

# secondary lines: thinner and fainter than the companion's main route line (cyan, weight 4)
FRESH_STYLE = {"color": "rgba(255,70,200,0.85)", "weight": 2.5}  # fresh blows: magenta
HARVESTED_ALPHA = 0.25  # fields someone is emptying: much fainter
ALT_STYLE = {
    "large": {"color": "rgba(89,221,255,0.45)", "weight": 2},
    "medium": {"color": "rgba(255,176,59,0.60)", "weight": 2},
    "small": {"color": "rgba(255,255,255,0.35)", "weight": 1.5},
}
FRESH_BLOW_S = 20 * 60  # a blow is "fresh" (distinct line colour) for 20 minutes
EVENT_SHOW_S = 90.0
PROBLEM_SHOW_S = 30 * 60.0  # the map window's notice about an error, for this long after it
# Chance finds (unique gear, schematics) are search areas, not a route: a pulsing gold ring around each
# likely place, its radius growing with the chance there (40 m, up to 200 m at 25 % or more), and one
# dashed bearing line to the most likely place (the minimap is zoomed far in: the line gives direction).
CHANCE_RING_CM = (4_000.0, 16_000.0)
SHIP_RING_CM = 6_000.0
SHIP_STYLE = {"color": "rgba(255,80,80,0.95)", "weight": 3}
CHANCE_STYLE = ({"color": "rgba(255,209,102,0.95)", "weight": 3}, {"color": "rgba(255,209,102,0.55)", "weight": 2})


def depth_color(depth_m: float | None, alpha: float) -> str | None:
    """The hue for an area this far below (negative) or above the ground; None near the ground or unknown."""
    if depth_m is None or abs(depth_m) < DEPTH_HUE_M[0]:
        return None
    start, end = DEPTH_HUES[0] if depth_m < 0 else DEPTH_HUES[1]
    t = min((abs(depth_m) - DEPTH_HUE_M[0]) / (DEPTH_HUE_M[1] - DEPTH_HUE_M[0]), 1.0)
    r, g, b = colorsys.hls_to_rgb((start + (end - start) * t) / 360, 0.6, 0.9)
    return f"rgba({round(r * 255)},{round(g * 255)},{round(b * 255)},{alpha})"


def pct(p: float) -> str:
    return f"{p * 100:.1f}%" if p < 0.1 else f"{round(p * 100)}%"
NOTICE_S = 60.0
LEVEL_M = 10  # a target this far above or below you is in a cave or up a cliff: the badge says so
LEVEL_NEAR_M = 500  # ...said only this close: from farther away your own height says nothing about the target's
# Depth hue: an area whose nodes sit this far below (or above) the ground around it is coloured, strongest from
# the second value on. 20 m: a surface patch in a dip sits 14 m under the 1 km median (live, Polar Sink).
DEPTH_HUE_M = (20, 80)
DEPTH_HUES = ((200.0, 275.0), (45.0, 10.0))  # below: blue -> violet; above: amber -> red-orange
DEPTH_RING_CM = 6_000.0
DEPTH_RING_WEIGHT = 3
SHORT_NAMES = {"spice_large": "Spice L", "spice_medium": "Spice M", "spice": "Spice", "cages": "Cages R+UR",
               "cages_ultra": "Ultra-rare cages", "wrecks": "Vehicle wrecks", "downed_ships": "Downed ships",
               "shipwrecks": "Shipwrecks"}
PLACE_NAMES = {"downed_ships": "downed ship", "shipwrecks": "shipwreck", "wrecks": "wreck"}


class OutputsMixin:
    def top(self, n: int = 3) -> list[Area]:
        return [a for a in self.areas if a.feasible][:n]

    def route_stops(self) -> int:
        return ALT_LIMIT + 1 if self.resource.tour else 1

    def fresh_blow(self, key: str) -> dict | None:
        b = self.blows.get(key)
        return b if b and self.clock - b["t"] <= FRESH_BLOW_S else None

    def recent_event(self, now: float, markers: set[str] | None = None) -> str | None:
        """The newest event still shown; with `markers`, the newest about one of those (lower-case) marker types."""
        while self.events and now - self.events[0][0] > EVENT_SHOW_S:
            self.events.popleft()
        return next((e[1] for e in reversed(self.events) if markers is None or (e[2] or "").lower() in markers), None)

    def remembered_spice(self, now: float, limit: int = 100) -> list[dict]:
        """Active fields seen earlier that are now out of load range: kept on the map for a while."""
        out = []
        for t in self.store.items.values():
            a = t.actor
            if not a.is_spice_field or t.status is not Status.OUT_OF_RANGE or t.last_live is None:
                continue
            if now - t.last_live > REMEMBER_SPICE_S:
                continue
            out.append({
                "id": f"dd-mem-{a.key}", "actorType": a.actor_type, "markerType": a.marker_type,
                "spriteKey": a.sprite_key, "resourceItemId": a.resource_item_id,
                "x": a.x, "y": a.y, "z": a.z, "fillRate": a.fill_rate, "spawned": True, "reportable": False,
            })
        pose = self.store.pose
        if pose is not None and len(out) > limit:
            out.sort(key=lambda d: pose.dist2d(d["x"], d["y"]))
            out = out[:limit]
        return out

    def describe(self, a: Area) -> str:
        mins = max(1, round((a.trip_s or 0) / 60))
        if self.resource_key.startswith("spice"):
            fills = [n.fill for n in a.nodes if n.fill is not None]
            fill = f", {round(100 * max(fills))}% full" if fills else ""
            what = f"{len(a.nodes)} field{'s' if len(a.nodes) > 1 else ''}{fill} · ~{round(a.expected):,} sand"
        elif self.resource.chance:
            n = len(a.nodes)
            what = f"{n} place{'s' if n > 1 else ''} · {pct(a.find_chance())} chance to find one"
        elif self.items.is_item(self.resource_key):
            n = len(a.nodes)
            what = f"{n} source{'s' if n > 1 else ''} ({a.live_nodes} live) · ~{a.expected:.1f} expected"
        elif self.resource_key in PLACE_NAMES:
            n, place = len(a.nodes), PLACE_NAMES[self.resource_key]
            what = f"{n} {place}{'s' if n > 1 else ''}" + (f" ({a.live_nodes} in view)" if a.live_nodes else "")
        else:
            what = f"{len(a.nodes)} node{'s' if len(a.nodes) > 1 else ''} ({a.live_nodes} live)"
            if a.patch_nodes > len(a.nodes):
                what += f", {a.patch_nodes} in the patch"
        zone = self.zone_of(a.y)
        if zone:
            zone = f" · {zone}" + (f" x{a.yield_mult:g}" if a.yield_mult != 1 else "")
        extra = f" · {'; '.join(a.reasons)}" if a.reasons else ""
        return f"{what} · ~{mins} min round trip{zone or ''}{extra}"

    def page_state(self) -> dict:
        if not self.gate_open():
            return {"dest": None, "route": None, "alternatives": [], "stale": [], "extraActors": [], "problem": None,
                    "objects": []}
        self.peer_expire(self.clock)
        scan_stale = list(self.scan.stale)
        state = {
            "dest": None,
            "route": None,
            "stale": scan_stale + sorted(self.peer_stale_keys() - set(scan_stale)),
            "extraActors": self.scan.overlay_actors(self.store.pose, limit=100 if self.lean else 200)
            + self.remembered_spice(self.clock, limit=50 if self.lean else 100)
            + self.ships.overlay(self.clock),
            "problem": self.problem_notice(),
        }
        if self.farm is not None:  # a farm route is its own target; the ranking underneath is untouched
            self.farm_targets(state)
        else:
            self._targets(state)
        state["alternatives"] = state.get("alternatives", []) + self.peer_marks() + self.ship_marks()  # rings, never ranked
        state["objects"] = self.object_marks()
        return state

    def _targets(self, state: dict) -> None:
        """Fill in the destination, the main line and the ranked alternatives."""
        top = self.top(self.route_stops()) if self.enabled else []
        lines = self.enabled and self.lines_active and self.lines_here()
        if not top:
            # no main target (e.g. no active large field known): still point at the good alternatives
            state["alternatives"] = self.alternatives(None) if lines else []
            return
        best = top[0]
        bx, by, bz = self.aim(best)
        state["dest"] = {
            "hasDestination": True,
            "x": bx, "y": by, "z": bz,
            "title": self._dest_title(best),
            "detail": self.describe(best),
        }
        # the main line from you to the best target: the minimap is zoomed far in and has no edge
        # arrow for an off-screen destination, so the line is the direction cue
        if lines:
            if self.resource.chance:  # a matter of luck: search areas, never a route that looks certain
                state["alternatives"] = self.chance_marks()
                return
            # scattered single places: one route through the nearest stops in visiting order
            stops = top if self.resource.tour else [best]
            state["route"] = {
                "mapId": self.scan.map_id or (self.store.world[0] if self.store.world else None),
                "stops": [dict(zip(("x", "y", "z"), self.aim(a), strict=True), houseName=f"{self.resource.name} · {self.describe(a)}")
                          for a in stops],
            }
            state["alternatives"] = ([] if self.resource.tour else self.alternatives(best)) + self.depth_marks(best)

    def depth_m(self, area: Area) -> float | None:
        """How far the area's nodes sit below (negative) or above the typical ground within ~1 km, in metres:
        known wherever you stand, unlike your own height. None while that ground is unknown; spice fields lie
        on the sand."""
        if self.resource.harvest == "drive_over":
            return None
        ground = self.grid.ground_below(area.x, area.y)
        if ground is None:
            return None
        return round((statistics.median(n.z for n in area.nodes) - ground) / 100)

    def depth_marks(self, best: Area) -> list[dict]:
        """A ring in the depth hue around the main target when it is in a cave or up a cliff."""
        color = depth_color(self.depth_m(best), 0.9)
        if color is None:
            return []
        x, y, _ = self.aim(best)
        return [{"x": x, "y": y, "size": None, "kind": "depth", "ring": DEPTH_RING_CM, "color": color,
                 "weight": DEPTH_RING_WEIGHT}]

    def aim(self, area: Area) -> tuple[float, float, float]:
        """The point the marker and the lines lead to for an area: one of its own nodes, never the area's centre.
        An area spans about 500 m and its centre is a weighted mean, often bare ground between the rocks (live
        2026-11-13: granite in Hagga Basin, 66 to 142 m from the nearest rock). Spice: the most valuable field.
        Nodes you gather by hand: the most certain one, the nearest of those to you."""
        pose = self.store.pose
        if self.resource.harvest == "drive_over" or pose is None:
            node = max(area.nodes, key=lambda n: n.value() * n.likelihood)
        else:
            node = min(area.nodes, key=lambda n: (-n.likelihood, math.hypot(n.x - pose.x, n.y - pose.y)))
        return node.x, node.y, node.z

    def ship_marks(self) -> list[dict]:
        """A flashing ring on each downed ship the game shows right now, whatever you search: they are rare and
        short-lived (owner, 2026-11-11). The badge keeps naming your search; a downed-ship search has its own line."""
        if self.resource_key == "downed_ships":
            return []
        return [{"x": s.x, "y": s.y, "size": None, "kind": "ship-alert", "ring": SHIP_RING_CM, "pulse": True, **SHIP_STYLE}
                for s in self.ships.active(self.clock) if s.loaded]

    def chance_marks(self) -> list[dict]:
        """The most likely places as rings (bigger = better chance), plus a dashed line to the best one."""
        out = []
        for i, a in enumerate(self.top(ALT_LIMIT + 1)):
            p = a.find_chance()
            ring = CHANCE_RING_CM[0] + CHANCE_RING_CM[1] * min(p / 0.25, 1.0)
            out.append({"x": a.x, "y": a.y, "size": None, "kind": "chance-area", "ring": round(ring), "pulse": True,
                        "chance": round(p, 4), **CHANCE_STYLE[0 if i == 0 else 1]})
        if out:
            out.insert(0, {**out[0], "kind": "chance", "ring": None, "dash": True})
        return out

    def problem_notice(self) -> dict | None:
        last = logsetup.PROBLEMS.last()
        if last is None or time.time() - last["t"] > PROBLEM_SHOW_S:
            return None
        n = logsetup.PROBLEMS.count
        what = "a problem" if n == 1 else f"{n} problems"
        return {"id": last["id"], "text": f"harvesting-dune hit {what}. The companion works as usual. To get it fixed, "
                                          f"open {self.settings_url} and press \"Copy report\"."}

    def alternatives(self, best: Area | None, limit: int = ALT_LIMIT) -> list[dict]:
        """Thin secondary lines to the next best options.

        Spice modes list confirmed-active fields of the searched sizes (never small ones), bigger first.
        Other resources list the next best patches in ranking order; areas backed only by scan rows
        get a fainter line than ones seen live.
        """
        pose = self.store.pose
        if pose is None:
            return []
        out = self._spice_alternatives(best, pose) if self.resource.harvest == "drive_over" else self._node_alternatives(best)
        out.sort(key=lambda item: item[0])
        return [d for _, d in out[:limit]]

    def _spice_alternatives(self, best: Area | None, pose) -> list[tuple[tuple, dict]]:
        out = []
        rank = {"large": 0, "medium": 1, "small": 2}
        wanted = {m.lower() for m in self.resource.marker_types}  # a size mode lines only its own size
        for t in self.store.items.values():
            a = t.actor
            if not self._spice_line_allowed(t, wanted, best, pose):
                continue
            size = a.spice_size
            style = dict(ALT_STYLE[size])
            kind = "field"
            if self.fresh_blow(a.key):
                style, kind = dict(FRESH_STYLE), "fresh"
            elif (t.fill_trend_per_min() or 0) < 0:
                style["color"] = style["color"].rsplit(",", 1)[0] + f",{HARVESTED_ALPHA})"
                kind = "harvested"
            order = (0 if kind == "fresh" else 1, rank[size], kind == "harvested", pose.dist2d(a.x, a.y))
            out.append((order, {"x": a.x, "y": a.y, "size": size, "kind": kind, **style}))
        return out

    def _spice_line_allowed(self, t, wanted: set[str], best: Area | None, pose) -> bool:
        """Read from live state, not from the ranking, so the same limits as the ranking job apply here."""
        a = t.actor
        if not a.is_spice_field or a.marker not in wanted or t.status in (Status.OFFLINE, Status.MISSING_IN_RANGE):
            return False
        if t.last_live is None or self.clock - t.last_live > REMEMBER_SPICE_S:
            return False
        if best is not None and math.hypot(a.x - best.x, a.y - best.y) < AREA_RADIUS_CM:
            return False  # that is the main target
        if a.marker in NEVER_TARGET:
            return False  # small fields are not worth the trip
        if self.max_km > 0 and pose.dist2d(a.x, a.y) > self.max_km * 100_000:
            return False
        return not (self._pvp_only_here() and not is_pvp(a.y, self.last_pve_row, self._fit()))

    def _node_alternatives(self, best: Area | None) -> list[tuple[tuple, dict]]:
        out = []
        floor = self.resource.min_patch  # only patches worth a stop, in ranking order
        chosen = [best] if best is not None else []
        for rank, a in enumerate(self.top(ROUTED_AREAS)[1 if best is not None else 0:]):
            if len(a.nodes) < floor:
                continue
            if any(math.hypot(a.x - c.x, a.y - c.y) <= PATCH_CM for c in chosen):
                continue  # the same patch as a line already drawn
            chosen.append(a)
            seen = a.live_nodes or any(n.source == "memory" for n in a.nodes)
            style = dict(ALT_STYLE["large"] if seen else ALT_STYLE["small"])
            hue = depth_color(self.depth_m(a), float(style["color"].rsplit(",", 1)[1].rstrip(")")))
            if hue is not None:
                style["color"] = hue
            x, y, _ = self.aim(a)
            out.append(((rank,), {"x": x, "y": y, "size": None, "kind": "area" if seen else "scan", **style}))
        return out

    def status_text(self) -> str:
        if not self.enabled:
            return "recommendations off (Ctrl+Alt+Down)"
        top = self.top(1)
        if self.store.pose is None:
            where = "waiting for position"
        elif top:
            where = f"best area {top[0].distance_m} m away"
        else:
            where = self._status_none()
        stale = f" · {len(self.scan.stale)} stale hidden" if self.scan.stale else ""
        return where + stale

    def _status_none(self) -> str:
        away = self.item_away()
        if away:
            return away
        if self._known_nodes:
            return "no reachable area"
        if self.resource.confirmed_only:
            return "no active field of this size seen yet"
        if self.max_km > 0:
            return f"none within {self.max_km:g} km" + (" in the PvP area" if self._pvp_only_here() else "")
        return "none known in the PvP area yet" if self._pvp_only_here() else "none known here yet"

    def badge(self, now: float | None = None) -> str | None:
        """One short line that fits under the minimap (~45 characters)."""
        if not self.enabled or not self.gate_open():
            return None
        if self.farm is not None:
            return self.farm_notice() or self.farm_line()
        wall = time.time() if now is None else now
        # The badge names what you search (live 2026-11-11: during a large-field search it said "Downed ship!", then
        # "Spice blow! medium field"). An alert shows only to the search it concerns; the ship stays on the map.
        ship_search = self.resource_key == "downed_ships" or self.items.is_item(self.resource_key)  # ships carry items
        if ship_search and self.ship_alert and wall - self.ship_alert[0] <= EVENT_SHOW_S:
            return self.ship_alert[1]
        event = self.recent_event(wall, {m.lower() for m in self.resource.marker_types})
        if event and self.resource.harvest == "drive_over":
            return event  # spice news of the sizes you search
        feed_now = self.clock if now is None else now  # the notice is stamped on the feed clock (ranking.py)
        if self.notice and self.resource.harvest != "drive_over" and feed_now - self.notice[0] <= NOTICE_S:
            return self.notice[1]
        short = SHORT_NAMES.get(self.resource_key, self.resource.name)
        vehicle = {"sandcrawler": "crawler", "ornithopter": "thopter"}.get(self.plan_vehicle, self.plan_vehicle)
        if self.vehicles.override:
            vehicle += "*"  # manually set
        if self.vehicles.current == "foot":
            vehicle = f"on foot, plan {vehicle}"
        return f"{short} · {vehicle} · {self._badge_where()}{self._badge_tail()}"

    def _badge_where(self) -> str:
        top = self.top(1)
        if self.store.pose is None:
            return "waiting"
        if not top:
            return self._badge_none()
        d = top[0].distance_m or 0
        first = "next" if self.resource.tour else "best"
        return (f"{first} {d / 1000:.1f} km" if d >= 1000 else f"{first} {d} m") + self._badge_detail(top[0])

    def _badge_detail(self, best: Area) -> str:
        """What follows the distance on the badge: route stops, find chance, target height or node count."""
        if self.resource.tour:
            return f" · {len(self.top(self.route_stops()))} stops on the route"
        if self.resource.chance:
            return f" · {pct(best.find_chance())} chance"
        level = self.level_note(best)
        if level:
            return f" · {level}"
        if self.resource.harvest == "drive_over":
            return ""
        done = self.mined_nodes.near(best.x, best.y, {m.lower() for m in self.resource.marker_types})
        return f" · {len(best.nodes)} left · {done} mined" if done else f" · {len(best.nodes)} nodes"

    def _dest_title(self, best: Area) -> str:
        """The map marker's title; a target far above or below you says so."""
        title = f"{self.resource.name} · " + ("most likely place" if self.resource.chance else f"best for {self.plan_vehicle}")
        level = self.level_note(best)
        return f"{title} · {level} you" if level else title

    def level_note(self, area: Area) -> str:
        """'32 m below' when the area's nearest target is well above or below you, else ''.
        Cages, ore and crystals sit in caves too (live 2026-11-13: a cage 32 m under the Sheol; 2026-12-01:
        Polar Sink erythrite 17 to 70 m under the plain the line ended on): right on the map, nothing to see
        where the line ends. Said only near it and on the ground; spice fields always lie on the sand."""
        pose, cur = self.store.pose, self.vehicles.current
        if pose is None or self.resource.harvest == "drive_over" or (cur in VEHICLES and VEHICLES[cur].flies):
            return ""
        node = min(area.nodes, key=lambda n: math.hypot(n.x - pose.x, n.y - pose.y))
        dz = round((node.z - pose.z) / 100)
        if abs(dz) < LEVEL_M or math.hypot(node.x - pose.x, node.y - pose.y) > LEVEL_NEAR_M * 100:
            return ""
        return f"{abs(dz)} m {'below' if dz < 0 else 'above'}"

    def _badge_none(self) -> str:
        away = self.item_away()
        if away:
            return away
        if self._known_nodes:
            return "none reachable"
        if self.resource.confirmed_only:
            return "none active yet"
        if self.max_km > 0:
            return f"none within {self.max_km:g} km"
        return "none in PvP" if self._pvp_only_here() else "none known"

    def item_away(self) -> str | None:
        """For an item with no place on this map: the region to travel to, or why this map has none yet."""
        key, world = self.resource_key, self.store.world
        if not self.items.is_item(key) or not world or not world[0]:
            return None
        layout = self._item_map()
        if self.items.sources(key, layout):
            return None  # places here: the usual text
        if any(self.items.sources(key, m) for m in self.items.maps_for(world[0])):
            # the Deep Desert: its places depend on the week's layout
            return "none in this week's map" if layout else "waiting for this week's map"
        away = self.items.elsewhere(key, world[0], limit=1)
        return f"travel to {away[0]['region']}" if away else self.items.how_text(key)  # nothing drops it: made from ...

    def _badge_tail(self) -> str:
        if self.lines_enabled and not self.lines_active:
            return " · lines: show 1 resource"
        if self.lines_enabled and not self.lines_here():
            return f" · lines from row {self.lines_from_row}"
        if self.hotspot:
            return f" · hotspot {self.hotspot['cell']}"  # where this resource is richest, reachable or not
        return f" · {len(self.scan.stale)} fixed" if self.scan.stale else ""

    def picker(self) -> dict:
        return {
            "resources": self.resource_choices(),  # grouped, exactly as on the settings page
            "vehicles": [[v, "Vehicle: auto" if v == "auto" else f"Vehicle: {v}"] for v in VEHICLE_CHOICES],
            "selected": self.resource_key,
            "vehicle": self.vehicles.override or "auto",
            "status": f"{self.plan_vehicle}{'' if self.vehicles.override else ' (detected)'} · {self.status_text()}"
                      + (f" · hotspot {self.hotspot['cell']} ({self.hotspot['nodes']} nodes)" if self.hotspot else ""),
            "minimap": self.minimap_panel(),
        }
