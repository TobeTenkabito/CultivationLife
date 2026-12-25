from __future__ import annotations
from ...system.war.state import in_enemy_service

from ...npc_custody import is_free

import copy
from typing import Any
from ...content_registry import ITEM_CATALOG, REALMS, RACE_DEFINITIONS, TECHNIQUE_CATALOG, WORLD_SYSTEMS
from ...models import GameState, Player, SectNpc
from ...system.npc_system import attitude_label
from ...rules import breakthrough_opportunity_required
from ...system.cultivation_policy import ordinary_upper, bloodline_upper
from ...system.concubine_system import gender_name
from ..dependencies import CharacterViewDependencies


def _public_major_breakthrough(deps: CharacterViewDependencies, player: Player) -> dict[str, Any]:
    if player.cultivation_suppression:
        return {
            "kind": None, "ready": False, "enabled": False, "target_realm": None,
            "action_label": "突破瓶颈", "chance": None, "active_aids": [],
            "met": False, "reason": "当前修为受秘法压制，解除压制后方可继续修行与突破。",
            "missing_affinities": [],
        }
    if player.sealed_cultivation:
        upper_world = str(player.sealed_cultivation.get("upper_world", "spirit"))
        return {
            "kind": None, "ready": False, "enabled": False, "target_realm": None,
            "action_label": "突破瓶颈", "chance": None, "active_aids": [],
            "met": False, "reason": f"真实道果正受下界压制，返回{WORLD_SYSTEMS['world_names'].get(upper_world, upper_world)}后方可继续修行。",
            "missing_affinities": [],
        }
    from ...system.asura import active as asura_active
    is_asura = asura_active(player)
    kind = deps._manual_breakthrough_kind(player)
    at_bottleneck = kind is not None
    major = kind == "major"
    deterministic_monster_evolution = bool(major and player.path == "monster" and deps.bloodline_content_available())
    waiting = player.awaiting_major_breakthrough if major else player.awaiting_minor_breakthrough
    if (player.world == 'celestial' and player.realm_index >= 9) or is_asura:
        waiting = at_bottleneck
    requirement = deps._major_breakthrough_requirement(player) if major else {
        "met": True, "reason": "尚未抵达大境界瓶颈。", "missing_affinities": [],
    }
    from ..progression.upper_trials import eligible as upper_trial_eligible
    pure_trial = major and (upper_trial_eligible(player) or is_asura or
                            player.world == "celestial" and player.realm_index in {9,10,11})
    chance = (
        None if deterministic_monster_evolution or pure_trial
        else deps._breakthrough_chance(player, major=major) if at_bottleneck else None
    )
    active_aids = [
        {"id": item_id, "name": ITEM_CATALOG[item_id].name, "bonus": ITEM_CATALOG[item_id].breakthrough_bonus}
        for item_id in player.active_breakthrough_aids if item_id in ITEM_CATALOG
    ]
    if major:
        target_index = player.realm_index + 1
        target_name = (
            WORLD_SYSTEMS.get("demonic_cultivation", {}).get("realm_names", {}).get(str(target_index), REALMS[target_index].name)
            if target_index < len(REALMS) else None
        ) if player.path == "demonic" else (REALMS[target_index].name if target_index < len(REALMS) else None)
        action_label = "选择血脉进化" if deterministic_monster_evolution else "突破大境界"
    elif at_bottleneck:
        target_name = deps._minor_layer_target(player)
        action_label = "突破小境界"
        requirement["reason"] = (
            "阶段关隘已经圆满，可以服丹整备后手动冲关。"
            if player.layer in {3, 6} else
            "层级瓶颈已经圆满；本层冲击失败会为下一次累积专属成功率。"
        )
    else:
        target_name = None
        action_label = "突破瓶颈"
        if is_asura:
            opened = player.asura_cultivation.get('veins', {}).get(str(player.realm_index), 0)
            requirement.update(met=False, reason=(
                '须先完成五重煞元转化，再开辟魔脉。' if player.asura_cultivation.get('conversion', 0) < 5 else
                f'本层须先贯通 {player.layer * 3} 条魔脉，当前 {opened} 条；请前往魔脉面板。'
                if opened < player.layer * 3 else '当前已达摩诃九层圆满。'))
    return {
        "kind": kind,
        "opportunity_cost": breakthrough_opportunity_required(player),
        "ready": bool(waiting and at_bottleneck and player.opportunity >= breakthrough_opportunity_required(player)),
        "enabled": bool(
            player.alive and waiting and at_bottleneck
            and player.opportunity >= breakthrough_opportunity_required(player) and requirement["met"]
        ),
        "target_realm": target_name,
        "action_label": action_label,
        "chance": chance,
        "active_aids": active_aids,
        "progression_note": (
            ("修罗机缘无上限；每层先贯通三条魔脉再手动冲关，大境界须完成专属劫战。" if is_asura else
             "幽冥上境 · 血脉进化：积满机缘后前往血脉面板择定进化形态。" if deterministic_monster_evolution else
             "本界修为已至圆满，更高境界暂未开放。" if player.realm_index == 12 and (player.layer == 9 or bloodline_upper(player)) else
             "上境普通修行：机缘有上限，积满后手动冲关；阶段关隘与大境界沿用普通天劫。")
            if ordinary_upper(player) else ""
        ),
        **requirement,
    }


