from __future__ import annotations

import copy
import random
import uuid
from typing import Any
from ...content_registry import (
    PATH_NAMES,
    ROOT_NAMES,
    REALMS,
    TECHNIQUE_CATALOG,
    WORLD_SYSTEMS,
    MONSTER_BLOODLINE_SETTINGS,
)
from ...models import GameState, HistoryRecord, Player, SectNpc
from ...rules import (
    add_item,
    assign_technique,
    combat_power,
    has_item,
    learn_technique,
    max_hp,
    max_mp,
    opportunity_required,
    roll_lifespan,
    qi_level_threshold,
)
from ...runtime import encode_rng, now_iso
from ...system.monster_bloodline_system import initialize_monster_bloodline
from ...system.ghost_system import ensure_ghost_cultivation_state, ghost_cultivation_active
from ..dependencies import SessionDependencies


def create_game(
    deps: SessionDependencies, name: str, spirit_root: str, path: str, seed: int | None = None,
    technique_element: str | None = None, preset_id: str | None = None,
    start_world: str | None = None, monster_species_id: str | None = None,
    gender: str = "male", custom_start: dict | None = None, *, sync_natal=None, authored_inheritance=None,
) -> dict[str, Any]:
    preset = next(
        (entry for entry in WORLD_SYSTEMS.get("quick_start_presets", []) if entry["id"] == preset_id),
        None,
    ) if preset_id else None
    if preset_id and preset is None:
        raise ValueError("未知快速开局预设")
    if preset and not preset.get("enabled"):
        raise ValueError(preset.get("status", "该快速开局尚未开放"))
    custom = None
    if custom_start is not None:
        if preset_id:
            raise ValueError('自定义开局不能同时使用快速预设')
        from .custom_start import validate, preset as custom_preset
        custom = validate(custom_start, spirit_root, path)
        preset = custom_preset(custom, spirit_root, path)
    if preset and preset.get("select_path"):
        variant_id = preset.get("path_presets", {}).get(path)
        if not variant_id:
            raise ValueError("失落界面开局须选择有效道途")
        variant = next(row for row in WORLD_SYSTEMS["quick_start_presets"] if row["id"] == variant_id)
        preset = dict(copy.deepcopy(variant), **copy.deepcopy(preset.get("path_overrides", {}).get(path, {})),
                      id=preset["id"], name=preset["name"], world="lost", path=path)
    if preset:
        spirit_root = str(preset["spirit_root"])
        path = str(preset["path"])
    if spirit_root not in ROOT_NAMES:
        raise ValueError("未知灵根")
    if path not in PATH_NAMES:
        raise ValueError("未知主修类型")
    if gender not in {"male", "female"}:
        raise ValueError("未知性别")
    allowed_start_worlds = WORLD_SYSTEMS.get("start_worlds", {}).get(path, ["human"])
    selected_start_world = str(start_world or "human")
    if not preset and selected_start_world not in allowed_start_worlds:
        raise ValueError("该修行道统无法从所选界面开局")
    clean_name = name.strip()[:16] or "无名散修"
    actual_seed = seed if seed is not None else random.SystemRandom().randrange(1, 2**31)
    rng = random.Random(actual_seed)
    if custom:
        base_age = [18, 18, 55, 170, 420, 1000, 2500, 7000, 15000, 68000, 200000, 700000, 2000000][custom['realm_index']]
        preset['age'] = base_age + rng.randrange(max(1, base_age // 3))
    player = Player(
        name=clean_name, spirit_root=spirit_root, path=path, gender=gender,
        born_rootless=spirit_root == "none",
        world=selected_start_world, immortal_trace_rng=actual_seed,
    )
    if path == "monster":
        if monster_species_id not in WORLD_SYSTEMS["monster_species"]:
            raise ValueError("妖修开局须选择有效种属")
        player.race = "monster"
        player.monster_species_id = monster_species_id
    if path == "monster" and deps.bloodline_content_available():
        player.race = "monster"
        initialize_monster_bloodline(player, monster_species_id)
        starter_id = str(MONSTER_BLOODLINE_SETTINGS.get("starter_technique_id", ""))
        if starter_id in TECHNIQUE_CATALOG:
            starter = copy.deepcopy(TECHNIQUE_CATALOG[starter_id])
            learn_technique(player, starter)
            assign_technique(player, starter, "main")
    if path == "demonic":
        starter = copy.deepcopy(TECHNIQUE_CATALOG["TECH_DEMON_BREATHING"])
        learn_technique(player, starter)
        assign_technique(player, starter, "main")
        sense = copy.deepcopy(TECHNIQUE_CATALOG["TECH_BLOOD_SOUL_SENSE"])
        learn_technique(player, sense)
        assign_technique(player, sense, "divine_sense")
        player.divine_sense_rank = 1
        player.divine_sense_experience = 0.0
    if path == "ghost":
        starter = copy.deepcopy(TECHNIQUE_CATALOG["TECH_GHOST_BREATHING"])
        learn_technique(player, starter)
        assign_technique(player, starter, "main")
        sense = copy.deepcopy(TECHNIQUE_CATALOG["TECH_SOUL_ECHO_SENSE"])
        learn_technique(player, sense)
        assign_technique(player, sense, "divine_sense")
        player.divine_sense_rank = 1
        player.divine_sense_experience = 0.0
    if preset:
        player.realm_index = int(preset["realm_index"])
        player.layer = int(preset["layer"])
        player.age = int(preset["age"])
        player.world = str(preset["world"])
        player.race = str(preset["race"])
        player.karma = float(preset.get("karma", 0))
        player.sha_qi = int(preset.get("sha_qi", 0))
        player.infamy = float(preset.get("infamy", 0))
        player.body_training = max(0, int(preset.get("body_training", player.body_training)))
        player.body_progress = max(0.0, float(preset.get("body_progress", player.body_progress)))
        player.immortal_body = copy.deepcopy(preset.get('immortal_body', {}))
        from ...system.monster_body import enabled_for as monster_body_enabled
        if monster_body_enabled(player) and 'monster' not in player.immortal_body:
            player.immortal_body['monster']={'level':player.immortal_body.pop('level',0)}
        if player.world == 'celestial' and player.realm_index >= 9:
            # Birth prerequisites, never a load-time grant to an existing life.
            player.immortal_veins = {str(rank): 27 for rank in range(9, player.realm_index)}
            player.immortal_veins[str(player.realm_index)] = (player.layer - 1) * 3
            if player.realm_index >= 10:
                player.immortal_body['level'] = max(20, int(player.immortal_body.get('level', 0)))
        player.immortal_aperture = copy.deepcopy(preset.get('immortal_aperture', {}))
        player.world_voisinages = copy.deepcopy(preset.get('world_voisinages', {}))
        player.immortal_traces = max(0, int(preset.get('immortal_traces', 0)))
        player.divine_sense_rank = max(0, int(preset.get("divine_sense_rank", player.divine_sense_rank)))
        player.divine_sense_experience = max(
            0.0, float(preset.get("divine_sense_experience", player.divine_sense_experience)),
        )
        player.story_flags = list(dict.fromkeys(str(flag) for flag in preset.get("story_flags", [])))
        player.additional_roots = list(dict.fromkeys(preset.get("additional_roots", [])))
        player.immortal_power_converted = bool(preset.get("immortal_power_converted", False))
        player.immortal_conversion_stage = 5 if player.immortal_power_converted else 0
        player.immortal_conversion_last_age = player.age if player.world == "celestial" else None
        starting_qi_level = {3: 5, 4: 8, 5: 12, 6: 17, 7: 23, 8: 30, 9: 30}.get(min(9, player.realm_index), 0)
        starting_source = "demon" if path == "demonic" else "monster" if path == "monster" else "yin" if path == "ghost" else "spirit"
        player.qi_experience[starting_source] = qi_level_threshold(starting_qi_level)
        # Compatibility presets may combine a path-native circulation with
        # neutral upper-realm arts.  Seed spirit mastery as well so every
        # equipped starting technique is immediately usable.
        if starting_qi_level and starting_source != "spirit":
            player.qi_experience["spirit"] = qi_level_threshold(starting_qi_level)
        if player.realm_index >= 6 and not custom:
            for affinity in ("metal", "wood", "water", "fire", "earth"):
                if affinity not in deps._base_affinities(player) and affinity not in player.additional_roots:
                    player.additional_roots.append(affinity)
        combat_ids = list(dict.fromkeys([*preset.get("combat_techniques", []),
                                       *preset.get("supplementary_combat_techniques", [])]))

        def starting_book(identity):
            book = copy.deepcopy(TECHNIQUE_CATALOG[identity])
            if identity in combat_ids:
                book.level = int(preset.get("combat_technique_level", 1))
            return book

        assign_technique(player, starting_book(preset["main_technique"]), "main")
        assign_technique(player, starting_book(preset["support_technique"]), "support")
        if preset.get("body_technique"):
            assign_technique(player, copy.deepcopy(TECHNIQUE_CATALOG[preset["body_technique"]]), "body")
        if preset.get("divine_sense_technique"):
            assign_technique(
                player, copy.deepcopy(TECHNIQUE_CATALOG[preset["divine_sense_technique"]]), "divine_sense",
            )
        for technique_id in combat_ids:
            assign_technique(player, starting_book(technique_id), "combat")
        for item in preset.get("inventory", []):
            add_item(player, item["id"], int(item["quantity"]))
        from . import dlc_birth
        dlc_birth.monster(player, actual_seed)
        dlc_birth.ghost(player, actual_seed)
        dlc_birth.scholar(player)
        player.opportunity = round(opportunity_required(player) * float(preset.get("opportunity_fraction", 0)), 1)
        player.opportunity = max(player.opportunity, float(preset.get('opportunity_reserve', 0)))
    player.divine_sense_rank = max(
        player.divine_sense_rank,
        deps._cultivation_sense_requirement(player.realm_index, player.layer),
    )
    # Every life begins with one ordinary weapon already in the equipment
    # section, including mortal creation and every quick-start preset.
    if not has_item(player, "spirit_sword"):
        add_item(player, "spirit_sword")
    add_item(player, "qilin_blessing_elixir")
    player.lineage_race = player.race
    player.allegiance_race = player.race
    player.location_id = deps.maps.default_location(player.world)
    if preset and preset.get('location_id'):
        player.location_id = deps.maps.normalize_location(player.world, preset['location_id'])
    ensure_ghost_cultivation_state(player)
    player.lifespan = roll_lifespan(player, rng)
    if ghost_cultivation_active(player):
        player.lifespan = None
    if player.lifespan is not None:
        player.lifespan = max(player.lifespan, player.age + 1)
    player.hp = max_hp(player)
    player.mp = max_mp(player)
    if preset:
        # Preserve the authored quick-start/benchmark ratio when DLCs raise
        # every realm's standard.  combat_power() applies the live summed
        # DLC percentage to this base reference, so configuration changes
        # never leave a stale permanent bonus in the save.
        player.quick_start_base_combat_power = combat_power(player)
    if player.realm_index >= 6 and player.world != "celestial":
        thunder = WORLD_SYSTEMS["breakthrough"]["periodic_thunder"]
        player.next_tribulation_age = player.age + int(thunder["interval_years"])
        player.tribulation_power = float(thunder["base_power"])
    from ...traits import birth
    created = now_iso()
    game = GameState(str(uuid.uuid4()), actual_seed, player, created, created)
    if authored_inheritance:
        game.authored_techniques = copy.deepcopy(authored_inheritance)
    if WORLD_SYSTEMS['heavens_framework']['enabled']:
        from ...system.heavens.state import initialize
        initialize(game)
    if preset and preset["world"] == "lost":
        from ...system import spatial
        scene = spatial.create_instance(game, rng, "lost")
        spatial.ensure(game)["current"] = scene["id"]
        scene["visits"] = 1
    from ...system.asura import ensure as ensure_asura
    ensure_asura(game)
    if preset and player.world == 'asura' and player.path == 'demonic' and player.realm_index >= 9:
        from ...system.asura import active
        if active(player):
            player.asura_cultivation['veins'] = {str(rank): 27 for rank in range(9, player.realm_index)}
            player.asura_cultivation['veins'][str(player.realm_index)] = (player.layer - 1) * 3
            if player.realm_index > 9 or player.layer > 1:
                player.asura_cultivation['conversion'] = 5
    game.sects = deps._new_sects()
    game.world_npcs = deps._new_world_npcs()
    for npc in [*game.world_npcs.values(), *(n for sect in game.sects.values() for n in sect.npcs)]:
        if not npc.trait_state:
            npc.trait_state = birth(actual_seed, npc.id)
    deps._ensure_sects(game)
    from ...system.asura_court import ensure as ensure_asura_court
    ensure_asura_court(game)
    deps._ensure_world_npcs(game)
    from ...system.npc_possessions import initialize_new
    for npc in [*game.world_npcs.values(), *(n for sect in game.sects.values() for n in sect.npcs)]:
        initialize_new(npc, actual_seed)
    deps._ensure_npc_formations(game)
    deps._ensure_sage_state(game)
    deps._ensure_guixu_state(game)
    deps._ensure_tianji_state(game)
    deps._ensure_doctrines(game)
    if preset and preset.get('doctrine_starter') and game.doctrine_state:
        key, definition = next(iter(game.doctrine_state['definitions'].items()))
        from ...models import Technique
        learn_technique(player, Technique(**copy.deepcopy(definition['manuals'][0])))
        game.doctrine_state['player'].setdefault('annotations', {})[key] = [1]
    if player.world == "celestial":
        deps._ensure_heavenly_court(game, rng)
    deps._ensure_race_relations(game)
    deps._ensure_sect_relations(game)
    if custom:
        from .custom_start import configure
        configure(game, custom, rng, sync_natal=sync_natal)
        player.hp, player.mp = max_hp(player), max_mp(player)
    if preset:
        from .dlc_birth import upper_path
        upper_path(game, custom)
        player.hp, player.mp = max_hp(player), max_mp(player)
    from ...traits import grant
    for trait in birth(actual_seed, "player").get("owned", {}):
        grant(player.trait_state, trait, "先天")
    from ...soul_rules import body_cap, soul_cap
    player.body_energy, player.soul_energy = body_cap(player), soul_cap(player)
    game.history.append(HistoryRecord(
        "SYS_BIRTH", 1, player.age, "问道之始", None, "created",
        (
            f"{clean_name}以快速开局承接既有因果，当前为{deps._npc_realm_name(SectNpc('', '', '', player.realm_index, player.layer, 0, 1))}，"
            f"身具{ROOT_NAMES[spirit_root]}，已配置默认功法、属性与行囊。"
            if preset else
            f"{clean_name}以{'女' if gender == 'female' else '男'}身生于{WORLD_SYSTEMS['world_names'].get(player.world, player.world)}，身具{ROOT_NAMES[spirit_root]}，"
            f"心向{PATH_NAMES[path]}，但尚未获得任何功法。"
        ),
        {"lifespan": player.lifespan}, ["system", "milestone"],
    ))
    deps._ensure_market(game, rng)
    deps._ensure_ghost_parade(game, rng)
    game.rng_state = encode_rng(rng)
    deps.store.save(game)
    deps.achievements.ensure_global_metadata()
    return deps.present(game)
