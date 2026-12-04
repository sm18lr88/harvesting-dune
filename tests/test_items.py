"""Looted materials (Diamondine Dust...) as search targets, grouped classes on the page."""

import json
import shutil
import subprocess
from importlib import resources

import pytest
from helpers import ore, pose, session

from harvesting_dune.app import Detector
from harvesting_dune.catalog import GROUP_OF, GROUP_ORDER, RESOURCES
from harvesting_dune.feed import BusMessage
from harvesting_dune.itemsources import CACHE_VERSION, ItemSources

# shape of loot_crawl.js "materials": [map, x, y, z, source, chance, min, max]
CRAWL = {
    "built": 1_790_000_000_000,
    "materials": [
        {"id": "t4mysatarilcomponent1", "name": "Diamondine Dust", "rarity": "Common", "tier": 4,
         "categories": ["items/misc", "items/misc/components"], "sold": [["Zoe", 3500, 15]],
         "drops": [
             # a cluster of five primitive containers 30-40 km away ...
             *[["survival_1", 3_000_000 + i * 15_000, 0, 0, "Primitive Container", 0.81, 1, 8] for i in range(5)],
             # ... versus one ultra-rare cage close by with a small chance
             ["survival_1", 200_000, 0, 0, "Ultra Rare Container", 0.05, 1, 1],
             ["deepdesert_1_03", 10_000, 10_000, 0, "Primitive Container", 0.8, 1, 8],
             ["deepdesert_1_07", 50_000, 50_000, 0, "Primitive Container", 0.8, 1, 8],
         ]},
        {"id": "stone", "name": "Granite Stone", "categories": ["items/misc/rawresources"], "drops": []},  # a map resource
        {"id": "darts", "name": "Light Darts", "categories": ["items/weapons/ammunition"], "drops": []},  # never a target
    ],
}


def detector(tmp_path):
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.items.ingest(CRAWL)
    return det


def test_index_keeps_materials_groups_them_and_skips_map_resources(tmp_path):
    src = ItemSources(tmp_path)
    assert src.ingest(CRAWL) == 1
    again = ItemSources(tmp_path)  # cached
    [g] = again.picker("survival_1")
    assert g["group"] == "Components" and g["items"] == [["item:t4mysatarilcomponent1", "Diamondine Dust", 6, False, False, ""]]
    assert again.resource("item:t4mysatarilcomponent1").min_patch == 1


def test_every_map_resource_has_a_class():
    assert all(GROUP_OF.get(r.key) for r in RESOURCES)


def test_deep_desert_layout_is_matched_from_the_containers_you_see(tmp_path):
    src = ItemSources(tmp_path)
    src.ingest(CRAWL)
    assert src.layout_for(("deepdesert_1", 7), [(50_000, 50_000), (50_010, 49_990)]) == "deepdesert_1_07"
    assert src.layout_for(("survival_1", 7), []) == "survival_1"


def test_the_companions_map_file_names_the_layout_before_any_container_is_seen(tmp_path):
    det = detector(tmp_path)
    session(det, "deepdesert_1")
    pose(det, 0, 0, t=1)
    det.ui("resource", "item:t4mysatarilcomponent1")
    assert det.item_nodes(det.resource_key, 1) == []  # only buried treasure around: no layout from containers
    det.on_shipwrecks({"map": "deepdesert_1_03", "wrecks": []})  # the minimap loaded this week's map file
    assert [(n.x, n.y) for n in det.item_nodes(det.resource_key, 2)] == [(10_000, 10_000)]
    assert det.snapshot()["itemInfo"]["sources"][0]["count"] == 1


def test_selecting_a_material_leads_to_the_best_cluster_and_shows_its_sources(tmp_path):
    det = detector(tmp_path)
    session(det, "survival_1")
    pose(det, 10, 0, t=1)
    det.ui("minimap_toggle", "item:t4mysatarilcomponent1")
    assert det.resource_key == "item:t4mysatarilcomponent1"
    assert det.visible_resources() == [] and det.lines_active  # map resources step aside
    det.vehicles.set_override("ornithopter")
    det.compute(2)
    st = det.page_state()
    assert st["dest"]["x"] > 2_900_000  # five containers at 81% beat one cage at 5%
    assert "source" in st["dest"]["detail"]
    info = det.snapshot()["itemInfo"]
    assert info["sources"][0]["name"] == "Primitive Container" and info["sources"][0]["count"] == 5
    assert info["vendors"][0]["name"] == "Zoe"
    json.dumps(det.snapshot())