def _public_body_cultivation(deps: CharacterViewDependencies, player: Player) -> dict[str, Any]:
    maximum = int(WORLD_SYSTEMS["body_cultivation"]["max_layer"])
    required = deps._body_progress_required(player)
    ready = bool(
        player.body_technique and player.body_training < maximum
        and player.awaiting_body_breakthrough and player.body_progress >= required
    )
    return {
        "layer":player.body_training, "max_layer":maximum,
        "progress":round(player.body_progress, 1), "required":round(required, 1),
        "technique":copy.deepcopy(player.body_technique.__dict__) if player.body_technique else None,
        "ready":ready, "chance":deps._body_breakthrough_chance(player) if ready else None,
        "target_layer":player.body_training + 1 if player.body_training < maximum else None,
        "tribulation_damage_reduction":deps._body_tribulation_damage_reduction(player),
        "cultivation_breakthrough_bonus":player.body_training // 20 * float(WORLD_SYSTEMS["body_cultivation"]["cultivation_breakthrough_bonus_per_20_layers"]),
        "training_speed_multiplier":(
            float(WORLD_SYSTEMS.get("monster_cultivation", {}).get("body_training_multiplier", 1.5))
            if player.path == "monster" else 1.0
        ),
    }


def _public_dao_companion(deps: CharacterViewDependencies, game: GameState) -> dict[str, Any] | None:
    companion = game.player.dao_companion
    if not companion:
        return None
    result = copy.deepcopy(companion)
    result["gender"] = str(result.get("gender") or deps._stable_gender(str(result.get("id", ""))))
    result["gender_name"] = gender_name(result["gender"])
    result["can_recruit_concubine"] = bool(
        is_free(result) and result["gender"] == "female" and deps._rank(result) <= deps._rank(game.player)
        and not any(str(row.get("id")) == str(result.get("id")) for row in game.player.concubines)
    )
    technique_id = result.get("main_technique_id")
    result["main_technique_name"] = (
        TECHNIQUE_CATALOG[technique_id].name if technique_id in TECHNIQUE_CATALOG else "尚无主修功法"
    )
    result["same_cultivation"] = bool(deps._joint_companion_eligible(game.player))
    result["breakthrough_bonus"] = (
        float(WORLD_SYSTEMS["relationship"]["companion_breakthrough_bonus"])
        if result["same_cultivation"] else 0.0
    )
    result["combat_power"] = deps._relationship_combat_power(companion)
    result["in_party"] = any(entry.get("id") == companion.get("id") for entry in game.player.party)
    result["can_invite_party"] = bool(
        is_free(companion) and companion.get("world") == game.player.world
        and not result["in_party"] and not in_enemy_service(game, companion.get("id"))
        and len(game.player.party) < int(WORLD_SYSTEMS["party"]["max_companions"])
    )
    result["can_invite_faction"] = deps._relationship_can_join_faction(game, companion)
    result["can_invite_guest"] = deps._intrigue_can_invite_guest(
        game, str(companion.get("id", "")),
    )
    return result


