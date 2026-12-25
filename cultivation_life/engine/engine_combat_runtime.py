from __future__ import annotations

from ..race_diplomacy import relations_for

from ..npc_custody import kill_person, settle_puppet_person
from ..relationship_records import find_person
from ..puppet_state import usable as usable_puppet
from ..system.puppet_energy import can_deploy as puppet_can_deploy

from ..system.semantic_events import emit, relationship_roles

from ..system.path_modifiers import modifier

import copy
import random
from typing import Any
from ..content_registry import REALMS, RACE_DEFINITIONS, RACE_SYSTEMS, WORLD_SYSTEMS
from ..system.combat_system import BattleUnit, PlayerCombatSystem, stat_comparison
from ..models import GameState, HistoryRecord, Player
from ..rules import (
    can_player_practice_technique,
    combat_root_mana_cost_multiplier,
    combat_power,
    max_hp,
    max_mp,
    divine_sense_level,
)
from ..world_state import race_pair
from ..system.crafting_system import crafted_combat_effects
from ..system.formation_system import (
    active_formation_profile,
    ensure_formation_state,
    formation_battle_experience_gain,
)
from .dependencies import CombatDependencies
from ..system.combat_adapter import bind_capabilities
from ..combat_visuals import combat_identity, report_visuals


def _player_combat_units(deps: CombatDependencies, game: GameState, target: dict[str, Any] | None = None) -> list[BattleUnit]:
    """Build independent units for player combat; each brings full power."""
    player = game.player
    units = [BattleUnit(
        "player", player.name, "player", max(1.0, combat_power(player)),
        player.realm_index, player.path,
    )]
    if (target or {}).get('mentorship_contest') or (target or {}).get('single_combat'):
        return units
    excluded = set((target or {}).get('exclude_allied_ids', ()))
    if target and target.get('war_id') and target.get('npc_id'):
        # Recheck the actual opposing roster for pending encounters saved before the war filter.
        excluded.add(target['npc_id'])
        for war in game.wars:
            if war.get('id') == target['war_id']:
                for roster in war.get('roster', {}).values():
                    if target['npc_id'] in roster:
                        excluded.update(roster)
                break
    from ..system.mentorship_advanced import avatar_unit
    avatar = avatar_unit(game, deps._npc_power)
    if avatar:
        units.append(avatar)
    for identity in [*(target or {}).get('mentorship_allies', []), *(target or {}).get('dungeon_allies', [])]:
        npc = find_person(game, identity)
        if npc and npc.alive and identity not in {u.id for u in units}:
            units.append(BattleUnit(npc.id, npc.name, 'companion', deps._npc_power(npc), npc.realm_index, npc.path))
    from ..system.second_nascent import unit
    second = unit(game)
    if second:
        units.append(second)
    from ..system.clone_support import units as clone_units
    units.extend(u for u in clone_units(game) if u.id not in {unit.id for unit in units})
    for puppet in player.puppets:
        kind = str(puppet.get("type", "mechanical"))
        if not usable_puppet(puppet, game) or not puppet_can_deploy(player,puppet) or kind not in {"mechanical", "corpse"}:
            continue
        field = "durability" if kind == "mechanical" else "corpse_integrity"
        integrity = max(0.0, min(1.0, float(puppet.get(field, 100.0)) / 100.0))
        units.append(BattleUnit(
            str(puppet.get("id")), str(puppet.get("name", "无名傀儡")), kind,
            max(0.0, float(puppet.get("combat_power", 0))),
            int(puppet.get("realm_index", player.realm_index)),
            "ghost" if kind == "corpse" else "dao", integrity, field,
        ))

    for relation in (() if (target or {}).get('local_dungeon') else deps._combat_party(game)):
        if str(relation.get('id')) in {u.id for u in units}:
            continue
        units.append(BattleUnit(str(relation["id"]), relation["name"], "companion",
                               max(0.0, float(relation["combat_power"])), int(relation["realm_index"]), relation["path"]))
    for puppet in player.puppets:
        if not usable_puppet(puppet, game) or not puppet_can_deploy(player,puppet) or puppet.get("type") != "living":
            continue
        effective = max(0.0, float(puppet.get("combat_power", 0)))
        control = max(0.2, min(1.0, float(puppet.get("control", 100)) / 100.0))
        units.append(BattleUnit(
            str(puppet.get("id")), str(puppet.get("name", "无名活傀")), "living",
            effective, int(puppet.get("realm_index", player.realm_index)),
            str(puppet.get("path", "demonic")), control, "control",
        ))
    target = target or {}
    target_power = max(1.0, float(target.get("target_power", 1.0)))
    selected_choice = str(target.get("story_choice_id", ""))
    for index, ally in enumerate(target.get("player_allies", [])):
        if ally.get('npc_id') in {u.id for u in units}:
            continue
        if selected_choice in ally.get("exclude_choices", []):
            continue
        effective_power = target_power * float(ally["power_ratio"])
        ally_realm = max(0, min(len(REALMS) - 1, player.realm_index + int(ally.get("realm_offset", 0))))
        units.append(BattleUnit(
            str(ally.get("npc_id") or f"story-ally-{index}"), str(ally["name"]), "story_ally",
            effective_power, ally_realm, str(ally.get("path", "dao")),
            full_power=deps._story_unit_full_power(ally, ally_realm, effective_power),
        ))
    return [unit for unit in units if unit.id not in excluded]


def _combat_battlefield_tags(deps: CombatDependencies, game: GameState, target: dict[str, Any]) -> list[str]:
    explicit = list(target.get("battlefield_tags", target.get("combat_tags", [])))
    location_id = deps.maps.normalize_location(game.player.world, game.player.location_id)
    location = deps.maps.location(game.player.world, location_id)
    natural = str(target.get("natural_terrain") or location["combat_terrain"])
    artificial = [*target.get("artificial_conditions", []), *explicit]
    return [natural, *dict.fromkeys(str(tag) for tag in artificial)]