def test_emptied_container_is_no_longer_a_source(tmp_path):
    det = detector(tmp_path)
    session(det, "survival_1")
    det.ui("minimap_toggle", "item:t4mysatarilcomponent1")
    pose(det, 199_000, 0, t=1)
    cage = {"id": "u", "actorType": "BP_TemporaryLootContainer_UltraRareContainer_C", "markerType": "LootContainer",
            "spriteKey": "lootcontainer", "x": 200_000, "y": 0, "z": 0}
    det.handle(BusMessage("delta", "dune.map.actors", {"worldId": "survival_1", "coriolisWorldSeed": 7, "actors": [cage]}), 2)
    assert any(n.source == "live" and n.x == 200_000 for n in det.item_nodes(det.resource_key, 2))
    det.handle(BusMessage("delta", "dune.map.actors", {"worldId": "survival_1", "coriolisWorldSeed": 7, "actors": []}), 3)
    assert not any(n.x == 200_000 for n in det.item_nodes(det.resource_key, 3))


def test_a_container_you_emptied_is_skipped_for_an_hour_then_a_source_again(tmp_path):
    det = detector(tmp_path)
    session(det, "survival_1")
    det.ui("minimap_toggle", "item:t4mysatarilcomponent1")
    pose(det, 199_000, 0, t=1)
    cage = {"id": "u", "actorType": "BP_TemporaryLootContainer_UltraRareContainer_C", "markerType": "LootContainer",
            "spriteKey": "lootcontainer", "x": 200_000, "y": 0, "z": 0}
    far = ore("o1", 900_000, 0)

    def listed(t, *acts):
        det.handle(BusMessage("delta", "dune.map.actors", {"worldId": "survival_1", "coriolisWorldSeed": 7, "actors": list(acts)}), t)

    listed(2, cage, far)
    listed(3, far)  # it vanished alone next to you: you emptied it
    listed(3 + 59 * 60, cage, far)  # the game lists it again, not saying whether it is full
    assert not any(n.x == 200_000 for n in det.item_nodes(det.resource_key, 3 + 59 * 60))
    listed(3 + 61 * 60, cage, far)
    assert any(n.source == "live" and n.x == 200_000 for n in det.item_nodes(det.resource_key, 3 + 61 * 60))


def test_an_item_target_survives_restarts_and_unknown_items_fall_back(tmp_path):
    det = detector(tmp_path)
    det.ui("resource", "item:t4mysatarilcomponent1")
    again = Detector(None, data_dir=tmp_path)
    assert again.resource_key == "item:t4mysatarilcomponent1" and again.resource.name == "Diamondine Dust"
    det.ui("resource", "item:nope")  # unknown: ignored
    assert det.resource_key == "item:t4mysatarilcomponent1"
    det.ui("next_resource")  # cycling from an item goes back to the map resources
    assert det.resource_key == RESOURCES[0].key


SHIP_CRAWL = {"built": 1, "materials": [
    {"id": "t1explorationcomponent", "name": "Holtzman Actuator", "categories": ["items/misc/components"],
     "drops": [
         # gaming.tools lists the crashing ships at the map origin: they have no fixed place
         *[["survival_1", 0, 0, 0, "Fallen Shipwreck", 0.96, 40, 111] for _ in range(4)],
         ["survival_1", 500_000, 0, 0, "Basic Container", 0.5, 1, 4],  # 5 km away, poor
         ["survival_1", -400_000, 8_000, 0, "Basic Container", 0.5, 1, 4],  # inside a named shipwreck
     ]}]}
SHIP = {"id": "wreck-1", "actorType": "BP_SmallShipwreck_01_C", "markerType": "SalvageSteel", "spriteKey": "salvagesteel",
        "x": 150_000, "y": 0, "z": 0, "reportable": True}


def _actors(det, t, *acts):
    det.handle(BusMessage("delta", "dune.map.actors", {"worldId": "survival_1", "coriolisWorldSeed": 7, "actors": list(acts)}), t)


