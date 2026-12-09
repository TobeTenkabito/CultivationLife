from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
from types import SimpleNamespace
import xml.etree.ElementTree as ET
from unittest.mock import Mock

import pytest

from cultivation_life.generated_traits import roll, combat_rule
from cultivation_life.generated_event_generation import generate
from cultivation_life.system.generated_loot import generate_rewards
from cultivation_life.system.merchant_commission_system import _formation_designs
from cultivation_life.system.formation_system import formation_config, formation_material_definitions

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def baseline_outputs():
    traits = []
    for kind in ("artifact", "technique"):
        for i in range(64):
            recipe = roll(kind, f"source:{i}")
            traits.append((asdict(recipe), combat_rule(recipe) if kind == "technique" else None) if recipe else None)
    source = dict(world="human", location_id="village", instance_id=None, realm_index=1, layer=1, location_name="山村")
    pool = [dict(kind="item", content_id="spirit_sword", name="灵剑", tier=1)]
    events = [generate(seed, 1, source, pool) for seed in range(24)]
    names = {family: [family] for family in ("technique", "item", "artifact", "treasure", "prefix")}
    rewards = [generate_rewards(300, "human", n, 4, "dao", names) for n in range(24)]
    materials = sorted(formation_material_definitions().values(), key=lambda r: r["id"])[:6]
    designs = _formation_designs(json.dumps(materials, sort_keys=True), json.dumps(formation_config(), sort_keys=True), 1.0)
    assert designs
    return {key: digest(value) for key, value in dict(traits=traits, events=events, rewards=rewards, designs=designs).items()}


def test_source_baseline_outputs():
    # Original entry points on 3939ffb5, including byte-stable recipe IDs and frozen descriptions.
    assert baseline_outputs() == {
        "traits": "905d9ab5dab51790b921a7c32d83f9518adf2a13c5c1f9347a5fa6e5b4fd3b71",
        "events": "5c314bfb887db8b7d4093c97e90496009f30583c4f134ef3c1f3c545565d409a",
        "rewards": "17a3c88f233524fae63eb6a069eef220b71ec92ab0b9f1f939943f4d05efcd11",
        "designs": "993d6e4142fc2d32fc0d35742b6b3a31022dd35780e2f6268447b68996f4bb36",
    }


def test_catalog_algorithms_import_before_game_registry():
    probe = """import sys
from cultivation_life.generators import traits, situations, trial_loot, formation_layouts, event_templates
assert 'cultivation_life.content_registry' not in sys.modules
assert 'cultivation_life.engine' not in sys.modules
"""
    subprocess.run([sys.executable, "-c", probe], cwd=ROOT, check=True)


def test_catalog_resolves_implementations_and_tests_and_guards_domain_boundaries():
    from tools.check_module_dependencies import violations
    from tools.generators import inventory

    rows = inventory()
    assert {"trait.technique", "event.situation", "trial.loot", "formation.design"} <= rows.keys()
    module = "cultivation_life.generators.trial_loot"
    invalid = {"cultivation_life.system.generated_loot", "cultivation_life.content_registry",
               "cultivation_life.engine", "cultivation_life.storage", "cultivation_life.models"}
    dependencies = [(module, target, 1) for target in invalid | {"cultivation_life.generated_loot_schema"}]
    assert {error["target"] for error in violations(dependencies)} == invalid


def test_catalog_failure_and_missing_or_skipped_cases_are_visible():
    from tools.generators import TestResults

    results = TestResults()
    key = "tests/test_example.py::test_generation"
    a, b = key + "[a]", key + "[b]"
    results.pytest_collection_finish(SimpleNamespace(items=[SimpleNamespace(nodeid=n) for n in (a, b)]))
    for node in (a, b):
        for phase in ("setup", "call", "teardown"):
            results.pytest_runtest_logreport(SimpleNamespace(nodeid=node, when=phase, outcome="passed"))
    assert results.passed(key) and not results.passed(key + "_missing")
    for phase, outcome in (("call", "skipped"), ("teardown", "failed")):
        results.cases[b][phase] = outcome
        assert not results.passed(key)
        results.cases[b][phase] = "passed"
    for outcome in ("passed", "skipped"):
        results.pytest_runtest_logreport(SimpleNamespace(nodeid=b, when="call", outcome=outcome,
                                                         wasxfail="expected", passed=outcome == "passed"))
        assert not results.passed(key)