def _apply_support_damage(player: Player, updates: list[dict[str, Any]]) -> None:
    by_id = {str(entry.get("id")): entry for entry in player.puppets}
    for update in updates:
        puppet = by_id.get(str(update.get("id")))
        field = update.get("field")
        if not puppet or not field:
            continue
        puppet[str(field)] = round(float(update.get("after", 0)), 1)
        if update.get("destroyed"):
            puppet["alive"] = False


def _record_player_combat(
    deps: CombatDependencies, game: GameState, target: dict[str, Any], resolution: Any, result: str,
) -> None:
    report = resolution.to_dict()
    report.update({
        "title": f"与{target.get('target_name', '未知对手')}的战报",
        "target_name": target.get("target_name", "未知对手"),
        "result": result,
        "player_defending": bool(target.get("player_defending")),
        "stat_comparison": stat_comparison(resolution),
        "age": game.player.age,
    })
    visual = report_visuals(game, target, report, identity=getattr(resolution, '_visual_identity', None))
    if visual:
        report['visual'] = visual
    game.last_combat_report = report
    from ..achievement_facts import record_corpse_campaign
    record_corpse_campaign(game, target.get('war_id'), report.get('player_roster', []), report.get('rounds', []))
    longest_enemy_streak = 0
    current_enemy_streak = 0
    for combat_round in report.get("rounds", []):
        if combat_round.get("initiative") == "enemy":
            current_enemy_streak += 1
            longest_enemy_streak = max(longest_enemy_streak, current_enemy_streak)
        else:
            current_enemy_streak = 0
    if longest_enemy_streak:
        game.player.milestones["enemy_initiative_streak"] = max(
            int(game.player.milestones.get("enemy_initiative_streak", 0)),
            longest_enemy_streak,
        )


def _combat_report_lead(resolution: Any, hp_loss: float, mp_loss: float) -> str:
    turns = "；".join(resolution.key_events[:3])
    artificial = (
        f"，人工条件：{'、'.join(resolution.artificial_conditions)}"
        if resolution.artificial_conditions else "，无人工战场条件"
    )
    terrain = f"，自然场地：{resolution.natural_terrain}{artificial}"
    return (
        f"【{resolution.result_grade}·{resolution.mode}】战前判断为{resolution.assessment}{terrain}。"
        f"自动交战 {len(resolution.rounds)} 轮，HP -{hp_loss:.0f}、MP -{mp_loss:.0f}。"
        f"关键转折：{turns} "
    )


def _enemy_ambusher(deps, game, target):
    """Check deployment before combat can remove the attacker from active service."""
    from ..system.war.requirements import deployed_people
    war = next((w for w in game.wars if w.get('id') == target.get('war_id')
                and w.get('kind') == 'sect' and w.get('status') == 'active'
                and w.get('location_id') == game.player.location_id), None)
    own = deps._player_war_side(game, war) if war else None
    if not own:
        return None
    enemy = 'defender' if own == 'attacker' else 'attacker'
    return next((n.id for n in deployed_people(game, war, enemy, arrived_only=True)
                 if n.id == target.get('npc_id')), None)