def test_parts_from_downed_ships_go_to_a_seen_ship_never_to_the_map_origin(tmp_path):
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.items.ingest(SHIP_CRAWL)
    session(det, "survival_1")
    pose(det, 10, 0, t=1)
    det.ui("minimap_toggle", "item:t1explorationcomponent")
    det.vehicles.set_override("ornithopter")
    [g] = det.items.picker("survival_1")
    assert g["items"] == [["item:t1explorationcomponent", "Holtzman Actuator", 2, True, False, ""]]  # 2 fixed places + ships
    assert all(abs(n.x) > 1000 for n in det.item_nodes(det.resource_key, 1))  # nothing at the origin
    _actors(det, 2, SHIP)
    det.compute(3)
    assert round(det.page_state()["dest"]["x"]) == 150_000  # the downed ship: 4 x 96% x ~75
    det.on_shipwrecks({"map": "survival_1", "wrecks": [["The Wreck of the Pallas", -400_000, 0, 0]]})
    src = {s["where"]: s for s in det.snapshot()["itemInfo"]["sources"]}
    assert src["ships"]["count"] == 1 and src["ships"]["nearestM"] == 1500 and src["ships"]["name"] == "Downed ships"
    assert src["wreck"]["name"] == "The Wreck of the Pallas (Basic Container)" and src["fixed"]["count"] == 1


UNIQUE_CRAWL = {"built": 1, "materials": [], "mapNames": {"cb_survivalchallenge_station_15": "Imperial Testing Station No. 15"},
                "uniques": [{"id": "regiscontainer2", "name": "Upgraded Regis Spice Container", "rarity": "Unique",
                             "categories": ["items/gear"], "drops": [
                                 # six near you: more expected in total (0.18), but only 16.7 % to find one
                                 *[["survival_1", 100_000 + 2_000 * i, 0, 0, "Rare Container", 0.03, 1, 1] for i in range(6)],
                                 ["survival_1", -800_000, 0, 0, "Ultra Rare Container", 0.17, 1, 1],  # far: most likely
                                 ["cb_survivalchallenge_station_15", 1000, 0, 0, "Ultra Rare Container", 0.2, 1, 1],
                                 ["deepdesert_1_03", 5, 5, 0, "Rare Container", 0.04, 1, 1],
                                 ["deepdesert_1_07", 5, 5, 0, "Rare Container", 0.06, 1, 1]]}]}


def test_unique_items_are_chance_finds_with_search_areas_and_other_regions(tmp_path):
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.items.ingest(UNIQUE_CRAWL)
    session(det, "survival_1")
    pose(det, 0, 0, t=1)
    det.vehicles.set_override("ornithopter")
    det.ui("minimap_toggle", "item:regiscontainer2")
    assert det.resource.chance and det.lines_active
    det.compute(2)
    st = det.page_state()
    assert st["route"] is None and st["dest"]["x"] == -800_000  # the most likely place, not the nearest
    line, *rings = st["alternatives"]
    assert line["kind"] == "chance" and line["dash"] and line["x"] == -800_000
    assert [r["kind"] for r in rings] == ["chance-area", "chance-area"] and all(r["pulse"] for r in rings)
    assert rings[0]["ring"] > rings[1]["ring"]  # 17 % against 16.7 %: the bigger ring
    assert "17% chance" in (det.badge(now=0) or "")
    info = det.snapshot()["itemInfo"]
    assert info["chance"] and [(e["region"], e["bestChance"]) for e in info["elsewhere"]] == [
        ("Imperial Testing Station No. 15", 0.2), ("Deep Desert", 0.06)]
    [g] = [g for g in det.items.picker("survival_1") if g["group"] == "Uniques & schematics"]
    assert g["items"][0][4] is True  # tagged "chance" on the settings page
    assert ItemSources(tmp_path).items["regiscontainer2"]["chance"]  # kept in the cache


DD_ONLY_CRAWL = {"built": 1, "materials": [], "uniques": [
    {"id": "wing6", "name": "Roc Carrier Wing", "rarity": "Unique", "via": "schematic", "drops": [
        ["deepdesert_1_03", 90_000, 0, 0, "Ultra Rare Container", 0.05, 1, 1],
        ["deepdesert_1_07", 5_000, 5_000, 0, "Ultra Rare Container", 0.05, 1, 1],
        ["deepdesert_1_07", 60_000, 0, 0, "Small Ultra Rare", 0.05, 1, 1]]},
    {"id": "boots", "name": "Other Boots", "drops": [["deepdesert_1_05", 1, 1, 0, "Rare Container", 0.1, 1, 1]]}]}


def _picked_wing(tmp_path, world):
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.items.ingest(DD_ONLY_CRAWL)
    session(det, world)
    pose(det, 0, 0, t=1)
    det.vehicles.set_override("ornithopter")
    det.ui("minimap_toggle", "item:wing6")
    det.compute(2)
    return det