def test_verify_detects_a_deselected_parameter_in_real_pytest(tmp_path, monkeypatch):
    from tools import generators

    monkeypatch.setattr(generators, "ROOT", tmp_path)
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k green")
    (tmp_path / "test_colours.py").write_text(
        "import pytest\n@pytest.mark.parametrize('colour', ['green', 'red'])\n"
        "def test_colours(colour): assert colour == 'green'\n", encoding="utf-8")
    selector = "test_colours.py::test_colours"
    report = tmp_path / "report.json"
    row = dict(id="colours", name="颜色", revision=1, tests=[selector])
    assert generators.verify([row], report) == 1
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["verification_exit"] == 1 and data["pytest_exit"] == 0
    assert not data["generators"][0]["passed"]
    assert data["cases"][selector + "[red]"] == {"collection": "deselected"}
    assert data["cases"][selector + "[green]"]["call"] == "passed"


def test_catalog_rejects_wrong_field_types(tmp_path, monkeypatch):
    from tools import generators

    valid = json.loads(generators.CATALOG.read_text(encoding="utf-8"))["generators"][0]
    catalog = tmp_path / "inventory.json"
    monkeypatch.setattr(generators, "CATALOG", catalog)
    for version, rows in ((True, [valid]), (1, "invalid"), (1, [None]), (1, [dict(valid, id=4)]),
                          (1, [dict(valid, entries=[{}])]), (1, [dict(valid, tests=[False])])):
        catalog.write_text(json.dumps(dict(schema_version=version, generators=rows)), encoding="utf-8")
        with pytest.raises(ValueError):
            generators.inventory()


def test_weighted_event_boundaries_through_both_gameplay_entries(tmp_path):
    from cultivation_life.engine import GameEngine

    engine = GameEngine(ROOT, tmp_path / "saves")
    game = engine.store.load(engine.create_game("问路", "supreme_metal", "dao", 41)["id"])
    game.player.realm_index = 1
    game.player.faction_id = next(key for key, sect in game.sects.items()
                                  if not sect.extinct and engine._faction_meta(game, key)["world"] == game.player.world)
    game.settings["silent_events"] = False
    for faction in (False, True):
        for weights, draw, expected in [([0, 1, 1, 0], 0, "B"), ([0, 1, 1, 0], .5, "C"),
                                        ([0, 1, 1, 0], .99999, "C"), ([0, 0, 0, 0], None, None)]:
            engine.events = [dict(id=key, title=key, body=key, choices=[dict(id="leave", text="离开", effects=[])],
                                  tags=["faction"] if faction else [], weight=weight)
                             for key, weight in zip("ABCD", weights)]
            draws = ([0.] if faction else []) + ([draw] if draw is not None else [])
            rng = Mock()
            rng.random.side_effect = draws
            game.pending_event = None
            if faction:
                assert engine._maybe_faction_event(game, rng) == (expected is not None)
                selected = game.pending_event
            else:
                selected = engine._select_event(game, "cultivate", rng)
            assert (selected["id"] if selected else None) == expected
            assert rng.random.call_count == len(draws)


def test_sage_school_generated_by_actual_annual_hook():
    from cultivation_life.models import GameState, Player
    from cultivation_life.system.sage_system import _advance_sage_society_year, sage_config

    game = GameState("school", 71, Player("林越", "heavenly"), "created", "revision")
    state = {"doctrines": []}
    game.sage_state = {"worlds": {"human": state}}
    _advance_sage_society_year(game, random.Random(71))
    school, = state["doctrines"]
    assert school["id"] == "sage-ai-human-1"
    assert set(school["combo"]) == set(sage_config()["combination_choices"])
    assert all(v in sage_config()["combination_choices"][k] for k, v in school["combo"].items())
    assert school["controller_id"] == school["members"][0]["id"]


def test_organization_defaults_are_stable_before_adoption():
    from cultivation_life.content_registry import TECHNIQUE_CATALOG
    from cultivation_life.system.organization_heritage import snapshot

    entity = SimpleNamespace(heritage={}, world="human", path="dao", id="verification")
    first = snapshot(entity)
    assert first == snapshot(entity) and not entity.heritage
    assert 1 <= len(first["books"]) <= 3 and all(book in TECHNIQUE_CATALOG for book in first["books"])