def _combat(deps: CombatDependencies, game: GameState, target: dict[str, Any], lethal: bool, rng: random.Random) -> tuple[str, str]:
    """Resolve player-involved combat through the detailed automatic system.

        NPC-only field battles deliberately remain in ``WarSystemMixin`` and use
        their legacy aggregate-power logic.
        """
    player = game.player
    if target.get("war_counterattack"):
        target["enemy_ambusher_id"] = _enemy_ambusher(deps, game, target)
    target.pop("resolved_capture_ids", None)
    target.pop("disabled_combat_objects", None)
    if lethal and not target.get("player_defending") and not target.get("execution"):
        attacked = deps._find_npc(game, str(target.get("npc_id", "")))
        roles = relationship_roles(game, target.get("npc_id"), target.get("faction_id") or (attacked.faction_id if attacked else None))
        if roles or target.get("relationship_kind") == "party":
            emit(game, "relationship.attacked", roles=roles, kind=target.get("relationship_kind"))
            target["penalty_handled"] = True
    if target.get("personal_encounter") and not target.get("_tianji_injected"):
        from ..system.combat_adapter import persistent_owners
        from ..system.npc_system import npc_team_combat_power
        from ..models import SectNpc
        members = target["members"]
        owners = persistent_owners(game, {m["npc_id"] for m in members})
        for member in members:
            person = owners.get(member["npc_id"])
            if isinstance(person, dict):
                person = SectNpc.from_dict(person)
            if person is None or not person.alive:
                raise ValueError("遭遇人物已离场")
            member["power"] = deps._npc_power(person)
        target.update(primary_power=members[0]["power"], target_power=npc_team_combat_power(m["power"] for m in members))
        target.pop("_tianji_power_injected", None)
    deps._inject_tianji_npc_artifacts(game, target)
    if target.get("personal_encounter"):
        for member in target["members"]:
            member["full_power"] = member["power"]
    ensure_formation_state(player)
    portable_formation = active_formation_profile(player)
    if target.get("local_dungeon"):
        from ..system.dungeons.formations import local_field
        ground_array = local_field(game)
    else:
        ground_array = None if portable_formation.get("active") else deps._local_ground_formation(game)
    if ground_array:
        ground_profile = deps._ground_profile(player, ground_array)
        target["allied_formation_profile"] = ground_profile
        target["formation_initial_integrity"] = float(ground_array.get("durability", 0.0)) / 100.0
        target["ground_formation_id"] = str(ground_array["id"])
    ground_array_id = str(ground_array.get("id", "")) if ground_array else ""
    npc_ids = [str(target.get("npc_id", "")), *(
        str(member.get("npc_id", "")) for member in target.get("members", [])
    )]
    npc_ids = [npc_id for npc_id in dict.fromkeys(npc_ids) if npc_id in game.npc_formations]
    enemy_formation_id = max(
        npc_ids, key=lambda npc_id: deps._npc_formation_power_multiplier(game, npc_id), default="",
    )
    if enemy_formation_id:
        enemy_entry = game.npc_formations[enemy_formation_id]
        enemy_profile = deps._npc_formation_profile(
            game, enemy_formation_id, detailed_spectrum=True,
        )
        if enemy_profile.get("active"):
            target["enemy_formation_profile"] = enemy_profile
            target["enemy_formation_initial_integrity"] = float(enemy_entry.get("durability", 0.0)) / 100.0
            target["enemy_formation_npc_id"] = enemy_formation_id
    target["natal_artifact_effects"] = [
        *deps._natal_artifact_combat_effects(game), *crafted_combat_effects(game.player),
    ]
    from ..system.court_lifecycle import private_combat
    if player.world == "celestial":
        if deps._court_law_active(game, "martial_gods"):
            target["global_damage_multiplier"] = 1.10
        wanted_ids = set(game.heavenly_court.get("wanted_ids", []))
        target_ids = {str(target.get("npc_id", "")), *(
            str(member.get("npc_id", "")) for member in target.get("members", [])
        )}
        if wanted_ids.intersection(target_ids):
            target["player_damage_multiplier"] = 1.10
        if "player" in wanted_ids:
            target["enemy_damage_multiplier"] = 1.10
        if deps._court_law_active(game, "immortal_slaughter"):
            player.karma -= 10
        if (
            deps._court_law_active(game, "universal_protection")
            and private_combat(target, wanted_ids)
            and rng.random() < (0.80 if lethal else 0.25)
            and "player" not in wanted_ids
        ):
            game.heavenly_court["wanted_ids"].append("player")
            player.milestones["became_wanted_target"] = 1
    equipped = [entry for entry in [player.technique, *(player.combat_techniques or [])] if entry]
    if any(not can_player_practice_technique(player, entry) for entry in equipped):
        return "technique_blocked", "灵根属性与五行功法不合，无法运转功法迎战。"

    hp_max = max_hp(player)
    mp_max = max_mp(player)
    player_units = deps._player_combat_units(game, target)
    own_power = max(1.0, sum(unit.power * unit.integrity for unit in player_units))
    target_power = max(1.0, float(target["target_power"]))
    ratio = own_power / target_power
    opponent_ranks = [
        (
            int(target.get("target_realm_index", player.realm_index) or player.realm_index),
            int(target.get("target_layer", 1) or 1),
        ),
        *(
            (int(member.get("realm_index", 0) or 0), int(member.get("layer", 1) or 1))
            for member in target.get("members", [])
        ),
    ]
    opponent_realm, opponent_layer = max(opponent_ranks)
    capabilities = bind_capabilities(game, player_units, target, WORLD_SYSTEMS.get("transcendent_combat", {}))
    visual_identity = combat_identity(game, target, player_units=player_units)
    resolution = PlayerCombatSystem.resolve(
        player, player_units, target, lethal, rng,
        current_hp_ratio=player.hp / max(1.0, hp_max),
        current_mp_ratio=player.mp / max(1.0, mp_max),
        battlefield_tags=deps._combat_battlefield_tags(game, target),
        player_stat_multiplier=modifier(game, "combat_stats") * (.6 if target.get('mentorship_betrayal') else 1.),
        phases=capabilities.battle,
        mana_cost_multiplier=combat_root_mana_cost_multiplier(
            player, opponent_realm, opponent_layer,
        ),
    )
    # Ephemeral presentation data; dataclass.to_dict deliberately excludes it.
    resolution._visual_identity = visual_identity
    if resolution.rounds:
        deps._tianji_combat_clues(game, resolution.enemy_roster)
    used_formation = (
        target.get("allied_formation_profile", {})
        if ground_array else portable_formation
    )
    formation_gain = formation_battle_experience_gain(used_formation, len(resolution.rounds), ratio)
    if formation_gain > 0:
        deps._grant_art_experience(player, "formation", formation_gain)
        # Formation experience changes long-range attenuation. Rebuild the
        # cached matrix on the next read, never in the middle of this fight.
        player.formation_profile_cache = {}
        resolution.formation_experience_gain = formation_gain
    if ground_array_id and resolution.formation_integrity_end is not None:
        # Combat profile reads normalize old formation state and may
        # replace list dictionaries. Reacquire the persistent object by
        # identity before writing permanent wear.
        ground_array = next(
            (row for row in player.formation_ground_arrays if row.get("id") == ground_array_id), None,
        )
    if ground_array and resolution.formation_integrity_end is not None:
        before = max(0.0, min(100.0, float(ground_array.get("durability", 0.0))))
        simulated = max(0.0, min(100.0, float(resolution.formation_integrity_end) * 100.0))
        raw_wear = max(0.0, before - simulated)
        settings = deps._formation_rules()
        wear = min(float(settings.get("ground_battle_max_wear", 26.0)), raw_wear)
        if before > 0:
            wear = max(float(settings.get("ground_battle_min_wear", 1.0)), wear)
        ground_array["durability"] = round(max(0.0, before - wear), 4)
        ground_array["battles"] = int(ground_array.get("battles", 0)) + 1
    if enemy_formation_id and resolution.enemy_formation_integrity_end is not None:
        enemy_entry = game.npc_formations.get(enemy_formation_id)
        if enemy_entry:
            before = max(0.0, min(100.0, float(enemy_entry.get("durability", 0.0))))
            simulated = max(0.0, min(100.0, float(resolution.enemy_formation_integrity_end) * 100.0))
            raw_wear = max(0.0, before - simulated)
            settings = deps._formation_rules()
            wear = min(float(settings.get("ground_battle_max_wear", 26.0)), raw_wear)
            if before > 0:
                wear = max(float(settings.get("ground_battle_min_wear", 1.0)), wear)
            enemy_entry["durability"] = round(max(0.0, before - wear), 4)
            enemy_entry["battles"] = int(enemy_entry.get("battles", 0)) + 1
    loss_scale = max(0.0, float(target.get("loss_scale", 1.0)))
    hp_loss = hp_max * resolution.hp_loss_ratio * float(target.get("hp_loss_scale", loss_scale))
    mp_loss = mp_max * resolution.mp_loss_ratio * float(target.get("mp_loss_scale", loss_scale))
    supply=next((u for u in resolution.capability_updates if u['id']=='player'
                 and u.get('supply_mp_spent',0)+u.get('technique_mp_spent',0)>0),None)
    if supply and supply['resource_link']!='legacy_mp':
        # Ordinary story discounts never waive actual puppet supply. Use the
        # exact battle MP balance rather than the rounded report ratio.
        spent=supply.get('supply_mp_spent',0)+supply.get('technique_mp_spent',0);net=max(0.,player.mp-supply['mana_current'])
        mp_loss=max(0.,(net-spent)*float(target.get('mp_loss_scale',loss_scale))+spent)
    player.hp = max(0.0 if lethal else 1.0, player.hp - hp_loss)
    if resolution.hp_restore_ratio > 0:
        player.hp = min(hp_max, player.hp + hp_max * resolution.hp_restore_ratio)
    if lethal and resolution.retreat_impossible and not resolution.death_prevented:
        # Ordinary battle injury is capped, but an overwhelmingly stronger
        # lethal pursuer leaves no valid route for that generic retreat.
        player.hp = 0.0
    if resolution.death_prevented:
        player.hp = max(1.0, player.hp)
    player.mp = max(0.0, player.mp - mp_loss)
    capabilities.commit(resolution.capability_updates, lethal=lethal)
    if lethal and resolution.voisinage_lethal:
        player.hp = 0.0
    deps._apply_support_damage(player, resolution.support_updates)
    from ..system.second_nascent import damage as damage_second
    damage_second(game, resolution.support_updates)
    from ..soul_rules import body_cap, soul_cap, wandering
    if wandering(player):
        player.soul_energy = max(0. if lethal else min(1., player.soul_energy), player.soul_energy - soul_cap(player) * min(1., hp_loss / max(1., hp_max)) * .5)
    else:
        player.body_energy = max(0. if lethal else min(1., player.body_energy), player.body_energy - body_cap(player) * min(1., hp_loss / max(1., hp_max)))
    from ..system.soul_lifecycle import resolve_energy
    fatal_settled = []
    def settle_energy_collapse(g, reason, event):
        deps._die(g, reason, event,
            death_cause='combat' if target.get('non_story_combat') else 'story')
        fatal_settled.append(reason)
    resolve_energy(game, rng, settle_energy_collapse)
    for puppet in player.puppets:
        if not puppet.get("alive", True):
            settle_puppet_person(game, puppet, outcome="dead", reason="活傀在战斗中被摧毁")
    lead = deps._combat_report_lead(resolution, hp_loss, mp_loss)

    resolved_kills = []
    resolved_captures = []
    if resolution.capability_updates:
        enemy_updates = {row["id"]: row for row in resolution.capability_updates if row["side"] == "enemy"}
        target['body_escaped_ids'] = [key for key, row in enemy_updates.items() if row.get('body_escaped')]
        members = target.get("members") or [{
            "name": target["target_name"], "power": target_power,
            "realm_index": target["target_realm_index"], "npc_id": target.get("npc_id"),
            "path": target.get("path"),
            "faction_id": target.get("faction_id"), "race": target.get("race", "human"),
            "treasure_item_id": target.get("treasure_item_id"),
        }]
        for index, member in enumerate(members):
            key = str(member.get("npc_id") or f"enemy-{index}")
            update = enemy_updates.get(key, {})
            if member.get("kind") in {"artifact", "formation", "environment", "mechanical", "corpse"}:
                if update.get("vitality", 1) <= 0:
                    target.setdefault("disabled_combat_objects", []).append(key)
                continue
            if update.get("suppressed"):
                resolved_captures.append(key)
            elif update.get("vitality", 1) <= 0 and lethal and update.get('lethal',True) and not update.get('body_escaped'):
                resolved_kills.append(member)
        if resolved_kills and target.get("combat_type") != "beast":
            summaries = []
            for victim in resolved_kills:
                _, summary = _settle_combat_kill(deps, game, target, resolution, victim, rng, "")
                summaries.append(summary.replace("在追击阶段", "在交锋中"))
            lead += " ".join(summaries)
        target["resolved_capture_ids"] = resolved_captures

    if fatal_settled:
        result = 'defeat_survived' if player.alive else 'dead'
        deps._record_player_combat(game, target, resolution, result)
        return result, lead + ('肉身崩毁，存活结算后进入神游。' if player.alive else '肉身崩毁，未能存续，此生结束。')
    if resolution.outcome == "stalemate":
        deps._record_player_combat(game, target, resolution, "stalemate")
        return "stalemate", lead + "此战暂未分出胜负。各方伤亡以战报为准。"
    if resolution.voisinage_controlled:
        deps._record_player_combat(game, target, resolution, "controlled")
        return "controlled", lead + "你的仙域庇护失守，被对方仙域镇压，本次战斗目标失败。"
    if resolution.outcome == "defeat" and resolution.voisinage_escape_locked and not resolution.voisinage_lethal:
        deps._record_player_combat(game, target, resolution, "defeat_trapped")
        return "defeat_trapped", lead + "你已失去继续抵抗的态势，仍受敌方仙域封锁，不能按普通败退判定脱离。"

    if target.get("combat_type") == "beast":
        threshold = float(target.get("success_threshold", 1.2))
        if resolution.capability_updates and resolution.outcome == "victory" and not resolution.kill_ready:
            result = "victory_controlled" if resolved_captures else "victory"
            deps._record_player_combat(game, target, resolution, result)
            return result, lead + "你已制伏对手，但本次结果没有形成实际击杀。"
        if resolution.outcome == "victory":
            infamy_config = WORLD_SYSTEMS["infamy"]
            infamy_gain = (
                float(infamy_config["kill_gain_base"])
                + int(target.get("target_realm_index", 0)) * float(infamy_config["kill_realm_scale"])
            )
            player.infamy += infamy_gain
            demonic_gain = deps._grant_demonic_kill_opportunity(
                player, int(target.get("target_realm_index", 0)),
            )
            result = "killed"
            core_summary = ''
            if target.get('action') == 'hunt_beast':
                from ..system.secret_art_loot import grant as grant_secret_material
                core_summary = grant_secret_material(game, target, rng, 'core')
            deps._record_player_combat(game, target, resolution, result)
            return result, lead + (
                f"你在复杂交锋中建立压制并击杀了{target['target_name']}；狩猎准备要求为对手战力的 {threshold:.1f} 倍。"
                f" 凶名 +{infamy_gain:.0f}。"
                + core_summary
                + (f" 杀戮炼化机缘 +{demonic_gain:.0f}。" if demonic_gain else "")
            )
        if resolution.retreat_impossible and resolution.death_prevented:
            result = "defeat_survived"
            deps._record_player_combat(game, target, resolution, result)
            return result, lead + (
                f"{target['target_name']}以三倍以上战力封死退路，逃脱预案失败；"
                "涅槃类能力替你承受了必死一击，但狩猎目标未能完成。"
            )
        if player.hp <= 0:
            deps._die(
                game, f"猎妖时不敌{target['target_name']}，身死道消", "SYS_BEAST_HUNT",
                offer_captive_possession=bool(target.get("non_story_combat")),
                death_cause='combat' if target.get('non_story_combat') else 'story',
            )
            result = "defeat_survived" if player.alive else "dead"
            deps._record_player_combat(game, target, resolution, result)
            return result, lead + ('肉身毁去，元婴保住了一命；请尽快处理神游状态。' if player.alive else f"你未能完成对妖兽的压制，反被{target['target_name']}所杀。")
        result = "defeat"
        deps._record_player_combat(game, target, resolution, result)
        return result, lead + f"你未达到狩猎所需的 {threshold:.1f} 倍准备优势，预案自动护送你负伤退走。"

    if resolution.outcome != "victory":
        if not lethal:
            result = "defeat"
            deps._record_player_combat(game, target, resolution, result)
            if target.get("war_id"):
                return result, lead + f"你在战场上不敌{target['target_name']}，败退回阵。"
            return result, lead + f"你在切磋中败给了{target['target_name']}，预案及时收手，无人伤及性命。"
        if resolution.retreat_impossible and resolution.death_prevented:
            result = "defeat_survived"
            deps._record_player_combat(game, target, resolution, result)
            return result, lead + (
                f"{target['target_name']}以三倍以上战力封死所有退路，逃脱预案失败；"
                "涅槃类能力替你承受了必死一击，才没有当场陨落。"
            )
        if player.hp <= 0:
            deps._die(
                game, f"不敌{target['target_name']}，身死道消", "SYS_COMBAT",
                death_cause='combat' if target.get('non_story_combat') else 'story',
            )
            captured = bool(player.alive and target.get('non_story_combat')
                            and deps._capture_defeated_ghost(game, target, rng))
            result = "controlled" if captured else "defeat_survived" if player.alive else "dead"
            deps._record_player_combat(game, target, resolution, result)
            if result == 'defeat_survived':
                return result, lead + '肉身毁去，元婴保住了一命；请尽快处理神游状态。'
            return result, lead + (
                f"你败给{target['target_name']}，魂体被拘入禁制。"
                if captured else (
                    f"敌方战力达到你方三倍以上，保命预案必定失败；你败给{target['target_name']}并身死。"
                    if resolution.retreat_impossible
                    else f"保命预案未能撕开退路，你败给{target['target_name']}并身死。"
                )
            )
        result = "defeat"
        deps._record_player_combat(game, target, resolution, result)
        return result, lead + f"你败给了{target['target_name']}，预案保存主要力量后自动脱离。"

    if target.get("capture"):
        if not resolution.capture_ready:
            result = "victory_escape"
            deps._record_player_combat(game, target, resolution, result)
            return result, lead + "你虽取得战场控制权，但神识、身法与封锁态势不足，对方仍然遁走。"
        result, capture_summary = deps._capture_cultivator(game, target, own_power, rng)
        deps._record_player_combat(game, target, resolution, result)
        return result, lead + capture_summary
    if resolved_captures and lethal and resolution.objective == "kill":
        result = "victory_controlled"
        deps._record_player_combat(game, target, resolution, result)
        return result, lead + "你以仙域镇压对手，使其失去战斗能力；镇压不自动等同于击杀。"
    if resolved_kills:
        deps._record_player_combat(game, target, resolution, "killed")
        return "killed", lead
    if resolution.capability_updates and target.get("disabled_combat_objects"):
        result = "victory"
        deps._record_player_combat(game, target, resolution, result)
        return result, lead + "指定战场目标已失去作用；器物与阵势不计为修士击杀。"
    if not lethal or resolution.objective == "repel":
        result = "victory"
        deps._record_player_combat(game, target, resolution, result)
        return result, lead + f"你达成击退目标，{target['target_name']}失去战意后退出交锋。"

    members = target.get("members") or [{
        "name": target["target_name"], "power": target_power,
        "realm_index": target["target_realm_index"], "npc_id": target.get("npc_id"),
        "path": target.get("path"),
        "faction_id": target.get("faction_id"), "race": target.get("race", "human"),
        "treasure_item_id": target.get("treasure_item_id"),
    }]
    victim = min(members, key=lambda member: float(member["power"]))
    victim_ratio = own_power / max(1.0, float(victim["power"]))
    pursuit_chance = min(
        0.99,
        0.52 + max(0.0, victim_ratio - 1.0) * 0.11
        + max(0.0, float(target.get("pursuit_chance_bonus", 0.0))),
    )
    if resolution.kill_ready and rng.uniform(0.0, 1.0) < pursuit_chance:
        return _settle_combat_kill(deps, game, target, resolution, victim, rng, lead)
    result = "victory_escape"
    deps._record_player_combat(game, target, resolution, result)
    return result, lead + f"你已击溃对方，但{victim['name']}仍在追击阶段摆脱封锁。"