def test_a_chance_find_of_another_map_says_where_to_travel(tmp_path):
    det = _picked_wing(tmp_path, "survival_1")
    st = det.page_state()
    assert st["dest"] is None and st["alternatives"] == []  # another map's places cannot be drawn here
    assert "travel to Deep Desert" in det.badge(now=0)
    assert det.status_text() == "travel to Deep Desert"
    assert det.snapshot()["status"] == det.status_text()  # the settings card


def test_a_chance_find_in_the_deep_desert_draws_once_the_week_layout_is_known(tmp_path):
    det = _picked_wing(tmp_path, "deepdesert_1")
    assert det.page_state()["alternatives"] == []
    assert det.status_text() == "waiting for this week's map" and "waiting for this week's map" in det.badge(now=0)
    det.on_shipwrecks({"map": "deepdesert_1_07", "wrecks": []})  # the minimap loaded this week's map file
    det.compute(3)
    st = det.page_state()
    line, *rings = st["alternatives"]
    assert line["kind"] == "chance" and line["dash"] and [r["kind"] for r in rings] == ["chance-area", "chance-area"]
    assert st["dest"]["title"] == "Roc Carrier Wing · most likely place" and "5.0% chance" in det.badge(now=0)
    det.on_shipwrecks({"map": "deepdesert_1_05", "wrecks": []})  # a week without it
    det.compute(4)
    assert det.page_state()["alternatives"] == [] and det.status_text() == "none in this week's map"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_item_search_forgives_typos_and_ranks_the_closest_names_first():
    html = resources.files("harvesting_dune").joinpath("viewer.html").read_text("utf8")
    code = html[html.index("// fuzzy:start"):html.index("// fuzzy:end")] + r"""
const names = ['Upgraded Regis Spice Container', 'Holtzman Actuator', 'Improved Holtzman Actuator', 'Mechanical Parts',
  'Diamondine Dust', 'Iron Ore'];
const rank = (q) => names.map((n) => [fuzzy(q, n), n]).filter(([s]) => s >= MATCH).sort((a, b) => b[0] - a[0]).map(([, n]) => n);
console.log(JSON.stringify({ regis: rank('regis'), holz: rank('holzman actuater'), dimon: rank('dimondine'), none: rank('xqzv') }));
"""
    out = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, timeout=30, check=False)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout.splitlines()[0])
    assert r["regis"] == ["Upgraded Regis Spice Container"]
    assert r["holz"] == ["Holtzman Actuator", "Improved Holtzman Actuator"]
    assert r["dimon"] == ["Diamondine Dust"] and r["none"] == []