def _public_dao_friends(deps: CharacterViewDependencies, game: GameState) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for friend in game.player.dao_friends:
        row = copy.deepcopy(friend)
        row["gender"] = str(row.get("gender") or deps._stable_gender(str(row.get("id", ""))))
        row["gender_name"] = gender_name(row["gender"])
        row["can_recruit_concubine"] = bool(
            is_free(row) and row["gender"] == "female" and deps._rank(row) <= deps._rank(game.player)
            and not any(str(entry.get("id")) == str(row.get("id")) for entry in game.player.concubines)
        )
        technique_id = str(row.get("main_technique_id", ""))
        row["main_technique_name"] = (
            TECHNIQUE_CATALOG[technique_id].name if technique_id in TECHNIQUE_CATALOG else "主修未明"
        )
        row["combat_power"] = deps._relationship_combat_power(friend)
        row["in_party"] = any(entry.get("id") == row.get("id") for entry in game.player.party)
        row["can_invite_party"] = bool(
            is_free(row) and row.get("world") == game.player.world and not row["in_party"]
            and not in_enemy_service(game, row.get("id"))
            and len(game.player.party) < int(WORLD_SYSTEMS["party"]["max_companions"])
        )
        row["can_invite_faction"] = deps._relationship_can_join_faction(game, friend)
        row["can_invite_guest"] = deps._intrigue_can_invite_guest(
            game, str(friend.get("id", "")),
        )
        result.append(row)
    return result


def _relationship_can_join_faction(deps: CharacterViewDependencies, game: GameState, relation: dict[str, Any]) -> bool:
    from ...system.sect_membership import recruiting
    if not recruiting(game,game.player.faction_id):return False
    sect = game.sects.get(game.player.faction_id or "")
    return bool(
        sect and not sect.extinct and sect.world == game.player.world
        and is_free(relation) and relation.get("world") == game.player.world
        and not deps._npc_faction_id(game, str(relation.get("id", "")))
    )


def _public_personal_relations(deps: CharacterViewDependencies, game: GameState) -> dict[str, list[dict[str, Any]]]:
    rules = WORLD_SYSTEMS["relationship"]
    high_threshold = float(rules["positive_affinity_threshold"])
    low_threshold = float(rules["hostile_affinity_threshold"])
    people = {npc.id:npc for npc in deps._all_world_npcs(game) if npc.alive and npc.world == game.player.world}
    relationship_labels: dict[str, str] = {}
    for label, entries in (
        ("师父", [game.player.master] if game.player.master else []),
        ("道侣", [game.player.dao_companion] if game.player.dao_companion else []),
        ("道友", game.player.dao_friends), ("弟子", game.player.disciples),
    ):
        for relation in entries:
            if relation and is_free(relation) and relation.get("world") == game.player.world:
                relationship_labels[str(relation.get("id"))] = label
                if str(relation.get("id")) not in people:
                    people[str(relation.get("id"))] = SectNpc(
                        str(relation.get("id")),str(relation.get("name","无名修士")),"旧识",
                        int(relation.get("realm_index",0)),int(relation.get("layer",1)),
                        int(relation.get("age",18)),relation.get("lifespan"),
                        spirit_root=str(relation.get("spirit_root","none")),path=str(relation.get("path","dao")),
                        race=str(relation.get("race","human")),world=str(relation.get("world",game.player.world)),
                        affinity=float(relation.get("affinity",0)), trait_state=relation.get("trait_state", {}),
                    )
    rows = [{
        "id":npc.id,"name":npc.name,"affinity":round(float(npc.affinity or 0),1),
        "attitude":attitude_label(npc.affinity or 0,0),"realm_name":deps._npc_realm_name(npc),
        "gender":npc.gender,"gender_name":gender_name(npc.gender),
        "can_recruit_concubine":bool(
            npc.gender == "female" and deps._rank(npc) <= deps._rank(game.player)
            and not any(str(entry.get("id")) == npc.id for entry in game.player.concubines)
        ),
        "can_invite_guest":deps._intrigue_can_invite_guest(game, npc.id),
        "relationship":relationship_labels.get(npc.id,"相识"),
        "faction_name":deps._faction_meta(game, deps._npc_faction_id(game,npc.id))["name"] if deps._npc_faction_id(game,npc.id) else None,
    } for npc in people.values() if float(npc.affinity or 0) >= high_threshold or float(npc.affinity or 0) <= low_threshold]
    return {
        "high":sorted((row for row in rows if row["affinity"] >= high_threshold),key=lambda row:-row["affinity"]),
        "low":sorted((row for row in rows if row["affinity"] <= low_threshold),key=lambda row:row["affinity"]),
    }