def _settle_combat_kill(deps: CombatDependencies, game: GameState, target: dict[str, Any],
                        resolution: Any, victim: dict[str, Any], rng: random.Random, lead: str) -> tuple[str, str]:
    """Shared rewards and consequences for an actually resolved kill."""
    if victim.get('npc_id') in target.get('body_escaped_ids', []):
        return 'victory_escape', lead + f"{victim['name']}肉身已毁，元婴离体逃出，未结算击杀奖励。"
    player = game.player
    target["killed_member"] = victim
    infamy_before = player.infamy
    material_source = dict(victim)
    source_person = find_person(game, str(victim.get('npc_id') or ''), include_inactive=True)
    if source_person:
        material_source.update(spirit_root=source_person.spirit_root, realm_index=source_person.realm_index)
    else:
        source_cache = next((r.get('npc', {}) for r in game.encounter_npc_cache if r.get('id') == victim.get('npc_id')), {})
        if source_cache:
            material_source.update(spirit_root=source_cache.get('spirit_root'), realm_index=source_cache.get('realm_index', 0))
    tianji_spoils = deps._tianji_handle_npc_kill(game, str(victim.get("npc_id", "")))
    victim.update(in_combat=True, defending=bool(target.get("player_defending")),
                  execution=bool(target.get("execution")), penalty_handled=bool(target.get("penalty_handled")))
    if target.get("war_id"):
        victim["war_id"] = target["war_id"]
        victim["enemy_ambusher"] = bool(target.get("enemy_ambusher_id")
                                         and victim.get("npc_id") == target["enemy_ambusher_id"])
    loot = deps._apply_cultivator_kill(game, victim, rng)
    demonic_gain = deps._grant_demonic_kill_opportunity(player, int(victim["realm_index"]))
    spoils = f" 你夺得{'、'.join(loot)}。" if loot else ""
    spoils += tianji_spoils
    if target.get('non_story_combat') and not target.get('player_defending'):
        from ..system.secret_art_loot import grant as grant_secret_material
        spoils += grant_secret_material(game, material_source, rng, 'soul')
    infamy_text = f" 凶名 +{player.infamy - infamy_before:.0f}。"
    victim_path = str(victim.get("path", "dao"))
    if player.path == "monster" and victim_path != "monster" and not target.get("player_defending"):
        sha_text = ""
        if victim_path == "dao":
            infamy_rules = WORLD_SYSTEMS["infamy"]
            sha_gain = round(
                float(infamy_rules["monster_dao_kill_sha_base"])
                + int(victim["realm_index"]) * float(infamy_rules["monster_dao_kill_sha_realm_scale"])
            )
            sha_gain = deps._sage_scaled_gain(player, sha_gain, "sha_qi_gain_reduction")
            player.sha_qi += sha_gain
            sha_text = f" 煞气 +{sha_gain}。"
        result = "killed"
        deps._record_player_combat(game, target, resolution, result)
        return (
            result,
            lead + f"你在追击阶段击杀了{victim['name']}；妖修猎杀异道不沾因果。"
            + sha_text + infamy_text + spoils
            + (f" 杀戮炼化机缘 +{demonic_gain:.0f}。" if demonic_gain else ""),
        )
    if target.get("kill_karma", True) and not target.get("player_defending"):
        if victim.get("notorious"):
            reduction = min(player.karma, max(35.0, float(victim.get("notoriety", 0)) * 0.45))
            player.karma = max(0.0, player.karma - reduction)
            result = "killed"
            deps._record_player_combat(game, target, resolution, result)
            return result, lead + f"你在追击阶段诛杀恶贯满盈的{victim['name']}，因果 -{reduction:.0f}。{infamy_text}{spoils}" + (f" 杀戮炼化机缘 +{demonic_gain:.0f}。" if demonic_gain else "")
        karma_gain = round(18 + int(victim["realm_index"]) * 7)
        alliance = deps._race_alliance(game, player.world, deps._player_allegiance_race(player), str(victim.get("race", "human")))
        if alliance:
            karma_gain = round(karma_gain * float(alliance["kill_karma_multiplier"]) + float(alliance["kill_karma_flat"]))
        player.karma += karma_gain
        warning = f" 你违背了{alliance['name']}。" if alliance else ""
        result = "killed"
        deps._record_player_combat(game, target, resolution, result)
        return result, lead + f"你在追击阶段击杀了{victim['name']}，因果 +{karma_gain}。{warning}{infamy_text}{spoils}" + (f" 杀戮炼化机缘 +{demonic_gain:.0f}。" if demonic_gain else "")
    result = "killed"
    deps._record_player_combat(game, target, resolution, result)
    return result, lead + f"你在追击阶段击杀了{victim['name']}。{infamy_text}{spoils}" + (f" 杀戮炼化机缘 +{demonic_gain:.0f}。" if demonic_gain else "")