# gaming.tools' shape: unique gear keeps its drop places on its schematic (you craft the item from it)
CDN_ITEMS = {
    "dust": {"name": "Diamondine Dust", "categories": ["items/misc/components/x"], "rarity": "Common", "dropLocations": [
        {"map": {"id": "survival_1", "name": "Hagga Basin"}, "locations": [{"x": 1, "y": 2, "z": 3, "name": "Rare Container", "chance": 0.5}]}]},
    "drill": {"name": "Regis Burst Drillshot", "categories": ["items/weapons"], "rarity": "Unique", "isSchematic": False,
              "schematic": {"id": "s1", "dropLocations": [{"map": {"id": "cb_ecolab_bronze_green_089", "name": "Ecolab 89"},
                                                        "locations": [{"x": 100, "y": 0, "z": 0, "name": "Ultra Rare Container", "chance": 0.09}]}]}},
    "regis": {"name": "Upgraded Regis Spice Container", "categories": ["items/vehicles"], "rarity": "Unique", "schematic": {"id": "s2"},
              "schematicSoldBy": [{"entity": {"name": "Landsraad Vehicle Vendor"}, "price": 185000, "stockAmount": 1}]},
    "jacket": {"name": "Sentinel Jacket", "categories": ["items/garment"], "rarity": "Unique", "schematic": {"id": "s3"},
               "rewardFrom": [{"mainCategoryId": "contracts", "name": "Target the Top"}]},
    "nosource": {"name": "Nowhere Boots", "categories": ["items/garment"], "rarity": "Unique", "schematic": {"id": "s4"}},
}


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_crawl_finds_unique_gear_through_its_schematic_vendors_and_rewards(tmp_path):
    from harvesting_dune.loot import CRAWL_SCRIPT

    code = r"""
const enc = (v) => { const arr = []; const put = (x) => { const i = arr.length; arr.push(null);
  arr[i] = Array.isArray(x) ? x.map(put) : x && typeof x === 'object' ? Object.fromEntries(Object.entries(x).map(([k, y]) => [k, put(y)])) : x; return i; };
  put(v); return arr; };
const ITEMS = DATA;
const ents = Object.keys(ITEMS).map((id) => ({ id, mainCategoryId: 'items', name: ITEMS[id].name }));
globalThis.fetch = async (url) => { const p = new URL(url).pathname; const m = p.match(/\/items\/([^/]+)\.d\.json$/);
  const body = p.endsWith('/entities.d.json') ? ents : m && ITEMS[m[1]] ? { id: m[1], ...ITEMS[m[1]] } : null;
  return { ok: !!body, json: async () => enc(body) }; };
eval(SCRIPT).then((s) => { console.log(s); process.exit(0); });
""".replace("DATA", json.dumps(CDN_ITEMS)).replace("SCRIPT", json.dumps(CRAWL_SCRIPT))
    out = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, timeout=30, check=False)
    assert out.returncode == 0, out.stderr
    crawl = json.loads(out.stdout.splitlines()[0])
    uniques = {u["id"]: u for u in crawl["uniques"]}
    assert set(uniques) == {"drill", "regis", "jacket"}  # an item with no source at all is left out
    assert uniques["drill"]["via"] == "schematic" and uniques["drill"]["drops"][0][:5] == ["cb_ecolab_bronze_green_089", 100, 0, 0, "Ultra Rare Container"]
    assert crawl["mapNames"]["cb_ecolab_bronze_green_089"] == "Ecolab 89"
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.items.ingest(crawl)
    session(det, "survival_1")
    rows = {r[1]: r for g in det.items.picker("survival_1") for r in g["items"]}
    assert rows["Regis Burst Drillshot"][4] is True and rows["Upgraded Regis Spice Container"][4] is False  # sold, not luck
    det.ui("minimap_toggle", "item:drill")
    info = det.snapshot()["itemInfo"]
    assert info["chance"] and info["via"] == "schematic" and info["elsewhere"][0]["region"] == "Ecolab 89"
    det.ui("minimap_toggle", "item:regis")
    info = det.snapshot()["itemInfo"]
    assert not info["chance"] and info["via"] == "schematic" and info["vendors"][0]["name"] == "Landsraad Vehicle Vendor"
    det.ui("minimap_toggle", "item:jacket")
    assert det.snapshot()["itemInfo"]["reward"] == ["Target the Top"]


def test_the_companion_picker_offers_exactly_the_settings_page_choices(tmp_path):
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    only_in_the_deep_desert = {"id": "t6plasteelcomponent", "name": "Plasteel Plate", "categories": ["items/misc/components"],
                               "drops": [["deepdesert_1_03", 0, 0, 0, "Primitive Container", 0.5, 1, 2]]}
    det.items.ingest({**CRAWL, "materials": [*CRAWL["materials"], only_in_the_deep_desert]})
    session(det, "survival_1")
    choices = det.picker()["resources"]
    assert choices == det.snapshot()["resourceChoices"]
    groups = [g["group"] for g in choices]
    assert groups == sorted(groups, key=GROUP_ORDER.index)
    options = {g["group"]: g["options"] for g in choices}
    assert options["Components"] == [["item:t4mysatarilcomponent1", "Diamondine Dust"]]  # plasteel does not drop here
    assert [k for g in choices for k, _ in g["options"] if not k.startswith("item:")] == [r.key for r in RESOURCES]
    assert det.snapshot()["itemsHere"] is True


def test_on_a_map_without_loot_every_material_can_be_chosen(tmp_path):
    det = detector(tmp_path)
    session(det, "sh_harkovillage")  # a social hub: nothing drops loot there
    snap = det.snapshot()
    assert snap["itemsHere"] is False
    components = next(g for g in snap["resourceChoices"] if g["group"] == "Components")
    assert components["options"] == [["item:t4mysatarilcomponent1", "Diamondine Dust"]]
    det.ui("minimap_toggle", "item:t4mysatarilcomponent1")  # the page's checkbox
    assert det.resource_key == "item:t4mysatarilcomponent1"


def test_consumables_are_never_targets_even_from_an_old_cache(tmp_path):
    crawl = {"built": 1, "materials": [
        {"id": "water", "name": "Water Pack", "categories": ["items/utility/consumables"],
         "drops": [["survival_1", 1, 1, 0, "Basic Container", 0.9, 1, 1]]}]}
    src = ItemSources(tmp_path)
    assert src.ingest(crawl) == 0
    # a cache written before consumables were dropped
    src._set(1, {"water": {"name": "Water Pack", "group": "Consumables", "sold": []}}, {"survival_1": {"water": [(1, 1, 0, "x", 0.9, 1, 1)]}})
    assert not src.items and not src.is_item("item:water")
    det = Detector(None, data_dir=tmp_path)
    det.ui("resource", "item:water")
    assert det.resource_key != "item:water"