def _relationship_combat_power(deps: CharacterViewDependencies, relation: dict[str, Any]) -> float:
    if relation.get("loadout_version"):
        from ...relationship_schema import person_seed
        owner = getattr(relation, "person", None) or SectNpc.from_dict(person_seed(relation))
        return round(deps._npc_power(owner), 1)
    shell = SectNpc(
        str(relation.get("id", "relation")), str(relation.get("name", "无名")), "",
        int(relation.get("realm_index", 0)), int(relation.get("layer", 1)),
        int(relation.get("age", 1)), relation.get("lifespan"),
        spirit_root=str(relation.get("spirit_root", "none")),
        path=str(relation.get("path", "dao")), race=str(relation.get("race", "human")),
        world=str(relation.get("world", "human")), affinity=float(relation.get("affinity", 0)),
    )
    base = deps._npc_power(shell)
    technique = TECHNIQUE_CATALOG.get(str(relation.get("main_technique_id", "")))
    technique_bonus = technique.combat_bonus if technique else 0.0
    item_bonus = sum(
        ITEM_CATALOG[item_id].combat_bonus * int(quantity)
        for item_id, quantity in relation.get("items", {}).items() if item_id in ITEM_CATALOG
    )
    return round(base + technique_bonus + item_bonus, 1)


def _party_sources(deps: CharacterViewDependencies, game: GameState):
    """Resolve eligible allies once, before applying any observer-specific disguise."""
    from ...relationship_records import find_person
    from ...spatial_people import accessible
    seen = set()
    for reference in game.player.party:
        identity = str(reference.get("id", ""))
        if not identity or identity in seen or identity in game.intrigue_state.get('npc_prisons', {}):
            continue
        seen.add(identity)
        npc = deps._find_npc(game, identity)
        # A filtered original (deployed, held or in another instance) must
        # never re-enter combat through a friendship or spouse record.
        if npc is None and find_person(game, identity) is not None:
            continue
        if npc and (not is_free(npc) or npc.custody or npc.world != game.player.world):
            continue
        companion = game.player.dao_companion
        if companion and companion.get("id") == reference.get("id"):
            if is_free(companion) and accessible(game, companion):
                yield npc, companion
            continue
        if npc and npc.id not in game.relationship_npcs:
            yield npc, None
            continue
        relation = next((entry for entry in [game.player.master, *game.player.dao_friends, *game.player.disciples]
                         if entry and str(entry.get("id")) == identity), None)
        if relation and is_free(relation) and accessible(game, relation):
            yield npc, relation


def _combat_party(deps: CharacterViewDependencies, game: GameState) -> list[dict[str, Any]]:
    result = []
    for npc, relation in _party_sources(deps, game):
        if npc:
            result.append(dict(id=npc.id, name=npc.name, realm_index=npc.realm_index,
                               path=npc.path, combat_power=deps._npc_power(npc)))
        else:
            strength = relation.get("combat_power")
            result.append(dict(id=relation["id"], name=relation["name"], realm_index=relation["realm_index"],
                               path=relation.get("path", "dao"),
                               combat_power=strength if strength is not None else deps._relationship_combat_power(relation)))
    return result