def _apply_cultivator_kill(deps: CombatDependencies, game: GameState, victim: dict[str, Any], rng: random.Random) -> list[str]:
    from ..system.npc_gear import collect_spoils
    loot = []
    player = game.player
    emit(game, "cultivator.killed", **victim)
    from ..achievement_kills import record as record_ghost_kill
    record_ghost_kill(game, victim)
    from ..system.spirit_voisinage import secondary, offers, grant
    source_npc = find_person(game, str(victim.get('npc_id') or ''))
    generated_dungeon_person = source_npc and source_npc.family_traits.get('dungeon_origin')
    if secondary(player.world) and int(victim.get('realm_index', 0)) >= 5 and not generated_dungeon_person:
        identity = str(victim.get('npc_id') or victim.get('id') or victim.get('name', ''))
        books = offers(game, 'kill', identity)
        looted = game.doctrine_state.setdefault('spirit_looted', [])
        if identity and identity not in looted:
            looted.append(identity)
            if books and rng.random() < .15:
                book = grant(game, books[0].id)
                game.history.append(HistoryRecord('SYS_SPIRIT_MANUAL_LOOT', 1, player.age,
                    '遗落仙法', identity, 'looted', f'从遗物中寻得《{book.name}》玉简。', {}, ['loot']))
    config = WORLD_SYSTEMS["faction_conflict"]
    infamy_config = WORLD_SYSTEMS["infamy"]
    player.infamy += float(infamy_config["kill_gain_base"]) + int(victim["realm_index"]) * float(infamy_config["kill_realm_scale"])
    if victim.get("notorious"):
        player.infamy += max(40.0, float(victim.get("notoriety", 0)) * 0.55)
    npc_id = victim.get("npc_id")
    if npc_id:
        for relation in [player.master, player.dao_companion, *player.disciples, *player.concubines, *player.dao_friends]:
            if relation and str(relation.get("npc_id") or relation.get("id")) == str(npc_id):
                relation["alive"] = False
                relation["death_reason"] = f"被{player.name}击杀"
        player.party = [row for row in player.party if str(row.get("id")) != str(npc_id)]
    npc = find_person(game, str(npc_id)) if npc_id else None
    if npc:
        war = next((row for row in game.wars if row.get("id") == victim.get("war_id")
                    and row.get("status") == "active" and row.get("world") == player.world
                    and any(npc.id in ids for ids in row.get("roster", {}).values())), None) if victim.get("war_id") else None
        if war:
            from ..system.war.combat import record_fallen
            record_fallen(deps, game, war, npc)
        else:
            kill_person(game, npc.id, f"被{player.name}击杀夺宝")
        player.party = [entry for entry in player.party if entry.get("id") != npc.id]
        if player.dao_companion and player.dao_companion.get("id") == npc.id:
            player.dao_companion["alive"] = False
            player.dao_companion["death_reason"] = npc.death_reason
        loot = collect_spoils(player, npc)
        from ..npc_custody import sync_offspring
        sync_offspring(game, npc)
    elif npc_id:
        cached = next((row for row in game.encounter_npc_cache if row.get("id") == npc_id), None)
        if cached:
            loot = collect_spoils(player, cached["npc"])
            game.encounter_npc_cache = [row for row in game.encounter_npc_cache if row.get("id") != npc_id]
    faction_id = victim.get("faction_id")
    race = str(victim.get("race", "human"))
    wartime_opponent = deps._is_wartime_opponent(game, str(faction_id) if faction_id else None, race)
    if faction_id:
        key = deps._hostility_key("sect", str(faction_id))
        if faction_id == player.faction_id:
            if not victim.get("enemy_ambusher"):
                deps._handle_same_sect_kill(game, str(faction_id), str(npc_id) if npc_id else None)
        elif not wartime_opponent and deps._kill_generates_hostility(game, "sect", str(faction_id), int(victim["realm_index"])):
            player.hostility[key] = player.hostility.get(key, 0) + float(config["kill_hostility_gain"])
        sect = game.sects.get(str(faction_id))
        if sect:
            deps._check_sect_extinction(game, sect)
    if (
        deps._world_supports(player.world, "races") and race != deps._player_allegiance_race(player)
        and not wartime_opponent
        and deps._kill_generates_hostility(game, "race", race, int(victim["realm_index"]))
    ):
        key = deps._hostility_key("race", race)
        player.hostility[key] = player.hostility.get(key, 0) + float(config["kill_hostility_gain"])
    return loot