def test_a_cache_with_the_wrong_shape_is_ignored_and_the_detector_starts(tmp_path):
    for i, bad in enumerate([{"items": [], "byMap": {}}, {"items": {}, "byMap": {"deepdesert_1_00": []}}]):
        folder = tmp_path / str(i)
        folder.mkdir()
        (folder / "item-sources.json").write_text(json.dumps({"version": CACHE_VERSION, "built": 1, **bad}))
        assert Detector(None, data_dir=folder, min_rescore_s=0).items.items == {}


def test_rows_without_a_position_are_skipped_in_a_crawl_and_in_an_old_cache(tmp_path):
    good = ["deepdesert_1_00", 10_000, 10_000, 0, "Primitive Container", 0.8, 1, 8]
    crawl = {"built": 1, "materials": [{"id": "dust", "name": "Diamondine Dust", "categories": ["items/misc", "items/misc/components"],
                                       "drops": [good, ["deepdesert_1_03", None, 0, 0, "Primitive Container", 0.8, 1, 8]]}]}
    src = ItemSources(tmp_path)
    assert src.ingest(crawl) == 1
    assert src.sources("item:dust", "deepdesert_1_00") == [tuple(good[1:])] and src.sources("item:dust", "deepdesert_1_03") == []
    cache = json.loads((tmp_path / "item-sources.json").read_text())
    cache["byMap"]["deepdesert_1_03"] = {"dust": [[None, 0, 0, "Rare Container", 0.5, 1, 1]]}  # written before rows were checked
    (tmp_path / "item-sources.json").write_text(json.dumps(cache))
    again = ItemSources(tmp_path)
    assert again.sources("item:dust", "deepdesert_1_03") == []
    assert again.layout_for(("deepdesert_1", 7), [(10_000, 10_000)]) == "deepdesert_1_00"
    assert again.info("item:dust", "deepdesert_1_03")["sources"] == []


