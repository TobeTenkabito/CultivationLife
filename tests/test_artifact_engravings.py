"""A weapon's engraving follows the striking item, independently of learned traits."""
from copy import deepcopy
from dataclasses import replace

import pytest

from cultivation_life import traits
from cultivation_life.content_registry import ITEM_CATALOG
from cultivation_life.models import SectNpc
from cultivation_life.rules import add_item, public_catalog_entry, remove_item
from cultivation_life.system import trait_study
from cultivation_life.system.combat.contracts import Combatant, resolve_source
from cultivation_life.system.combat.trials import dump_battle, load_battle
from cultivation_life.system.combat.voisinages import VoisinageBattle
from cultivation_life.system.combat_loadout import npc_attribute_sources, player_attributes, project_loadout
from cultivation_life.system.natal_binding import bind_standard
from cultivation_life.trait_repertoires import ENGRAVINGS, REPERTOIRES
from test_trait_lineages import game_with_player
from test_trait_mechanics import begin, duel, end, fighter
from test_voisinage_effects import actor, caster, domain


@pytest.mark.parametrize("item,own,ward,expected", [
    ("spirit_sword", "metal", None, {"metal": .75, "water": .25}),
    ("soul_lamp", "yin", "earth", {"yin": .7, "wood": .3}),
    ("guixu_canghai_equipment_10", "water", "water", {"water": .75, "earth": .25}),
    ("thunder_plume_talisman", "thunder", "wind", {"thunder": .5, "fire": .5}),
    ("guixu_canghai_equipment_03", "water", "wood", {"water": .35, "metal": .65}),
    ("guixu_bloodriver_equipment_03", "yin", None, {"metal": .5, "yin": .5}),
    ("guixu_monster_realm_equipment_01", "earth", None, {"water": .3, "earth": .7}),
    ("soul_banner", "wind", None, {"yin": .5, "wind": .5}),
    ("yuanhe_five_poles_mountain", "earth", "wood", {"earth": .5, "metal": .5}),
    ("guixu_nether_equipment_02", "thunder", "water", {"thunder": .3, "water": .7}),
    ("guixu_asura_equipment_01", "fire", None, {"fire": 1.}),
    ("mystic_heaven_sword", "wood", None, {"metal": .25, "wood": .75}),
])
def test_each_engraving_changes_its_own_weapon_and_matches_learned_effect(item, own, ward, expected):
    game = game_with_player()
    add_item(game.player, item)
    setup = player_attributes(game)
    profile = setup["attacks"]["artifact"]["profile"]
    raw = dict(profile)
    key = ENGRAVINGS[item]
    for personal in ([], [key]):
        result = traits.attack_components(profile, item, dict(setup, traits=personal), ward, [], own)
        assert {k: v["share"] for k, v in result.items()} == pytest.approx(expected)
    other = traits.attack_components(profile, "another-attack", setup, ward, [], own)
    assert {k: v["share"] for k, v in other.items()} == raw == profile
    offer = public_catalog_entry(dict(kind="item", content_id=item, description=""))
    assert REPERTOIRES[key].name in offer["description"]
    assert public_catalog_entry(offer)["description"] == offer["description"]
    assert not traits.active(game.player)


def test_player_and_npc_engraving_requires_the_actual_unrestricted_attack_after_resume():
    game = game_with_player()
    add_item(game.player, "spirit_sword")
    foe = SectNpc("rival", "杨阔", "", 3, 1, 30, 150, combat_artifact_id="spirit_sword")
    sources = [project_loadout(game, game.player, player=True), npc_attribute_sources([(foe, 100)], [], {})[foe.id]]
    battle = VoisinageBattle([Combatant(k, k, side, 100, resolve_source({}, {}, source))
                              for k, side, source in zip(("player", foe.id), ("player", "enemy"), sources)])
    for b in (battle, load_battle(deepcopy(dump_battle(battle)))):
        begin(b, 1)
        b.ordinary_damage(.1, .1)
        assert {row["source"] for row in b.attribute_hits} == {"player", foe.id}
        assert all(row["components"]["water"]["share"] == .25 for row in b.attribute_hits)
        end(b)
        begin(b, 2)
        b.units[foe.id].controls["artifact"] = "player"
        b.ordinary_damage(.1, .1)
        blocked = next(row for row in reversed(b.attribute_hits) if row["source"] == foe.id)
        assert set(blocked["components"]) == {"physical"}


