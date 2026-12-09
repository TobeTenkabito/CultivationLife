from __future__ import annotations

import copy
import random
from pathlib import Path

import pytest

from cultivation_life.engine import GameEngine
from cultivation_life.monster_bloodline_rules import validate_generated_trait
from cultivation_life.system.crafting_system import (
    active_crafted_artifacts, effective_artifact_combat_bonus,
    tianji_world_combat_power_cap,
)


@pytest.fixture()
def tianji_game(tmp_path: Path) -> tuple[GameEngine, str]:
    engine = GameEngine(Path(__file__).parents[1], tmp_path / "saves")
    created = engine.create_game("神机试锋", "supreme_metal", "dao", seed=86420)
    return engine, created["id"]


def test_generation_is_exact_sorted_deterministic_and_base_world_only(tmp_path: Path) -> None:
    first = GameEngine(Path(__file__).parents[1], tmp_path / "first")
    second = GameEngine(Path(__file__).parents[1], tmp_path / "second")
    first_id = first.create_game("甲", "supreme_metal", "dao", seed=99117)["id"]
    second_id = second.create_game("乙", "supreme_metal", "dao", seed=99117)["id"]
    a = first.store.load(first_id).tianji_state
    b = second.store.load(second_id).tianji_state
    assert len(a["artifacts"]) == 100
    assert len(a["materials"]) == 48
    assert len({row["name"] for row in a["artifacts"]}) == 100
    assert len({row["name"][:4] for row in a["artifacts"]}) == 100
    assert len({row["name"] for row in a["materials"]}) == 48
    assert [row["base_combat_power"] for row in a["artifacts"]] == sorted(
        (row["base_combat_power"] for row in a["artifacts"]), reverse=True,
    )
    assert a["artifacts"] == b["artifacts"]
    assert a["materials"] == b["materials"]
    assert {row["origin_world"] for row in a["artifacts"]} <= {
        "human", "demon", "spirit", "true_demon", "hell", "celestial", "asura", "monster_realm", "phantom_underworld", "nether", "reincarnation",
    }
    assert max(len(artifact["effects"]) for artifact in a["artifacts"]) > 3
    generated_schedules: set[str] = set()
    generated_condition_counts: set[int] = set()
    buff_names: list[str] = []
    for artifact in a["artifacts"]:
        effects = artifact["effects"]
        buff_names.extend(str(effect["name"]) for effect in effects)
        assert "rule" not in effects[0]
        assert all("rule" in effect for effect in effects[1:])
        assert all("complexity" not in effect for effect in effects)
        for effect in effects[1:]:
            assert not validate_generated_trait(effect["rule"])
            generated_schedules.add(effect["rule"]["schedule"])
            generated_condition_counts.add(len(effect["rule"]["conditions"]))
    assert {
        "first", "second", "third", "fourth", "last", "first_two", "first_three",
        "random", "random_two", "first_and_last",
    } <= generated_schedules
    assert {1, 2, 3} <= generated_condition_counts
    assert len(set(buff_names)) >= 100
    assert any("·" in name for name in buff_names)


def test_ranking_cannot_directly_purchase_or_study_intelligence(
    tianji_game: tuple[GameEngine, str],
) -> None:
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    artifact_id = game.tianji_state["artifacts"][0]["id"]
    before = dict(game.tianji_state["knowledge"])
    with pytest.raises(ValueError, match="未知神机操作"):
        engine.tianji_action(game_id, "study", artifact_id)
    assert engine.store.load(game_id).tianji_state["knowledge"] == before
    source = (Path(__file__).parents[1] / "web" / "app.js").read_text(encoding="utf-8")
    assert "推演情报" not in source
    assert "参悟更深情报" not in source


