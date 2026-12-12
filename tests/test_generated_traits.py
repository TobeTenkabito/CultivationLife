import copy
import json
from dataclasses import asdict

import pytest

from cultivation_life import traits
from cultivation_life.combat_semantics import parse_rules
from cultivation_life.content_registry import ITEM_CATALOG, TECHNIQUE_CATALOG, source_trait
from cultivation_life.generated_traits import combat_rule, roll
from cultivation_life.models import GameState, Item, Player, Technique
from cultivation_life.rules import acquire_technique, add_item, add_technique_copy, learn_technique, upgrade_known_technique
from cultivation_life.system import generated_loot, trait_study
from cultivation_life.system.combat.contracts import Combatant, resolve_source
from cultivation_life.system.combat.trials import dump_battle, load_battle
from cultivation_life.system.combat.voisinages import VoisinageBattle
from cultivation_life.system.combat_loadout import player_attributes, project_loadout
from cultivation_life.system.dungeons import rewards, study
from cultivation_life.trait_combat_schema import validate_snapshot


def game():
    return GameState("traits", 17, Player("方渡", "supreme_water", realm_index=1, opportunity=5000), "created", "revision")


def test_distribution_names_catalog_exclusion_and_all_rule_combinations():
    for kind, catalog, minimum in (("technique", TECHNIQUE_CATALOG, 800), ("artifact", ITEM_CATALOG, 500)):
        assert all(source_trait(kind, key) is None for key in catalog)
        hits = [r for i in range(10000) if (r := source_trait(kind, f"test:{i}"))]
        assert 3250 < len(hits) < 3750
        assert len({r.name for r in hits}) > minimum
        assert not any("抱朴" in r.name for r in hits)
        assert {r.rarity for r in hits} == set("绿蓝紫橙")
        if kind == "technique":
            recipes = {(r.trigger, r.effect): r for r in hits}
            assert len(recipes) == 9
            for r in recipes.values():
                parse_rules([combat_rule(r)])
    assert source_trait("technique", Technique.id) is None


def test_dungeon_manual_study_threshold_wash_and_save():
    g = game()
    g.dungeon_state["manuals"] = {}
    key = "dungeon:test:1"
    recipe = source_trait("technique", key)
    assert (recipe.name, recipe.key, recipe.threshold) == ("疏影回身", "insight_v1_30120ca5c254c855abbf", 3)
    book = Technique(id=key, name="渡江步谱")
    reward = dict(kind="technique", book=asdict(book), fused=False, name=book.name)
    rewards.grant(g, reward)
    assert "Lv.3" in g.player.inventory[-1].description
    assert not traits.active(g.player)
    rewards.learn(g, key)
    for level in (2, 3):
        study.start(g, key)
        study.finish(g, study.begin(g))
        assert (recipe.key in traits.active(g.player)) == (level == 3)
    assert not acquire_technique(g.player, book)
    assert traits.public(g.player)[0]["sources"] == [key]
    saved = Player.from_dict(json.loads(json.dumps(g.player.to_dict())))
    traits.wash(saved, recipe.key)
    add_technique_copy(saved, saved.known_techniques[0])
    upgrade_known_technique(saved, key)
    assert not traits.active(saved)
    assert traits.mastery(saved, key)
    assert traits.active(saved) == {recipe.key: [key]}
    with pytest.raises(ValueError):
        traits.validate({"owned": {recipe.key: ["先天"]}})