def _run_crawl(cdn_items: dict, refuse: str = "", check: bool = False) -> str:
    """loot_crawl.js (`check`: its fingerprint check) against a fake CDN; `refuse` ("entities" / "items")
    answers those fetches non-2xx."""
    from harvesting_dune.loot import CHECK_SCRIPT, CRAWL_SCRIPT

    code = r"""
const enc = (v) => { const arr = []; const put = (x) => { const i = arr.length; arr.push(null);
  arr[i] = Array.isArray(x) ? x.map(put) : x && typeof x === 'object' ? Object.fromEntries(Object.entries(x).map(([k, y]) => [k, put(y)])) : x; return i; };
  put(v); return arr; };
const ITEMS = DATA, REFUSE = WHICH;
const ents = Object.keys(ITEMS).map((id) => ({ id, mainCategoryId: 'items', name: ITEMS[id].name }));
globalThis.fetch = async (url) => { const p = new URL(url).pathname; const m = p.match(/\/items\/([^/]+)\.d\.json$/);
  const body = p.endsWith('/entities.d.json') ? (REFUSE === 'entities' ? null : ents)
    : m && ITEMS[m[1]] && REFUSE !== 'items' ? { id: m[1], ...ITEMS[m[1]] } : null;
  return { ok: !!body, json: async () => enc(body) }; };
eval(SCRIPT).then((s) => console.log(s), (e) => console.log('REJECTED ' + e.message));
""".replace("DATA", json.dumps(cdn_items)).replace("WHICH", json.dumps(refuse)).replace("SCRIPT", json.dumps(CHECK_SCRIPT if check else CRAWL_SCRIPT))
    out = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, timeout=30, check=False)
    assert out.returncode == 0, out.stderr
    return out.stdout.splitlines()[0]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_a_crawl_the_cdn_refused_fails_instead_of_replacing_the_caches_with_nothing():
    assert _run_crawl(CDN_ITEMS, refuse="entities").startswith("REJECTED")
    assert _run_crawl(CDN_ITEMS, refuse="items").startswith("REJECTED")


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_an_empty_schematic_vendor_list_falls_back_to_the_items_own_vendors():
    boots = {"boots": {"name": "Vendor Boots", "categories": ["items/garment"], "rarity": "Unique", "schematic": {"id": "s5", "soldBy": []},
                       "schematicSoldBy": [], "soldBy": [{"entity": {"name": "Boot Vendor"}, "price": 900}]}}
    [u] = json.loads(_run_crawl(boots))["uniques"]
    assert u["via"] == "item" and u["sold"] == [["Boot Vendor", 900, None]]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_ordinary_gear_with_drop_places_is_searchable_but_ammunition_and_consumables_are_not(tmp_path):
    here = [{"map": {"id": "polarcap_1", "name": "Polar Sink"},
             "locations": [{"x": 500, "y": 0, "z": 0, "name": "Basic Container", "chance": 0.2}]}]
    gear = {
        "boots": {"name": "Water Shipper Heavy Boots", "rarity": "Common", "dropLocations": here,
                  "categories": ["items/garment", "items/garment/heavyarmor", "items/garment/heavyarmor/feet"]},
        "psu": {"name": "Buggy PSU Mk5", "rarity": "Common", "dropLocations": here,
                "categories": ["items/vehicles", "items/vehicles/buggy", "items/vehicles/buggy/psu"]},
        "dirk": {"name": "Adept Dirk", "rarity": "Common", "dropLocations": here,
                 "categories": ["items/weapons", "items/weapons/shortblades"]},
        "torch": {"name": "Welding Torch Mk5", "rarity": "Common", "dropLocations": here,
                  "categories": ["items/utility", "items/utility/utilitytools", "items/utility/utilitytools/utility"]},
        "darts": {"name": "Light Darts", "rarity": "Common", "dropLocations": here,
                  "categories": ["items/weapons", "items/weapons/ammunition"]},
        "kit": {"name": "Healkit", "rarity": "Common", "dropLocations": here,
                "categories": ["items/utility", "items/utility/consumables", "items/utility/consumables/healkit"]},
    }
    crawl = json.loads(_run_crawl({**CDN_ITEMS, **gear}))
    assert {m["id"] for m in crawl["materials"]} == {"dust", "boots", "psu", "dirk", "torch"}  # uniques stay chance finds
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.items.ingest(crawl)
    groups = {g["group"]: {r[1]: r[2] for r in g["items"]} for g in det.items.picker("polarcap_1")}
    assert groups["Armor"] == {"Water Shipper Heavy Boots": 1} and groups["Vehicle parts"] == {"Buggy PSU Mk5": 1}
    assert groups["Weapons"] == {"Adept Dirk": 1} and groups["Tools"] == {"Welding Torch Mk5": 1}


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_items_nothing_drops_are_listed_with_what_they_are_made_or_recycled_from(tmp_path):
    # live 2026-12-03: "i don't see Deuterium" - refined from Glacial Ice, it drops nowhere
    def recipe(*ids):
        return [{"qualityLevels": [{"ingredients": [{"entity": {"id": i, "name": n}} for i, n in ids]}]}]

    made = {
        "deuterium": {"name": "Deuterium", "rarity": "Common", "categories": ["items/misc", "items/misc/refinedresources"],
                      "recipes": recipe(("glacialice", "Glacial Ice"))},
        "chromiummass": {"name": "Chromium Mass", "rarity": "Common", "categories": ["items/misc/rawresources"],
                         "recycledFrom": [{"id": "chromiumscraps", "name": "Chromium Scraps"}]},  # a map resource
        "chromiumscraps": {"name": "Chromium Scraps", "rarity": "Common", "categories": ["items/misc/rawresources"]},
        "buggyengine_7": {"name": "Chromium Buggy Engine", "rarity": "Common", "categories": ["items/vehicles/buggy/engine"],
                          "recipes": recipe(("chromiumingot", "Chromium Ingot"), ("deuterium", "Deuterium"))},
        "kit": {"name": "Healkit", "rarity": "Common", "categories": ["items/utility/consumables"],
                "recipes": recipe(("plantfiber", "Plant Fiber"))},
        "iceyield": {"name": "Icehound Mining Package", "rarity": "Unique", "categories": ["items/augment/vehicle"],
                     "recipes": recipe(("deuterium", "Deuterium"))},  # every augment is Unique; this one drops nowhere
    }
    crawl = json.loads(_run_crawl({**CDN_ITEMS, **made}))
    assert {m["id"] for m in crawl["materials"]} == {"dust", "deuterium", "chromiummass", "chromiumscraps", "buggyengine_7"}
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.items.ingest(crawl)
    rows = {r[1]: r for g in det.items.picker("polarcap_1") for r in g["items"]}
    assert "Chromium Mass" not in rows  # the Chromium Wreckage nodes give it: a map resource, not an item to loot
    assert (rows["Deuterium"][5], rows["Chromium Scraps"][5], rows["Chromium Buggy Engine"][5]) == ("made", "none", "made")
    assert rows["Diamondine Dust"][5] == ""  # it drops somewhere
    augment = next(g for g in det.items.picker("polarcap_1") if any(r[1] == "Icehound Mining Package" for r in g["items"]))
    assert augment["group"] == "Uniques & schematics" and rows["Icehound Mining Package"][4:] == [False, "made"]
    info = det.items.info("item:buggyengine_7", "polarcap_1")
    assert info["madeFrom"] == [{"key": None, "name": "Chromium Ingot"}, {"key": "item:deuterium", "name": "Deuterium"}]
    assert det.items.info("item:deuterium", "polarcap_1")["madeFrom"] == [{"key": "ice", "name": "Glacial Ice"}]
    session(det, "polarcap_1")
    pose(det, 0, 0, t=1)
    det.ui("resource", "item:deuterium")
    det.compute(2)
    assert "made from Glacial Ice" in det.badge(now=0)