def test_refined_and_bound_source_keep_the_engraving_and_can_teach_its_personal_counterpart():
    game = game_with_player()
    p = game.player
    item = "guixu_bloodriver_equipment_03"
    refined = replace(ITEM_CATALOG[item], id="refined-blade", artifact_origin_id=item)
    add_item(p, refined)
    for bound in (False, True):
        if bound:
            bind_standard(game, refined.id)
        setup = player_attributes(game)
        strike = setup["attacks"]["artifact"]
        assert (strike["id"], strike["artifact_origin_id"]) == (refined.id, item)
        parts = traits.attack_components(strike["profile"], refined.id, setup, None, [], "yin")
        assert parts["yin"]["share"] == pytest.approx(.5)
        assert trait_study.available_sources(game, p)["artifact:" + item] == ENGRAVINGS[item]
        assert not traits.active(p)
    trait_study.study(game, p, "artifact:" + item)
    assert traits.active(p) == {"night_scabbard": ["artifact:" + item]}


def test_engraving_precedes_different_personal_weave_and_leaves_with_its_weapon():
    game = game_with_player()
    add_item(game.player, "spirit_sword")
    traits.mastery(game.player, REPERTOIRES["washed_ingot"].book)
    setup = player_attributes(game)
    parts = traits.attack_components({"metal": 1.}, "spirit_sword", setup, None, [], "metal")
    assert {k: v["share"] for k, v in parts.items()} == {"metal": .5, "water": .5}
    remove_item(game.player, "spirit_sword")
    parts = traits.attack_components({"metal": 1.}, None, player_attributes(game), None, [], "metal")
    assert set(parts) == {"metal"}


def test_two_cleanses_cannot_spend_the_same_enemy_debuff_twice():
    battle = duel("reed_screen", "votive_knot", enemy=("vine_coil",))
    begin(battle, 1)
    battle.ordinary_damage(.02, .02)
    end(battle)
    factors, _ = begin(battle, 2)
    assert factors["player"]["mobility"] == 1.
    assert factors["player"]["sense"] == pytest.approx(.85)
    assert not any("系愿长明" in row for row in battle.frame.events)


def test_sealed_scabbard_weakens_both_sides_then_releases_one_strike():
    battle = duel("scabbard_truce")
    for n, expected in [(1, (.035, .035)), (2, (.07, .05)), (3, (.05, .05))]:
        begin(battle, n)
        assert battle.ordinary_damage(.05, .05) == pytest.approx(expected)
        end(battle)


def test_real_artifact_study_for_both_sides_and_ally_can_cash_its_mark():
    game = game_with_player()
    item = "empty_heaven_mirror"
    source = "artifact:" + item
    npc = SectNpc("ally", "阮安", "", 3, 1, 30, 150, combat_artifact_id=item)
    add_item(game.player, item)
    for owner in (npc, game.player):
        assert any(row["id"] == source and row["allowed"] for row in trait_study.options(game, owner))
        trait_study.study(game, owner, source)
    remove_item(game.player, item)
    npc.combat_artifact_id = None
    assert source not in trait_study.available_sources(game, game.player)
    assert source not in trait_study.available_sources(game, npc)
    source_npc = npc_attribute_sources([(npc, 100)], [], {})[npc.id]
    witness = Combatant(npc.id, npc.name, "player", 100, resolve_source({}, {}, source_npc))
    battle = VoisinageBattle([witness, fighter("player", "player"), fighter("foe", "enemy")])
    begin(battle, 1)
    battle.ordinary_damage(.04, 0)
    end(battle)
    battle.units[npc.id].escaped = True
    begin(battle, 2)
    assert battle.ordinary_damage(.04, 0)[0] == pytest.approx(.02 * 1.3)


def test_furnace_deposit_pays_opening_and_redeems_exactly_two_upkeeps():
    rules = fighter("player", "player", "bellows_deposit").capabilities.semantic_rules
    caps = caster(domain(opening_cost=10, upkeep_cost=10), stance="protect", semantic_rules=rules)
    battle = VoisinageBattle([actor("player", "player", caps), actor("foe", "enemy")])
    for n, remaining in enumerate([78., 71., 64., 54.], 1):
        begin(battle, n)
        assert battle.units["player"].current == pytest.approx(remaining)
        end(battle)