def test_transmitted_dungeon_manual_uses_the_students_own_level_and_mastery():
    from cultivation_life.models import SectNpc
    from cultivation_life.system import npc_techniques
    g = game()
    book = Technique(id="dungeon:test:1", name="渡江步谱")
    g.dungeon_state["manuals"] = {}
    rewards.grant(g, dict(kind="technique", book=asdict(book), fused=False, name=book.name))
    rewards.learn(g, book.id)
    student = SectNpc("student", "方青", "", 2, 1, 30, 180, trait_state={})
    recipe = source_trait("technique", book.id)
    npc_techniques.learn(student, book, recipe.threshold - 1, "main")
    assert npc_techniques.public(g, student)[0]["name"] == book.name
    assert not traits.active(student) and not trait_study.available_sources(g, student)
    npc_techniques.learn(student, book, recipe.threshold, "main")
    student = SectNpc.from_dict(student.to_dict())
    assert traits.active(student) == {recipe.key: [book.id]}
    assert not traits.active(g.player)
    traits.wash(student, recipe.key)
    npc_techniques.learn(student, book, 9, "main")
    assert not traits.active(student)
    student.trait_state = {}
    trait_study.study(g, student, book.id)
    assert traits.active(student) == {recipe.key: [book.id]}


def test_legacy_qualified_book_and_non_catalog_dlc_use_same_source():
    g = game()
    key = next(f"RELIC_{i}" for i in range(100) if source_trait("technique", f"RELIC_{i}"))
    r = source_trait("technique", key)
    generated_loot.grant(g, dict(kind="technique", content_id=key, name="泉声谱", tier=1,
        roll=dict(family="technique", quality="极品", path="dao",
                  stats=dict(hp_bonus=1, mp_bonus=1, combat_bonus=1, opportunity_bonus=1))))
    assert not trait_study.options(g, g.player)
    with pytest.raises(ValueError):
        trait_study.study(g, g.player, key)
    # A structure-13 character who already trained the book before this feature.
    g.player.known_techniques[0].level = r.threshold
    assert trait_study.options(g, g.player)[0]["source"] == "泉声谱"
    trait_study.study(g, g.player, key)
    assert traits.active(g.player) == {r.key: [key]}


def test_generated_lost_initiative_step_works_once_and_survives_battle_resume():
    g = game()
    learn_technique(g.player, Technique(id="dungeon:test:1", level=4))
    caps = resolve_source({}, {}, project_loadout(g, g.player, player=True))
    battle = VoisinageBattle([Combatant("player", "甲", "player", 100, caps),
                              Combatant("enemy", "乙", "enemy", 100, resolve_source({}, {}))])
    def begin(b, n):
        b.begin_round(n, player_condition=1, enemy_condition=1, player_mp=1, enemy_mp=1)
        value = b.semantic_ordinary_start()["player"]["mobility"]
        b.semantic_initiative(False)
        b.ordinary_damage(.03, .03)
        b.finish_round(player_mp=1, enemy_mp=1)
        return value
    assert begin(battle, 1) == 1
    for b in (battle, load_battle(json.loads(json.dumps(dump_battle(battle))))):
        assert begin(b, 2) == pytest.approx(1.20)
        assert begin(b, 3) == 1


def test_generated_recovery_waits_for_matching_round_end():
    key = next(str(i) for i in range(1000) if (r := source_trait("technique", str(i)))
               and r.trigger == 2 and r.effect == 1)
    g = game()
    learn_technique(g.player, Technique(id=key, level=9))
    caps = resolve_source({}, {}, project_loadout(g, g.player, player=True))
    battle = VoisinageBattle([Combatant("player", "甲", "player", 100, caps),
                              Combatant("enemy", "乙", "enemy", 100, resolve_source({}, {}))])
    unit = battle.units["player"]
    unit.body = .5
    for n, damage in enumerate((0., .05), 1):
        battle.begin_round(n, player_condition=1, enemy_condition=1, player_mp=1, enemy_mp=1)
        battle.semantic_ordinary_start()
        battle.semantic_initiative(True)
        battle.ordinary_damage(.05, damage)
        before = unit.body
        battle.finish_round(player_mp=1, enemy_mp=1)
        assert unit.body == pytest.approx(before + (.03 if damage else 0))