def _kill_generates_hostility(deps: CombatDependencies, game: GameState, kind: str, target_id: str, victim_realm: int) -> bool:
    """Routine wartime and low-rank deaths do not mobilise an entire power."""
    player = game.player
    minimum = int(WORLD_SYSTEMS["faction_conflict"].get("kill_hostility_min_realm", {}).get(player.world, 0))
    if victim_realm < minimum:
        return False
    if kind == "race":
        relation = relations_for(game).get(race_pair(deps._player_allegiance_race(player), target_id), {})
        return relation.get("status") != "war"
    if kind == "sect" and player.faction_id and target_id in game.sects:
        relation = game.sect_relations.get(race_pair(player.faction_id, target_id), {})
        return relation.get("status") != "war"
    return True


def _is_wartime_opponent(deps: CombatDependencies, game: GameState, faction_id: str | None, race_id: str) -> bool:
    player = game.player
    player_race = deps._player_allegiance_race(player)
    for war in game.wars:
        if war.get("status") not in {"active", "peace_ready"}:
            continue
        deps._ensure_war_shape(game, war)
        target_id = faction_id if war.get("kind") == "sect" else race_id
        own_side = deps._player_war_side(game, war)
        target_side = deps._participant_side(war, target_id)
        if own_side and target_side and own_side != target_side:
            return True
    if race_id != player_race and relations_for(game).get(race_pair(player_race, race_id), {}).get("status") == "war":
        return True
    return bool(
        faction_id and player.faction_id and faction_id != player.faction_id
        and game.sect_relations.get(race_pair(player.faction_id, faction_id), {}).get("status") == "war"
    )