def _dust(*drops) -> dict:
    return {"built": 1, "materials": [{"id": "dust", "name": "Diamondine Dust", "categories": ["items/misc/components"],
                                       "drops": list(drops)}]}


def test_a_tied_layout_guess_is_checked_again_when_a_later_container_decides_it(tmp_path):
    shared = [["deepdesert_1_0" + w, 20_000 * i, 0, 0, "Primitive Container", 0.5, 1, 1] for w in "37" for i in (1, 2, 3)]
    src = ItemSources(tmp_path)
    src.ingest(_dust(*shared, ["deepdesert_1_07", 90_000, 90_000, 0, "Primitive Container", 0.5, 1, 1]))
    seen = [(20_000, 0), (40_000, 0), (60_000, 0)]
    src.layout_for(("deepdesert_1", 7), seen)  # both layouts fit these three
    assert src.layout_for(("deepdesert_1", 7), [*seen, (90_000, 90_000)]) == "deepdesert_1_07"


def test_one_container_listed_twice_for_an_item_counts_as_one_place(tmp_path):
    src = ItemSources(tmp_path)
    src.ingest(_dust(*[["deepdesert_1_07", 50_000, 50_000, 0, "Primitive Container", c, 1, 8] for c in (0.4, 0.8)],
                     ["deepdesert_1_07", 0, 0, 0, "Fallen Shipwreck (PvE Area)", 0.9, 1, 8]))
    [g] = src.picker("deepdesert_1_07")
    assert g["items"][0][2] == 1
    assert [s["count"] for s in src.info("item:dust", "deepdesert_1_07")["sources"] if s["where"] == "fixed"] == [1]
    assert src.elsewhere("item:dust", "survival_1")[0]["places"] == 1


def test_a_cached_item_without_a_name_is_dropped_and_the_settings_page_still_works(tmp_path):
    detector(tmp_path)
    cache = json.loads((tmp_path / "item-sources.json").read_text())
    cache["items"]["noname"] = {"group": "Components", "sold": []}
    (tmp_path / "item-sources.json").write_text(json.dumps(cache))
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    names = [r[1] for g in json.loads(json.dumps(det.snapshot()))["itemGroups"] for r in g["items"]]
    assert names == ["Diamondine Dust"]


def test_a_cached_vendor_row_of_the_wrong_shape_is_dropped_and_the_item_still_shows(tmp_path):
    detector(tmp_path)
    cache = json.loads((tmp_path / "item-sources.json").read_text())
    cache["items"]["t4mysatarilcomponent1"]["sold"].append(["Vendor without a price"])
    (tmp_path / "item-sources.json").write_text(json.dumps(cache))
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.ui("resource", "item:t4mysatarilcomponent1")
    assert [v["name"] for v in det.snapshot()["itemInfo"]["vendors"]] == ["Zoe"]


def test_a_source_without_a_height_is_skipped_and_the_rest_still_rank(tmp_path):
    det = Detector(None, data_dir=tmp_path, min_rescore_s=0)
    det.items.ingest(_dust(["survival_1", 100_000, 0, 0, "Primitive Container", 0.8, 1, 8],
                           ["survival_1", 101_000, 0, None, "Primitive Container", 0.8, 1, 8]))  # the crawl's null z
    session(det, "survival_1")
    pose(det, 10, 0, t=1)
    det.vehicles.set_override("ornithopter")
    det.ui("minimap_toggle", "item:dust")
    det.compute(2)
    dest = det.page_state()["dest"]
    assert dest is not None and round(dest["x"]) == 100_000