@pytest.mark.parametrize("effect", range(4))
def test_crafted_dlc_artifact_only_weaves_its_own_attack(effect):
    g = game()
    key = next(f"RELIC_{i}" for i in range(200) if (r := roll("artifact", f"RELIC_{i}")) and r.effect == effect)
    recipe = source_trait("artifact", key)
    generated_loot.grant(g, dict(kind="item", content_id=key, name="玄镜", tier=1,
        damage_profile={"physical": 1.}, roll=dict(family="artifact", quality="极品", path="dao", stats=dict(combat_power=10))))
    setup = validate_snapshot(player_attributes(g))
    assert setup["attacks"]["artifact"]["engraving"] == recipe.key
    def shares(identity, ward, own, defenders=()):
        parts = traits.attack_components({"physical": 1.}, identity, setup, ward, defenders, own)
        return {e: row["share"] for e, row in parts.items()}
    assert shares("other", "metal", "water") == {"physical": 1.}
    if effect == 0:
        assert shares(key, None, None) == pytest.approx({"physical": .7, **dict.fromkeys(recipe.elements, .15)})
    elif effect == 1:
        assert shares(key, None, None) == {"physical": 1.}
        assert shares(key, None, "water") == pytest.approx({"physical": .7, "water": .3})
    elif effect == 2:
        assert shares(key, None, None) == pytest.approx({"physical": .7, recipe.elements[0]: .3})
        from cultivation_life.generated_traits import engraved_profile
        switched = engraved_profile(recipe, {"physical": 1.}, None, None, lambda e: .2 if e == recipe.elements[0] else 0.)
        assert switched == pytest.approx({"physical": .7, recipe.elements[1]: .3})
    else:
        assert shares(key, None, None) == {"physical": 1.}
        assert shares(key, "metal", None) == pytest.approx({"physical": .7, "fire": .3})
    forged = copy.deepcopy(setup)
    forged["attacks"]["artifact"]["engraving"] += "x"
    with pytest.raises(ValueError):
        validate_snapshot(forged)


def test_ordinary_artifact_uses_original_identity_after_refinement():
    g = game()
    key = "RELIC_0"
    item = Item(id="refined:copy", artifact_origin_id=key, name="新铸玄镜", tags=["equipment"])
    add_item(g.player, item)
    attack = player_attributes(g)["attacks"]["artifact"]
    assert attack["engraving"] == source_trait("artifact", key).key
    g.player.inventory[0].artifact_origin_id = "green_bamboo_sword"
    assert "engraving" not in player_attributes(g)["attacks"]["artifact"]


def test_physical_weapon_without_other_powers_keeps_engraving_in_actual_battle_source():
    from cultivation_life.system.doctrine.provider import battle_sources
    g = game()
    add_item(g.player, Item(id="RELIC_22", name="玄镜", tags=["equipment"], damage_profile={"physical": 1.}))
    setup = player_attributes(g)
    assert not setup["ward"] and not setup["traits"]
    source = battle_sources(g, {"player": g.player}).get("player")
    assert source is not None
    caps = resolve_source({}, {}, source)
    battle = VoisinageBattle([Combatant("player", "甲", "player", 100, caps),
                              Combatant("enemy", "乙", "enemy", 100, resolve_source({}, {}))])
    for b in (battle, load_battle(dump_battle(battle))):
        b.ordinary_attribute_scale("player", .1)
        assert b.attribute_hits[-1]["components"]["physical"]["share"] == pytest.approx(.7)


def test_background_npc_battle_uses_a_physical_engraving_without_other_powers():
    import random
    from cultivation_life.models import SectNpc
    from cultivation_life.content_registry import WORLD_SYSTEMS
    from cultivation_life.system.combat.npc_battle import resolve_npc_engagement
    g = game()
    a, b = (SectNpc(key, key, "", 3, 1, 32, 150) for key in ("a", "b"))
    source = project_loadout(g, a, tianji_artifacts=[dict(id="RELIC_22", name="玄镜", damage_profile={"physical": 1.})])
    result = resolve_npc_engagement([(a, 100)], [(b, 100)], WORLD_SYSTEMS["transcendent_combat"],
                                    random.Random(19), sources={a.id: source}, max_rounds=1)
    hit = next(h for h in result.rounds[0]["voisinage"]["attribute_hits"] if h["source"] == a.id)
    assert hit["components"]["physical"]["share"] == pytest.approx(.7)