def test_low_probability_action_event_advances_one_intelligence_level(
    tianji_game: tuple[GameEngine, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    game.player.realm_index = 8
    settings = engine._tianji_config()["intelligence_events"]
    assert set(settings["event_pool"]) == {"1", "2", "3", "4", "5"}
    assert all(len(rows) >= 6 for rows in settings["event_pool"].values())
    monkeypatch.setitem(settings, "chance_per_action_unit", 1.0)
    news = engine._maybe_tianji_intelligence_event(game, random.Random(731))
    assert news and "情报提升至 Lv1" in news
    assert sum(game.tianji_state["knowledge"].values()) == 1
    assert game.history[-1].event_id == "SYS_TIANJI_INTELLIGENCE"
    assert game.history[-1].title in {row["title"] for row in settings["event_pool"]["1"]}


def test_real_npc_conversation_can_reveal_intelligence(tianji_game: tuple[GameEngine, str]) -> None:
    engine, game_id = tianji_game
    game = engine.store.load(game_id)

    class CertainClue(random.Random):
        def random(self) -> float:
            return 0.0

        def choice(self, seq):
            return seq[0]

    text = engine._tianji_npc_conversation_clue(game, "passing-cultivator", CertainClue())
    assert "情报提升至 Lv1" in text
    assert sum(game.tianji_state["knowledge"].values()) == 1


def test_public_effects_use_chinese_attribute_names_and_conditions(tianji_game: tuple[GameEngine, str]) -> None:
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    artifact = next(row for row in game.tianji_state["artifacts"] if len(row["effects"]) > 1)
    game.tianji_state["knowledge"][artifact["id"]] = 2
    engine.store.save(game)
    shown = next(
        row for row in engine.get_game(game_id)["tianji_artifacts"]["artifacts"]
        if row["id"] == artifact["id"]
    )
    descriptions = "".join(effect["description"] for effect in shown["effects"])
    assert shown["gameplay_tendency"]
    assert shown["effect_groups"]["foundation"]
    assert shown["effect_groups"]["core"]
    assert all(
        token not in descriptions
        for token in ("might", "guard", "mobility", "sense", "sustain", "breach", "max_hp", "max_mp")
    )
    assert all("complexity" not in effect for effect in shown["effects"])
    assert all("简式" not in effect["description"] and "复式" not in effect["description"] for effect in shown["effects"])
    assert any("若" in effect["description"] for effect in shown["effects"][1:])


def test_generated_definitions_freeze_and_public_redaction(tianji_game: tuple[GameEngine, str]) -> None:
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    frozen = copy.deepcopy(game.tianji_state["artifacts"])
    public = engine.get_game(game_id)["tianji_artifacts"]
    assert len(public["artifacts"]) == 100
    assert all(row["name"] == "???" and row["effects"] is None and row["recipe"] is None for row in public["artifacts"])
    engine.get_game(game_id)
    assert engine.store.load(game_id).tianji_state["artifacts"] == frozen


def test_legacy_generation_stays_frozen_without_silent_theme_migration(
    tianji_game: tuple[GameEngine, str],
) -> None:
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    game.tianji_state["generation_version"] = 7
    game.tianji_state["generator_mode"] = "legacy-v7"
    for row in game.tianji_state["artifacts"]:
        row.pop("gameplay_blueprint", None)
        row.pop("generation_version", None)
    frozen = copy.deepcopy(game.tianji_state["artifacts"])
    engine._ensure_tianji_state(game)
    assert game.tianji_state["generation_version"] == 7
    assert game.tianji_state["artifacts"] == frozen


def test_debug_reveal_all_sets_every_entry_to_level_five(tianji_game: tuple[GameEngine, str]) -> None:
    engine, game_id = tianji_game
    shown = engine.debug_reveal_all_tianji(game_id)["tianji_artifacts"]
    assert shown["known_count"] == 100
    assert all(row["knowledge_level"] == 5 for row in shown["artifacts"])


def _grant_exact_recipe(engine: GameEngine, game_id: str, artifact: dict) -> dict:
    game = engine.store.load(game_id)
    game.tianji_state["knowledge"][artifact["id"]] = 4
    game.player.realm_index = 8
    game.player.layer = 9
    game.player.world = "spirit"
    definitions = {row["id"]: row for row in game.tianji_state["materials"]}
    instance_ids = []
    for material_id in artifact["recipe"]:
        instance = engine._tianji_material_instance(
            game, definitions[material_id], random.Random(material_id), "测试真方",
        )
        game.player.crafting_materials.append(instance)
        instance_ids.append(instance["id"])
    engine.store.save(game)
    return {
        "target_artifact_id": artifact["id"], "mold_id": artifact["mold_id"],
        "primary_id": instance_ids[0], "secondary_a_id": instance_ids[1],
        "secondary_b_id": instance_ids[2], "quench_id": instance_ids[3],
        "forge_kind": "true_body",
    }


def test_target_forging_true_body_and_single_active_slot(tianji_game: tuple[GameEngine, str]) -> None:
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    artifact = next(row for row in game.tianji_state["artifacts"] if row["rank"] > 40)
    payload = _grant_exact_recipe(engine, game_id, artifact)
    preview = engine.preview_tianji_forge(game_id, payload)
    assert preview["recipe_closeness"] == 1.0
    assert preview["replica_ratio"] == 1.0
    assert preview["combat_power_cap"] == 9_999_999
    assert preview["effective_combat_power"] == 9_999_999
    engine.forge_tianji_artifact(game_id, payload)
    engine.tianji_action(game_id, "activate", artifact["id"])
    game = engine.store.load(game_id)
    instance = next(row for row in game.player.crafted_artifacts if row.get("tianji", {}).get("definition_id") == artifact["id"])
    assert instance["actual_stats"]["combat_power"] == artifact["base_combat_power"]
    assert effective_artifact_combat_bonus(game.player) == 9_999_999
    game.player.world = "human"
    assert effective_artifact_combat_bonus(game.player) == 99_999
    game.player.world = "monster_realm"
    assert tianji_world_combat_power_cap(game.player.world) == 9_999_999
    assert effective_artifact_combat_bonus(game.player) == 9_999_999
    game.player.world = "human"
    instance["is_natal"] = True
    game.player.natal_artifact_combat_bonus = 10**12
    assert effective_artifact_combat_bonus(game.player) == 99_999
    game.player.world = "celestial"
    assert tianji_world_combat_power_cap(game.player.world) is None
    assert effective_artifact_combat_bonus(game.player) == artifact["base_combat_power"] + 10**12
    assert game.tianji_state["true_body_states"][artifact["id"]]["status"] == "player"
    assert [row["id"] for row in active_crafted_artifacts(game.player) if row.get("tianji")] == [instance["id"]]


def test_wrong_mold_never_consumes_materials(tianji_game: tuple[GameEngine, str]) -> None:
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    artifact = next(row for row in game.tianji_state["artifacts"] if row["rank"] > 40)
    payload = _grant_exact_recipe(engine, game_id, artifact)
    payload["mold_id"] = next(key for key in engine._crafting_molds() if key != artifact["mold_id"])
    before = len(engine.store.load(game_id).player.crafting_materials)
    with pytest.raises(ValueError, match="胎模错误"):
        engine.forge_tianji_artifact(game_id, payload)
    assert len(engine.store.load(game_id).player.crafting_materials) == before


def test_npc_holder_combat_injection_and_drop(tianji_game: tuple[GameEngine, str]) -> None:
    from cultivation_life.content_registry import source_trait
    from cultivation_life.system.combat_loadout import player_attributes
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    assert game.tianji_state["holders"]
    artifact_id, holder = next(iter(game.tianji_state["holders"].items()))
    target = {"npc_id": holder["npc_id"], "target_power": 1_000.0, "members": []}
    engine._inject_tianji_npc_artifacts(game, target)
    artifact = engine._tianji_artifact(game.tianji_state, artifact_id)
    expected_bonus = min(
        int(artifact["base_combat_power"]) * float(holder["replica_ratio"]), 99_999,
    )
    assert target["target_power"] == 1_000 + expected_bonus
    assert game.tianji_state["knowledge"].get(artifact_id, 0) == 0
    engine._tianji_combat_clues(game, [{'id': holder['npc_id']}])
    assert game.tianji_state["knowledge"][artifact_id] == 1
    text = engine._tianji_handle_npc_kill(game, holder["npc_id"])
    assert "天工神机" in text
    assert artifact_id not in game.tianji_state["holders"]
    instance = next(row for row in game.player.crafted_artifacts if row.get("tianji", {}).get("definition_id") == artifact_id)
    game.player.equipped_crafted_artifact_ids = [instance["id"]]
    recipe = source_trait("artifact", artifact_id)
    assert player_attributes(game)["attacks"]["artifact"].get("engraving") == (recipe.key if recipe else None)
    wrapper = next(i for i in game.player.inventory if i.crafted_artifact_id == instance["id"])
    assert wrapper.artifact_origin_id == artifact_id


def test_starting_tianji_keeps_its_engraving_in_bag_forge_and_battle_after_load(tianji_game):
    from cultivation_life.content_registry import source_trait
    from cultivation_life.system.tianji.starting_artifact import grant
    from cultivation_life.system.tianji_system import _scaled_effects
    engine, game_id = tianji_game
    game = engine.store.load(game_id)
    definition = next(a for a in game.tianji_state["artifacts"] if source_trait("artifact", a["id"]))
    recipe = source_trait("artifact", definition["id"])
    from unittest.mock import Mock
    grant(game, (definition["rank"] - 1) // 20 + 1, Mock(choice=lambda options: definition),
          scale=_scaled_effects, available=True)
    instance = game.player.crafted_artifacts[-1]
    wrapper = next(i for i in game.player.inventory if i.crafted_artifact_id == instance["id"])
    for old_record in (False, True):
        if old_record:
            del instance["artifact_origin_id"]
            wrapper.artifact_origin_id = None
        engine.store.save(game)
        view = engine.get_game(game_id)
        assert view["player"]["attribute_setup"]["attacks"]["artifact"]["engraving"] == recipe.key
        item = next(i for i in view["player"]["inventory"] if i["id"] == instance["id"])
        assert recipe.name in item["description"]
        row = next(a for a in view["crafting_system"]["artifacts"] if a["id"] == instance["id"])
        assert recipe.name in row["description"]
