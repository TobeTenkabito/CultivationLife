from __future__ import annotations
from ..system.economy.presentation import public_economy
from ..system.economy.spirit_fields import field_operation_available, field_is_local
from ..system.economy.caravans import public_caravans
from ..system.economy.personal import public_personal
from ..system.economy.network_actions import public_network
from ..system.mentorship import public as public_mentorship
from ..system.mentorship_advanced import public as public_inheritance
from ..system.economy.enterprise_view import public_estates

from ..system.path_modifiers import modifier, pursuit_immunity, projected_resource
from ..rules import effective_infamy, effective_sha_qi, effective_karma
from ..system.instant_actions import public as instant_actions

from ..snapshot_copy import copy_plain_data
from typing import Any
from ..content_registry import PATH_NAMES, RACE_DEFINITIONS, ROOT_DEFINITIONS, ACTIONS, FACTION_DEFINITIONS, KARMA_FACTORS, REALMS, WORLD_SYSTEMS
from ..models import GameState, HistoryRecord, SectNpc
from ..rules import (
    combat_power_assessment_value,
    opportunity_required,
    public_player,
    technique_environment_multiplier,
    QI_NAMES,
    recommended_combat_power,
)
from ..system.transformation_system import public_transformation_system
from ..system.monster_bloodline_system import public_monster_bloodline
from ..system.concubine_system import gender_name
from ..system.immortal_aperture import public_aperture
from ..system.asura import public as public_asura
from ..system.upper_institutions import public_institution
from ..system.upper_voisinage import public_upper_voisinages
from ..system.combat_plan import public_plan
from ..system.tutorial_system import public_tutorial
from .dependencies import ViewPreparationDependencies
from ..relationship_records import RelationshipRecord
from ..spatial_people import accessible
from ..npc_custody import is_free
from ..system import buildings
from ..building_rules import qi_multiplier as cave_qi_multiplier
from ..building_schema import bind_context as bind_buildings