def _handle_same_sect_kill(deps: CombatDependencies, game: GameState, faction_id: str, current_victim_id: str | None = None) -> None:
    player = game.player
    config = WORLD_SYSTEMS["faction_conflict"]
    from ..system.sect_membership import clear_player_membership
    control_realm = int(config["control_realm"].get(player.world, 4))
    living = [
        npc for npc in game.sects[faction_id].npcs
        if npc.world == player.world and (npc.alive or npc.id == current_victim_id)
    ]
    is_first = not living or (player.realm_index, player.layer) >= max((npc.realm_index, npc.layer) for npc in living)
    warning_key = f"same_sect_kill:{faction_id}"
    hostility_key = deps._hostility_key("sect", faction_id)
    if player.realm_index < control_realm:
        clear_player_membership(player)
        player.hostility[hostility_key] = max(60.0, player.hostility.get(hostility_key, 0) + 45)
        summary = "你残杀同门，被当场逐出宗门并列入全宗通缉。"
        result = "expelled"
    elif not is_first and warning_key not in player.faction_warnings:
        player.faction_warnings.append(warning_key)
        summary = "宗门顺位第一的强者亲自降下法旨，警告你下不为例。"
        result = "warned"
        event = deps.events_by_id.get("EVT_SECT_FIRST_WARNING_001")
        if event:
            game.pending_event = deps._instantiate_event(event, game, random.Random(f"warning:{game.seed}:{player.age}"))
    elif not is_first:
        clear_player_membership(player)
        player.hostility[hostility_key] = max(90.0, player.hostility.get(hostility_key, 0) + 55)
        summary = "你无视顺位第一的警告再杀同门，宗门上下奉诛杀令追索你的性命。"
        result = "hunted"
    else:
        summary = "你位列宗门顺位第一，无人敢当面追究这次同门血案。"
        result = "suppressed"
    game.history.append(HistoryRecord(
        "SYS_SAME_SECT_KILL", 1, player.age, "同门血案", faction_id, result, summary,
        {"hostility": player.hostility.get(hostility_key, 0)}, ["system", "faction", "combat", "wanted"],
    ))