def test_technique_sharing_an_artifacts_id_does_not_borrow_its_engraving():
    g = game()
    key = "RELIC_22"
    book = Technique(id=key, name="照镜诀", combat_bonus=10, damage_profile={"physical": 1.})
    g.player.technique = book
    add_item(g.player, Item(id=key, name="玄镜", tags=["equipment"], damage_profile={"physical": 1.}))
    caps = resolve_source({}, {}, project_loadout(g, g.player, player=True))
    battle = VoisinageBattle([Combatant("player", "甲", "player", 100, caps),
                              Combatant("enemy", "乙", "enemy", 100, resolve_source({}, {}))])
    for b in (battle, load_battle(dump_battle(battle))):
        for forced in (asdict(book), None):
            b.attribute_damage("player", "enemy", .1, book=forced)
            hit = b.attribute_hits[-1]
            assert hit["name"] == book.name
            assert set(hit["components"]) == {"physical"}
        b.units["player"].controls["technique"] = "enemy"
        b.attribute_damage("player", "enemy", .1)
        assert b.attribute_hits[-1]["components"]["physical"]["share"] == pytest.approx(.7)


@pytest.mark.parametrize("enabled,equipped", [(True, False), (False, True), (True, True)])
def test_bound_tianji_only_projects_engraving_and_ward_when_active(monkeypatch, enabled, equipped):
    from cultivation_life.content_registry import WORLD_SYSTEMS
    from cultivation_life.system.crafting_system import store_crafted_artifact
    g = game()
    key = "RELIC_22"
    monkeypatch.setitem(WORLD_SYSTEMS, "tianji_artifacts", dict(enabled=enabled, artifact_count=100))
    store_crafted_artifact(g.player, dict(id=key, name="玄镜", actual_stats={"combat_power": 5},
                                          damage_profile={"water": 1.}, tianji={"kind": "true_body"}))
    g.natal_artifact = dict(item_id=key, crafted_artifact_id=key, name="本命玄镜")
    if equipped:
        g.player.equipped_crafted_artifact_ids.append(key)
    attrs = player_attributes(g)
    if enabled and equipped:
        assert attrs["attacks"]["artifact"]["engraving"] == roll("artifact", key).key
        assert attrs["ward"] == "water"
    else:
        assert "artifact" not in attrs["attacks"] and not attrs["wards"]


def test_save_and_snapshot_reject_simultaneous_generated_traits_from_same_family():
    g = game()
    first, second = "dungeon:test:0", "dungeon:test:2"
    for key in (first, second):
        learn_technique(g.player, Technique(id=key, level=9))
    old, new = (roll("technique", key).key for key in (first, second))
    assert set(traits.active(g.player)) == {new}
    saved = g.player.to_dict()
    saved["trait_state"]["owned"][old] = [first]
    with pytest.raises(ValueError):
        Player.from_dict(saved)
    snapshot = player_attributes(g)
    for duplicate in (old, new):
        with pytest.raises(ValueError):
            validate_snapshot(dict(snapshot, traits=[new, duplicate]))