def test_offline_guixu_builders_compose_in_a_temporary_catalog(monkeypatch, tmp_path):
    from tools import generate_guixu_content
    from scripts import expand_guixu_catalog

    content = tmp_path / "content"
    monkeypatch.setattr(generate_guixu_content, "TARGET", tmp_path)
    monkeypatch.setattr(generate_guixu_content, "CONTENT", content)
    monkeypatch.setattr(expand_guixu_catalog, "CONTENT", content)
    generate_guixu_content.main()
    catalog = content / "guixu_tide.json"
    original = json.loads(catalog.read_text(encoding="utf-8"))["dungeons"]
    expand_guixu_catalog.build()
    expanded = json.loads(catalog.read_text(encoding="utf-8"))["dungeons"]
    assert {r["id"] for r in original} < {r["id"] for r in expanded}
    assert {r["world"] for r in original} == {"human", "spirit"}
    assert {r["world"] for r in expanded} == {"human", "spirit", "demon", "true_demon", "hell", "phantom_underworld"}
    expand_guixu_catalog.build()
    assert expanded == json.loads(catalog.read_text(encoding="utf-8"))["dungeons"]


def test_common_and_upper_manual_compilers_match_installed_definitions():
    for command in (["generate_common_techniques.py"], ["generate_upper_technique_effects.py", "--check"]):
        subprocess.run([sys.executable, str(ROOT / "tools" / command[0]), *command[1:]], cwd=ROOT, check=True)


def test_combat_effects_generate_distinct_repeatable_frames():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        for name in ("domain-motifs", "voisinage-fields", "spell-effects", "tribulation-effects"):
            page.add_script_tag(path=ROOT / "web" / (name + ".js"))
        result = page.evaluate("""() => {
            const canvas = document.createElement('canvas');
            canvas.width = 576;
            canvas.height = 324;
            const ctx = canvas.getContext('2d');
            function frame(variant, time) {
                ctx.clearRect(0, 0, canvas.width, canvas.height);
                const spec = {style: variant.kind, variant: variant.id, settled: true, step: 2};
                TribulationEffects.back(ctx, spec, time, 288);
                TribulationEffects.front(ctx, spec, time, 288);
                return canvas.toDataURL();
            }
            const variants = TribulationEffects.catalog;
            const frames = variants.map(v => frame(v, 1.68));
            const fields = DomainFields.catalog.map(row => {
                const style = DomainFields.compose({outline: row.id, pattern: row.id}, 'observer');
                return DomainFields.pattern(style, 70, 90, 1, .3);
            });
            const motif = {waves: 5, speed: 1, motif: 'flame'};
            return {variants: new Set(frames).size, stable: variants.every((v, i) => frames[i] === frame(v, 1.68)),
                    animated: variants.every((v, i) => frames[i] !== frame(v, .5)),
                    styles: new Set(fields).size, finite: fields.every(Number.isFinite),
                    motif: DomainMotifs.pattern(motif, 70, 90, 1, .3) !== DomainMotifs.pattern(motif, 70, 90, 2, .3)};
        }""")
        browser.close()
    assert result == dict(variants=6, stable=True, animated=True, styles=13, finite=True, motif=True)


def test_map_art_and_layout_tools_generate_readable_outputs(tmp_path, monkeypatch):
    from tools import build_map_artwork

    out = tmp_path / "web/assets/maps"
    monkeypatch.setattr(build_map_artwork, "ROOT", tmp_path)
    monkeypatch.setattr(build_map_artwork, "OUT", out)
    build_map_artwork.build()
    assert {ET.parse(p).getroot().attrib["data-world"] for p in out.glob("*.svg")} == set(build_map_artwork.W)
    assert (tmp_path / "web/map-artwork-data.js").is_file()
    content = tmp_path / "content"
    content.mkdir()
    world = dict(locations=[dict(id=i) for i in "abc"],
                 routes=[{"from": a, "to": b} for a, b in (("a", "b"), ("b", "c"), ("c", "a"))])
    (content / "maps.json").write_text(json.dumps({"worlds": {"sample": world}}), encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "tools/build_atlas_layouts.py")], cwd=tmp_path, check=True)
    data = (tmp_path / "web/map-layouts.js").read_text(encoding="utf-8")
    layout = json.loads(data.split("window.MapLayouts = ", 1)[1].rstrip(";\n"))["sample"]
    assert set(layout["points"]) == set("abc")
    assert {frozenset(e) for e in layout["roads"] + layout["portals"]} == {frozenset(e) for e in ("ab", "bc", "ca")}