def _race_alliance(game: GameState, world: str, first: str, second: str) -> dict[str, Any] | None:
    if first == second:
        return None
    legacy=game.race_relations.get(race_pair(first,second))
    if legacy is not None and not legacy.get('adopted_world'):
        return None
    dynamic = relations_for(game, world).get(race_pair(first, second))
    if "races" in WORLD_SYSTEMS.get("world_profiles", {}).get(world, {}).get("supports", []) and dynamic is not None:
        if dynamic.get("status") in {"alliance", "vassal"}:
            return {
                "name": dynamic.get("name") or f"{RACE_DEFINITIONS[first]['name']}与{RACE_DEFINITIONS[second]['name']}盟约",
                "kill_karma_multiplier": 3.0, "kill_karma_flat": 60,
            }
        return None
    for alliance in RACE_SYSTEMS.get("alliances", []):
        if alliance.get("world") == world and {first, second} <= set(alliance.get("members", [])):
            return alliance
    return None


def _die(
    deps: CombatDependencies, game: GameState, reason: str, event_id: str, *,
    offer_captive_possession: bool = False,
    death_cause: str | None = None,
    survival_stage: str = 'body',
) -> None:
    if survival_stage not in {'body', 'spirit_failed', 'special'}:
        raise ValueError('未知存活结算入口')
    if not game.player.alive:
        return
    from ..system.soul_lifecycle import (
        rescue, death_excluded, lifespan_exhausted, survival_rank, try_wandering, settle_second,
    )
    # Each gate authorizes only the next check. No fallback may bypass an earlier gate.
    terminal = (survival_stage == 'special' or death_excluded(game, event_id, death_cause)
                or lifespan_exhausted(game.player))
    if not terminal and survival_rank(game.player) >= 4:
        if survival_stage == 'body' and try_wandering(game):
            return
        settle_second(game)
        if rescue(game, reason, event_id, death_cause):
            return
    game.player.alive = False
    game.player.hp = 0
    game.player.death_reason = reason
    game.pending_event = None
    game.history.append(HistoryRecord(
        event_id, 1, game.player.age, "此生落幕", None, "dead", reason,
        {"alive": [True, False]}, ["system", "death"],
    ))
    # Legacy offer_captive_possession is accepted for callers, never a post-death revival.


def _snapshot(player: Player) -> dict[str, Any]:
    return {
        "hp": round(player.hp, 2), "mp": round(player.mp, 2),
        "opportunity": round(player.opportunity, 2), "karma": round(player.karma, 2),
        "sha_qi": player.sha_qi,
        "infamy": round(player.infamy, 2),
        "hostility": dict(player.hostility),
        "imprisonment": copy.deepcopy(player.imprisonment),
        "party": [entry.get("id") for entry in player.party],
        "heart_demon": round(player.heart_demon, 2),
        "active_breakthrough_aids": list(player.active_breakthrough_aids),
        "awaiting_minor_breakthrough": player.awaiting_minor_breakthrough,
        "technique_level": player.technique.level if player.technique else None,
        "main_technique": player.technique.id if player.technique else None,
        "support_technique": player.support_technique.id if player.support_technique else None,
        "combat_techniques": [entry.id for entry in player.combat_techniques],
        "spirit_root": player.spirit_root, "body_training": player.body_training,
        "body_progress": round(player.body_progress, 2),
        "body_technique": player.body_technique.id if player.body_technique else None,
        "divine_sense_level": divine_sense_level(player),
        "divine_sense_technique": player.divine_sense_technique.id if player.divine_sense_technique else None,
        "prisoners": [entry.get("id") for entry in player.prisoners],
        "puppets": [entry.get("id") for entry in player.puppets],
        "foreign_souls": [entry.get("id") for entry in player.foreign_souls],
        "devouring_breakthrough_bonus": round(player.devouring_breakthrough_bonus, 4),
        "awaiting_body_breakthrough": player.awaiting_body_breakthrough,
        "lifespan": player.lifespan,
        "faction_id": player.faction_id,
        "faction_contribution": player.faction_contribution,
        "faction_reward_preference": player.faction_reward_preference,
        "faction_hp_bonus": player.faction_hp_bonus,
        "faction_mp_bonus": player.faction_mp_bonus,
        "faction_combat_bonus": player.faction_combat_bonus,
        "master": player.master.get("id") if player.master else None,
        "dao_companion": player.dao_companion.get("id") if player.dao_companion else None,
        "disciples": [entry.get("id") for entry in player.disciples],
        "disciple_requests": [entry.get("id") for entry in player.disciple_requests],
        "story_flags": list(player.story_flags),
        "world": player.world,
        "spirit_realm_attempted": player.spirit_realm_attempted,
        "tribulation_count": player.tribulation_count,
        "next_tribulation_age": player.next_tribulation_age,
        "inventory": {item.id: item.quantity for item in player.inventory},
        "alive": player.alive,
    }


def _diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    return {key: [before.get(key), value] for key, value in after.items() if before.get(key) != value}