def prepare_view(deps: ViewPreparationDependencies, game: GameState) -> dict[str, Any]:
    """Build a response in the original order, including declared lazy repairs.

    This preparation phase may initialize derived state and award achievements.
    It has no save or annual-settlement capability. The separate snapshot
    projector neither accepts this contract nor sees the authoritative game.
    """
    def relationship_labels(npc):
        return {
            'realm_name': deps._npc_realm_name(npc),
            'spirit_root_name': ROOT_DEFINITIONS.get(npc.spirit_root, {'name': '灵根未明'})['name'],
            'path_name': PATH_NAMES.get(npc.path, npc.path),
            'race_name': RACE_DEFINITIONS.get(npc.race, {'name': npc.race})['name'],
            'gender_name': gender_name(npc.gender),
        }
    game._relationship_labels = relationship_labels
    for row in [game.player.master, game.player.dao_companion, *game.player.disciples,
                *game.player.dao_friends, *game.player.concubines, *game.player.disciple_requests]:
        if isinstance(row, RelationshipRecord):
            row._labels = relationship_labels
    history = []
    for entry in reversed(game.history):
        if deps._history_visible_in_world(entry, game):
            history.append(entry)
            if len(history) == 80:
                break
    history.reverse()
    deps._ensure_natal_artifact(game)
    from ..system.monster_identity import identity
    player_data = public_player(game.player)
    from ..system.combat_loadout import player_attributes
    player_data["attribute_setup"] = player_attributes(game)
    from ..system.trait_study import options, refinable_sources, source_name
    player_data["refinable_sources"] = list(refinable_sources(game.player))
    player_data["trait_study"] = options(game, game.player)
    player_data["artifact_source_names"] = {s: source_name(game, game.player, s) for trait in player_data["traits"]
                                            for s in trait["sources"] if s.startswith("artifact:")}
    from ..combat_attributes import LABELS, PHYSICAL, resistance
    from ..traits import attack_components
    setup = player_data["attribute_setup"]
    # Preview the equipped sources before battle against an unwarded target.
    sources = setup["attacks"] or {"body": {"name": "本体出手", "profile": PHYSICAL}}
    player_data["attack_preview"] = []
    for kind, source in sources.items():
        parts = attack_components(source["profile"], source.get("id"), setup, None, (), setup["ward"], kind=kind)
        player_data["attack_preview"].append(dict(kind=kind, name=source["name"],
            elements=[dict(element=key, share=row["share"], bonus=row["bonus"], multiplier=row["multiplier"])
                      for key, row in parts.items()]))
    player_data["attribute_resistances"] = {element:value for element in LABELS
        if (value := resistance(element, player_data["attribute_setup"]["traits"]))}
    from ..system.duel_techniques import public as public_duel
    player_data['duel_techniques'] = public_duel(game.player)
    player_data['duel_techniques']['can_configure'] = bool(game.player.alive and not game.player.imprisonment
                                                         and not game.pending_event and not game.active_trial)
    player_data.update(identity(game.player))
    player_data.update(raw_infamy=game.player.infamy, raw_karma=game.player.karma, raw_sha_qi=game.player.sha_qi,
                       infamy=effective_infamy(game.player), karma=projected_resource(game.player, "karma"), sha_qi=effective_sha_qi(game.player), effective_karma=effective_karma(game.player))
    natal_inventory_item = deps._natal_artifact_inventory_item(game)
    if natal_inventory_item:
        player_data["inventory"].insert(0, natal_inventory_item)
    from ..trait_repertoires import engraving_description
    from ..content_registry import source_trait_note
    from ..combat_attributes import engraving_origin
    crafted = {row["id"]: row for row in game.player.crafted_artifacts}
    for item in player_data["inventory"]:
        identity = engraving_origin(crafted.get(item.get("crafted_artifact_id"), item))
        note = engraving_description(identity)
        if not note and set(item.get("tags", ())) & {"artifact", "equipment"}:
            note = source_trait_note("artifact", identity)
        if item.get("technique_id"):
            note = source_trait_note("technique", item["technique_id"])
        if note and note not in (item.get("description") or ""):
            item["description"] = (item.get("description") or "") + note
    location_id = deps.maps.normalize_location(game.player.world, game.player.location_id)
    player_data["location_id"] = location_id
    player_data["location_name"] = deps.maps.location(game.player.world, location_id)["name"]
    player_data["qi_gain_efficiencies"] = deps.maps.qi_gain_efficiencies(game.player.world, location_id)
    guixu_session = (
        game.guixu_state.get("player_session")
        if isinstance(game.guixu_state, dict) else None
    )
    if guixu_session:
        dungeon = deps._guixu_definitions().get(str(guixu_session.get("dungeon_id", "")))
        layer = next(
            (
                row for row in (dungeon or {}).get("layers", [])
                if row.get("id") == guixu_session.get("layer_id")
            ),
            None,
        )
        if layer:
            concentrations = {
                source: float(value)
                for source, value in layer["qi_concentrations"].items()
            }
            player_data["qi_gain_efficiencies"] = {
                source: float(value)
                for source, value in layer["qi_gain_efficiencies"].items()
            }
            player_data["qi_environment"] = {
                "concentrations": concentrations,
                "display": [
                    {
                        "source": source,
                        "name": QI_NAMES[source],
                        "concentration": concentration,
                    }
                    for source, concentration in concentrations.items()
                ],
                "main_multiplier": (
                    round(technique_environment_multiplier(
                        game.player.technique, game.player.world, concentrations,
                    ), 4)
                    if game.player.technique else None
                ),
                "body_multiplier": (
                    round(technique_environment_multiplier(
                        game.player.body_technique, game.player.world, concentrations,
                    ), 4)
                    if game.player.body_technique else None
                ),
                "divine_sense_multiplier": (
                    round(technique_environment_multiplier(
                        game.player.divine_sense_technique, game.player.world, concentrations,
                    ), 4)
                    if game.player.divine_sense_technique else None
                ),
            }
    for relation in [player_data.get("master"), *player_data.get("disciples", []),
                     *player_data.get("disciple_requests", [])]:
        if relation:
            relation["can_interact"] = bool(game.player.alive and is_free(relation) and accessible(game, relation))
            relation["can_invite_faction"] = deps._relationship_can_join_faction(game, relation)
            relation["can_invite_guest"] = deps._intrigue_can_invite_guest(
                game, str(relation.get("id", "")),
            )
            relation["gender"] = str(relation.get("gender") or deps._stable_gender(str(relation.get("id", ""))))
            relation["gender_name"] = gender_name(relation["gender"])
            relation["can_recruit_concubine"] = bool(
                relation["gender"] == "female" and deps._rank(relation) <= deps._rank(game.player)
                and not any(str(row.get("id")) == str(relation.get("id")) for row in game.player.concubines)
            )
    from ..system.npc_contacts import availability
    from ..relationship_records import find_person
    for request in player_data.get('disciple_requests', []):
        npc = find_person(game, request.get('npc_id') or request['id'], include_inactive=True)
        reason = availability(game, npc, accepting_request=True)['disciple'] if npc else '人物身份已失效'
        request.update(can_accept=not reason, accept_reason=reason)
    sealed = game.player.sealed_cultivation
    player_data["cultivation_suppressed"] = bool(sealed or game.player.cultivation_suppression)
    from ..system.doctrine.voisinage_training import dao_ancestor
    player_data['dao_ancestor'] = dao_ancestor(game)
    if player_data['dao_ancestor']:
        player_data['realm_name'] += ' · 道祖'
    if sealed and not sealed.get('visit_only'):
        true_shell = SectNpc(
            "true-player", game.player.name, "", int(sealed["realm_index"]), int(sealed["layer"]),
            game.player.age, None,
        )
        player_data["true_realm_index"] = int(sealed["realm_index"])
        player_data["true_layer"] = int(sealed["layer"])
        player_data["true_realm_name"] = deps._npc_realm_name(true_shell)
        lower_name = WORLD_SYSTEMS["world_names"].get(game.player.world, game.player.world)
        player_data["realm_name"] += f"（{lower_name}压制；真实{player_data['true_realm_name']}）"
    secret_arts = deps._public_secret_arts(game.player)
    from ..system.secret_arts import project as project_secret_arts
    secret_arts.update(project_secret_arts(game))
    if game.player.cultivation_suppression:
        player_data["true_realm_name"] = secret_arts["true_realm_name"]
        player_data["realm_name"] += f"（秘法压制；原修为{secret_arts['true_realm_name']}）"
    player_data["external_realm_name"] = (
        secret_arts["concealment"]["realm_name"]
        if secret_arts["concealment"]["active"] else secret_arts["current_realm_name"]
    )
    infamy_config = WORLD_SYSTEMS["infamy"]
    coalition_threshold = float(
        WORLD_SYSTEMS["faction_conflict"]["demonic_coalition_infamy_threshold"]
        if game.player.path == "demonic"
        else WORLD_SYSTEMS["faction_conflict"]["coalition_infamy_threshold"]
    )
    player_data["infamy_assessment"] = (
        "威压全界，本界围杀势力已经低头"
        if f"world_coalition_subdued:{game.player.world}" in game.player.story_flags else
        "凶名震世，各方势力正在酝酿包围网"
        if effective_infamy(game.player) > coalition_threshold and not pursuit_immunity(game, "infamy") else
        "凶名已使修仙界明显警觉"
        if effective_infamy(game.player) >= float(infamy_config["alarmed_threshold"]) else
        "杀名渐传，同道开始戒备"
        if effective_infamy(game.player) >= float(infamy_config["respected_threshold"]) else
        "尚无显著凶名"
    )
    party = deps._public_party(game)
    player_data["combat_power"] = deps._player_intrinsic_combat_power(game.player)
    player_data["battle_power"] = deps._player_battle_power(game)
    player_data["expected_combat_power"] = recommended_combat_power(game.player.realm_index, game.player.layer)
    player_data["combat_power_assessment"] = combat_power_assessment_value(
        player_data["combat_power"], player_data["expected_combat_power"],
    )
    if game.debug_world_news:
        player_data["heart_demon"] = round(game.player.heart_demon, 1)
    years_to_tribulation = (
        max(0, game.player.next_tribulation_age - game.player.age)
        if game.player.next_tribulation_age is not None else None
    )
    trial_data = {
        "active": bool(game.active_trial),
        "kind": game.active_trial.get("kind") if game.active_trial else None,
        "step": game.active_trial.get("step_index", 0) + 1 if game.active_trial else None,
        "total_steps": len(game.active_trial.get("event_ids", [])) if game.active_trial else None,
        "allows_recovery_items": bool(game.active_trial and not game.active_trial.get('snapshot')),
    }
    if game.active_trial and game.active_trial.get("kind") == "heavenly_demon":
        completed = int(game.active_trial.get("base_rounds_completed", 0))
        minimum = int(WORLD_SYSTEMS["demonic_cultivation"]["heavenly_demon_tribulation"]["base_rounds"])
        queued_soul = game.active_trial.get("battle_runtime", {}).get("battle_kind") == "foreign_soul"
        trial_data.update(
            step=int(game.active_trial.get("total_battles", 0)) + 1,
            total_steps=minimum + int(game.active_trial.get("soul_battles", 0)) + int(queued_soul),
            minimum_rounds=minimum,
            base_rounds_completed=completed,
            total_battles=int(game.active_trial.get("total_battles", 0)),
            soul_battles=int(game.active_trial.get("soul_battles", 0)),
        )
    ranking_data = deps._public_spirit_ranking(game)
    new_achievements = deps._evaluate_achievements(game, ranking_data.get("player_rank"))
    # Cosmetic achievement grants are committed above, then exposed in this same response.
    from ..character_skins import public as public_skins
    player_data['character_skins'] = public_skins(game.player)
    from .actions.world_travel import plan_public_crossing
    travel_routes = []
    for destination in WORLD_SYSTEMS["world_profiles"]:
        try:
            plan = plan_public_crossing(game, destination, deps.maps)
        except ValueError:
            continue
        restoring = plan.mode.value == "sealed_return"
        lateral = plan.direction.value == 'lateral'
        label = "前往" if lateral else "返回" if restoring else "下界"
        target_shell = SectNpc("arrival", "", "", *plan.target_rank, 0, None, world=destination)
        travel_routes.append({"destination": destination, "direction": plan.direction.value,
                              "mode": plan.mode.value, "label": label + WORLD_SYSTEMS["world_names"][destination],
                               "hint": "循祖兽梦径往返；同阶界面不压制修为" if lateral else "循原路返界；返界后可解除秘法压制" if restoring and (sealed or {}).get('visit_only') else "解除界面压制，完整恢复封存道果" if restoring else
                              f"修为将受当地法则压制至{deps._npc_realm_name(target_shell)}；可循原路返界"})
    eligible = {row["destination"] for row in travel_routes}
    from ..system.trial_sites import public as public_trial_sites
    from ..system.dungeons.presentation import public as public_dungeons
    result = {
        "id": game.id,
        "seed": game.seed,
        "created_at": game.created_at,
        "updated_at": game.updated_at,
        "player": player_data,
        "pending_event": game.pending_event,
        "generated_event": {"pending": bool(game.generated_event_state.get("active")),
                            "last_result": copy_plain_data(game.generated_event_state.get("last_result"))},
        "trial_site": public_trial_sites(game, deps.maps),
        "dungeons": public_dungeons(game, deps.maps),
        "last_combat_report": copy_plain_data(game.last_combat_report),
        "settings": {**game.settings, 'manual_combat_plan': bool(game.player.combat_plan.get('manual')),
                     'puppet_supply':game.player.combat_plan.get('puppet_supply',True)},
        "combat_plan": public_plan(game.player),
        "tutorial": public_tutorial(game),
        "new_achievements": new_achievements,
        "secret_arts": secret_arts,
        "transformation_system": public_transformation_system(game.player),
        "monster_bloodline": public_monster_bloodline(game.player),
        "history": [entry.to_dict() for entry in reversed(history[-80:])],
        "debug_world_news": game.debug_world_news,
        "actions": ACTIONS,
        "rules": {"karma_factors": KARMA_FACTORS},
        "faction": deps._public_faction(game),
        "market": deps._public_market(game),
        "auction_system": deps._public_auction(game),
        "exchange_system": deps._public_exchange(game),
        "merchant_system": deps._public_merchant(game),
        "personal_economy": public_personal(game),
        "fleet_network": public_network(game, deps.maps),
        "mentorship": public_mentorship(game),
        "mentorship_advanced": public_inheritance(game),
        "spirit_field": deps._public_spirit_field(game.player) | {
            'operation_available': field_operation_available(game),
            'local_available': field_is_local(game),
        },
        "art_skills": deps._public_art_skills(game.player),
        "map": {**deps._public_map_with_ghost_parade(game, location_id), "economy": {
            **public_economy(game), "caravans": public_caravans(game, deps.maps, local=True),
            "enterprises": public_estates(game, deps.maps)}},
        "world_npcs": deps._public_world_npcs(game),
        "spirit_ranking": ranking_data,
        "race_system": deps._public_race_system(game),
        "war_system": deps._public_war_system(game),
        "world_route": deps._public_world_route(game),
        "heavenly_court": deps._public_heavenly_court(game),
        "yaochi": deps._public_yaochi(game),
        "golden_light": deps._public_golden_light(game),
        "natal_artifact": deps._public_natal_artifact(game),
        "crafting_system": deps._public_crafting_system(game),
        "formation_system": deps._public_formation_system(game),
        "intrigue_system": deps._public_intrigue_system(game),
        "sage_system": deps._public_sage_system(game),
        "guixu_tide": deps._public_guixu(game),
        "tianji_artifacts": deps._public_tianji(game),
        "aperture": public_aperture(game.player, game),
        "upper_voisinages": public_upper_voisinages(game.player, game),
        "upper_institution": public_institution(game),
        "doctrines": deps._public_doctrines(game),
        "family": deps._public_family(game),
        "governance": deps._public_governance(game),
        "dao_companion": deps._public_dao_companion(game),
        "dao_friends": deps._public_dao_friends(game),
        "personal_relations": deps._public_personal_relations(game),
        "concubine_system": deps._public_concubine_system(game),
        "party": party,
        "wanted": deps._public_wanted(game),
        "imprisonment": copy_plain_data(game.player.imprisonment),
        "demonic_system": deps._public_demonic_system(game.player, game),
        "asura": public_asura(game),
        "ghost_system": deps._public_ghost_system(game),
        "breakthrough": deps._public_major_breakthrough(game.player),
        "body_cultivation": deps._public_body_cultivation(game.player),
        "instant_actions": instant_actions(game.player),
        "world_travel": {
            "ascension_destination": modifier(game.player, "ascension_destination", "celestial" if game.player.world == "spirit" else "hell" if game.player.path == "ghost" else "monster_realm" if game.player.path == "monster" else "spirit"),
            "can_ascend_celestial": bool(
                modifier(game.player, "ascension_source", game.player.world == "spirit") and game.player.realm_index == 8
                and game.player.layer == REALMS[8].layers
                and game.player.opportunity >= opportunity_required(game.player)
                and (game.player.world == "hell" or game.player.path in {"dao", "buddhist", "confucian"})
                and not game.player.sealed_cultivation and not game.player.cultivation_suppression and not game.pending_event
                and not game.active_trial and game.player.alive
            ),
            "can_ascend_asura": bool(
                game.player.world == "true_demon" and game.player.realm_index == 8
                and game.player.layer == REALMS[8].layers
                and game.player.opportunity >= opportunity_required(game.player)
                and game.player.path == "demonic"
                and not game.player.sealed_cultivation and not game.player.cultivation_suppression and not game.pending_event
                and not game.active_trial and game.player.alive
            ),
            "routes": travel_routes,
            **{key: destination in eligible for key, destination in {
                "can_return_human": "human", "can_return_spirit": "spirit", "can_return_hell": "hell",
                "can_return_demon": "demon", "can_return_true_demon": "true_demon",
                "can_descend_spirit": "spirit", "can_return_celestial": "celestial",
                "can_descend_true_demon": "true_demon", "can_return_asura": "asura",
                "can_descend_phantom": "phantom_underworld", "can_descend_monster": "monster_realm",
                "can_return_nether": "nether",
            }.items()},
            "suppressed": bool(game.player.sealed_cultivation or game.player.cultivation_suppression),
        },
        "trial": trial_data,
        "tribulation": {
            "active": bool(game.active_trial and game.active_trial.get("kind") == "periodic_thunder"),
            "count": game.player.tribulation_count,
            "power": game.player.tribulation_power,
            "world_base_power_cap": deps._tribulation_base_power_cap(game.player.world),
            "next_age": game.player.next_tribulation_age,
            "years_remaining": years_to_tribulation,
        },
    }
    from ..system import spatial, talismans
    from ..system.monster_civilizations.core import marker
    result['buddhist_system'] = deps._public_buddhist(game)
    result['spatial'] = spatial.public(game)
    result['talismans'] = talismans.public(game)
    result['heavens'] = deps._public_heavens(game)
    result['monster_civilizations'] = marker(game)
    from ..system.authored_techniques import public as authored_public
    result['authored_techniques'] = authored_public(game)
    from ..system.immortal_artifacts import public as immortal_artifact_public
    result['immortal_artifacts'] = immortal_artifact_public(game)
    from ..system.soul_presentation import public as soul_public
    result['soul'] = soul_public(game)
    from ..system.sect_tasks.presentation import public as sect_tasks_public
    result['faction']['task_board'] = sect_tasks_public(game)
    result['player']['spirit_mode'] = result['soul']['mode']
    spatial_limit = spatial.cultivation_block_reason(game)
    if spatial_limit:
        result['breakthrough'].update(ready=False, enabled=False, met=False, reason=spatial_limit)
    if spatial.current(game):
        scene = spatial.current(game)
        result['player']['world_name'] = scene['name']
        result['player']['location_name'] = next(row['name'] for row in scene['locations'] if row['id'] == scene['location_id'])
        result['player']['qi_gain_efficiencies'] = spatial.current_qi(game)
        result['map'] = spatial.public_map(game)
        result['market'] = []
    bind_buildings(game)
    result['buildings'] = buildings.public(game)
    buildings.attach_overview(game, result['map'])
    result['player']['qi_gain_efficiencies'] = {source:value*cave_qi_multiplier(game.player)
        for source,value in result['player']['qi_gain_efficiencies'].items()}
    from ..system.npc_trait_view import attach_to_views
    attach_to_views(game, result)
    return result


def _history_visible_in_world(record: HistoryRecord, game: GameState) -> bool:
    if game.debug_world_news:
        return True
    legacy_sect_news = record.event_id in {
        "SYS_SECT_NPC_FALL", "SYS_SECT_NPC_DEPART", "SYS_SECT_NPC_BREAKTHROUGH", "SYS_SECT_RECRUIT",
    }
    if "world_news" not in record.tags and not legacy_sect_news:
        return True
    world_tags = {tag for tag in record.tags if tag.startswith("world:")}
    if not world_tags and legacy_sect_news:
        inferred_worlds = {
            definition.get("world", "human") for definition in FACTION_DEFINITIONS.values()
            if definition["name"] in record.summary
        }
        return not inferred_worlds or game.player.world in inferred_worlds
    if not world_tags:
        # A legacy aggregate may contain mixed-world news and cannot be safely
        # projected. Debug mode still exposes the original record verbatim.
        return False
    return "world:global" in world_tags or f"world:{game.player.world}" in world_tags