@pytest.mark.parametrize("trigger", range(3))
@pytest.mark.parametrize("effect", range(3))
def test_each_generated_rule_requires_its_own_combat_event(trigger, effect):
    key = next(f"book:{i}" for i in range(2000) if (r := roll("technique", f"book:{i}"))
               and (r.trigger, r.effect, r.rank) == (trigger, effect, 1))
    g = game()
    learn_technique(g.player, Technique(id=key, level=3))
    caps = resolve_source({}, {}, project_loadout(g, g.player, player=True))
    for qualifies in (False, True):
        battle = VoisinageBattle([Combatant("player", "甲", "player", 100, caps),
                                  Combatant("enemy", "乙", "enemy", 100, resolve_source({}, {}))])
        unit = battle.units["player"]
        unit.body = .5
        battle.begin_round(1, player_condition=1, enemy_condition=1, player_mp=1, enemy_mp=1)
        battle.semantic_ordinary_start()
        battle.semantic_initiative(not (qualifies and trigger == 0))
        battle.ordinary_damage(.04 if qualifies and trigger == 1 else 0,
                               .04 if qualifies and trigger == 2 else 0)
        before = unit.body
        battle.finish_round(player_mp=1, enemy_mp=1)
        assert unit.body - before == pytest.approx(.03 if qualifies and effect == 1 else 0)
        battle.begin_round(2, player_condition=1, enemy_condition=1, player_mp=1, enemy_mp=1)
        speed = battle.semantic_ordinary_start()["player"]["mobility"]
        battle.semantic_initiative(True)
        loss, _ = battle.ordinary_damage(.04, 0)
        assert speed == pytest.approx(1.2 if qualifies and effect == 0 else 1.)
        assert loss == pytest.approx(.046 if qualifies and effect == 2 else .04)


def test_installed_dlc_relic_cannot_gain_an_engraving_when_disabled(monkeypatch):
    key = "true_spirit_origin_bone"
    assert roll("artifact", key)
    monkeypatch.delitem(ITEM_CATALOG, key, raising=False)
    g = game()
    add_item(g.player, Item(id=key, name="真灵源骨", tags=["equipment"]))
    assert source_trait("artifact", key) is None
    assert "engraving" not in player_attributes(g)["attacks"]["artifact"]


def test_save_rejects_generated_mastery_from_a_preset_book():
    key = next(k for k in TECHNIQUE_CATALOG if roll("technique", k))
    recipe = roll("technique", key)
    saved = game().player.to_dict()
    saved["trait_state"] = {"owned": {recipe.key: [key]}, "mastery": {key: recipe.key}}
    with pytest.raises(ValueError):
        Player.from_dict(saved)


def test_catalog_alias_uses_the_same_preset_exclusion_as_its_current_name():
    from cultivation_life.content_identifiers import LEGACY_CONTENT_IDS
    aliases = [old for old, new in LEGACY_CONTENT_IDS.items()
               if new in TECHNIQUE_CATALOG and roll("technique", old)]
    assert aliases
    assert all(source_trait("technique", old) is None for old in aliases)


def test_standalone_snapshot_reader_excludes_compiled_preset_items(monkeypatch):
    from cultivation_life import trait_sources
    key = "landscape_whale_song"
    assert key in ITEM_CATALOG and roll("artifact", key)
    monkeypatch.setitem(trait_sources._active, "artifact", {})
    assert source_trait("artifact", key) is None
    assert source_trait("artifact", "RELIC_22") == roll("artifact", "RELIC_22")


def test_equal_power_battle_source_survives_json_key_reordering():
    g = game()
    g.player.technique = Technique(id="water_manual", name="听潮诀", damage_profile={"water": 1.})
    add_item(g.player, Item(id="RELIC_22", name="玄镜", tags=["equipment"], damage_profile={"physical": 1.}))
    caps = resolve_source({}, {}, project_loadout(g, g.player, player=True))
    battle = VoisinageBattle([Combatant("player", "甲", "player", 100, caps),
                              Combatant("enemy", "乙", "enemy", 100, resolve_source({}, {}))])
    for b in (battle, load_battle(json.loads(json.dumps(dump_battle(battle), sort_keys=True)))):
        b.ordinary_attribute_scale("player", .1)
        assert b.attribute_hits[-1]["name"] == "听潮诀"
        assert set(b.attribute_hits[-1]["components"]) == {"water"}