def _public_party(deps: CharacterViewDependencies, game: GameState) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for npc, relation in _party_sources(deps, game):
        if relation and relation is game.player.dao_companion:
            companion = relation
            perception = deps._relationship_cultivation_perception(game, companion, "道侣")
            result.append({
                "id": companion["id"], "name": companion["name"],
                "realm_index": perception["realm_index"], "layer": perception["layer"],
                "realm_name": perception["realm_name"],
                "combat_power": perception["display_power"] or deps._relationship_combat_power(companion),
                "cultivation_concealment": {
                    key: value for key, value in perception.items()
                    if key not in {"realm_index", "layer", "realm_name", "display_power"}
                } if perception["concealed"] else None,
                "affinity": round(float(companion.get("affinity", 0)), 1), "attitude": "道侣",
                "can_interact":game.governance_actions.get(f"party_interaction:{companion['id']}") != game.player.age,
                "can_cross_spirit":bool(deps._party_crossing_candidate(game, str(companion["id"]))),
                "selected_for_crossing":bool(
                    game.player.joint_spirit_crossing
                    and str(game.player.joint_spirit_crossing.get("id")) == str(companion["id"])
                    and not game.player.joint_spirit_crossing.get("declined")
                ),
            })
            continue
        if relation is None:
            perception = deps._npc_cultivation_perception(game, npc)
            row = {
                "id": npc.id, "name": npc.name,
                "realm_index": perception["realm_index"], "layer": perception["layer"],
                "realm_name": perception["realm_name"],
                "combat_power": perception["display_power"] or deps._npc_power(npc),
                "cultivation_concealment": {
                    key: value for key, value in perception.items()
                    if key not in {"realm_index", "layer", "realm_name", "display_power"}
                } if perception["concealed"] else None,
                "affinity": round(npc.affinity or 0, 1), "attitude": attitude_label(npc.affinity or 0, 0),
            }
        else:
            perception = deps._relationship_cultivation_perception(game, relation)
            row = {
                "id":str(relation["id"]), "name":str(relation["name"]),
                "realm_index": perception["realm_index"], "layer": perception["layer"],
                "realm_name": perception["realm_name"],
                "combat_power": perception["display_power"] or deps._relationship_combat_power(relation),
                "cultivation_concealment": {
                    key: value for key, value in perception.items()
                    if key not in {"realm_index", "layer", "realm_name", "display_power"}
                } if perception["concealed"] else None,
                "affinity":round(float(relation.get("affinity",0)),1),
                "attitude":attitude_label(float(relation.get("affinity",0)),0),
            }
        row["can_interact"] = game.governance_actions.get(f"party_interaction:{row['id']}") != game.player.age
        row["can_cross_spirit"] = bool(deps._party_crossing_candidate(game, row["id"]))
        row["selected_for_crossing"] = any(str(entry.get("id")) == row["id"] for entry in game.player.joint_friend_crossing)
        result.append(row)
    return result


def _public_wanted(deps: CharacterViewDependencies, game: GameState) -> list[dict[str, Any]]:
    player = game.player
    threshold = float(WORLD_SYSTEMS["faction_conflict"]["wanted_threshold"])
    labels = {"sect": "宗门", "family": "家族", "race": "种族", "world": "修仙界包围网"}
    result = []
    for key, value in sorted(player.hostility.items()):
        if value <= threshold:
            continue
        kind, entity_id = key.split(":", 1)
        if deps._hostility_entity_state(game, key).get("status") != "active":
            continue
        display_name = (
            deps._hostility_name(key, game)
            if kind in {"sect", "family"} else
            RACE_DEFINITIONS.get(entity_id, {"name": entity_id})["name"]
            if kind == "race" else WORLD_SYSTEMS["world_names"].get(entity_id, entity_id) + "包围网"
        )
        result.append({
            "key": key, "kind": kind, "id": entity_id,
            "name": labels.get(kind, "势力"), "display_name": display_name,
            "hostility": round(value, 1),
        })
    return result