@pytest.mark.parametrize("bad", ["tier", "wards", "ward_sources", "missing_id", "null_id", "preset"])
def test_invalid_engraved_battle_snapshot_reports_a_validation_error(bad):
    g = game()
    add_item(g.player, Item(id="RELIC_22", name="玄镜", tags=["equipment"], damage_profile={"water": 1.}))
    caps = resolve_source({}, {}, project_loadout(g, g.player, player=True))
    battle = VoisinageBattle([Combatant("player", "甲", "player", 100, caps),
                              Combatant("enemy", "乙", "enemy", 100, resolve_source({}, {}))])
    stored = dump_battle(battle)
    snapshot = stored["units"][0]["capabilities"]["attributes"]
    entry = snapshot["attacks"]["artifact"]
    if bad == "tier":
        entry["tier"] = True
    elif bad == "wards":
        snapshot["wards"] = [{}]
    elif bad == "ward_sources":
        snapshot["ward_sources"]["water"] = [["artifact"]]
    elif bad == "missing_id":
        del entry["id"]
    elif bad == "null_id":
        entry.update(id=None, artifact_origin_id="RELIC_22")
    else:
        key = "true_spirit_origin_bone"
        entry.update(id=key, engraving=roll("artifact", key).key)
    with pytest.raises(ValueError):
        load_battle(json.loads(json.dumps(stored)))


def test_multi_target_exchange_spends_one_trait_charge_per_round_after_resume():
    key, recipe = next((f"many:{i}", r) for i in range(1000) if (r := roll("technique", f"many:{i}"))
                       and (r.trigger, r.effect, r.rank) == (1, 0, 2))
    g = game()
    learn_technique(g.player, Technique(id=key, level=9))
    caps = resolve_source({}, {}, project_loadout(g, g.player, player=True))
    bare = resolve_source({}, {})
    battle = VoisinageBattle([Combatant("player", "甲", "player", 100, caps),
                              Combatant("left", "乙", "enemy", 100, bare),
                              Combatant("right", "丙", "enemy", 100, bare)])
    for turn in range(1, 5):
        battle.begin_round(turn, player_condition=1, enemy_condition=1, player_mp=1, enemy_mp=1)
        mobility = battle.semantic_ordinary_start()["player"]["mobility"]
        assert mobility == pytest.approx(1.2 if turn in (2, 3) else 1)
        battle.semantic_initiative(True)
        before = {key: battle.units[key].vitality for key in ("left", "right")}
        battle.ordinary_damage(.04, 0)
        assert all(battle.units[key].vitality < hp for key, hp in before.items())
        battle.finish_round(player_mp=1, enemy_mp=1)
        used = battle.semantics.usage[battle.semantics.key("player", "特质·" + recipe.name, recipe.name)]
        assert used["count"] == 1 and used["total"] == min(turn, 2)
        battle = load_battle(json.loads(json.dumps(dump_battle(battle))))


def test_missing_preset_trait_source_uses_saved_name_or_public_label(monkeypatch):
    from cultivation_life.models import SectNpc
    from cultivation_life.system.npc_trait_view import known_profile
    g = game()
    g.player.divine_sense_rank = 99
    npc = SectNpc("student", "林澜", "", 3, 1, 32, 180, world=g.player.world)
    source = "artifact:soul_lamp"
    assert traits.grant(npc.trait_state, traits.ARTIFACT_TRAITS["soul_lamp"], source)
    add_item(g.player, Item(id="soul_lamp", name="归魂灯·A"))
    monkeypatch.delitem(ITEM_CATALOG, "soul_lamp")
    assert known_profile(g, npc)["traits"][0]["source_names"] == ["法宝传承"]
    assert trait_study.source_name(g, g.player, source) == "归魂灯·A"
    assert trait_study.source_name(g, npc, "forgotten_manual_01") == "功法传承"
