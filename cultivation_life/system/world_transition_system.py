"""World movement: pure route planning, then one authoritative commit.

No DLC, merchant or engine imports. Business entry points authorize their own
costs/trials. Direction describes geography, never permission or cleanup.
"""
from __future__ import annotations
from ..relationship_records import RelationshipRecord, find_person
from ..npc_custody import sync_offspring
from .spatial_capabilities import site_key

import copy
from dataclasses import dataclass
from typing import Callable, Protocol
from ..models import GameState, SectNpc

from .world_transition_schema import (
    WorldTransitionRequest as WorldTransitionRequest,
    WorldTransitionPlan as WorldTransitionPlan,
    WorldTransitionResult as WorldTransitionResult,
    TransitionDirection as TransitionDirection,
    TransitionMode as TransitionMode,
    classify_transition as classify_transition,
    validate_transition_content as validate_transition_content,
)








class PermanentDeparturePort(Protocol):
    def __call__(
        self, game: GameState, *, keep_companion: bool = False,
        keep_friend_ids: set[str] | None = None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class WorldTransitionPorts:
    cancel_auction: Callable[[GameState], None]
    clear_market: Callable[[GameState], None]
    permanent_departure: PermanentDeparturePort
    move_npc: Callable[[SectNpc, str, int], None] | None = None


def cultivation_ceiling(systems, world, *, passage=False):
    profile = systems["world_profiles"][world]
    if passage and profile.get("passage_ceiling") is not None:
        value = profile["passage_ceiling"]
    elif "cultivation_ceiling" in profile:
        value = profile["cultivation_ceiling"]
    else:
        # Compatibility for old content documents, independent of NPC spawn caps.
        rules = systems.get("world_travel", {})
        prefix = {1: "human", 2: "spirit"}.get(profile["tier"])
        value = ({"realm_index": rules.get(f"{prefix}_suppression_realm", 5 if profile["tier"] == 1 else 8),
                  "layer": rules.get(f"{prefix}_suppression_layer", 3 if profile["tier"] == 1 else 9)} if prefix else None)
    return (int(value["realm_index"]), int(value["layer"])) if value else None


def normalized_seal(player):
    if not player.sealed_cultivation:
        return None
    seal = copy.deepcopy(player.sealed_cultivation)
    # The oldest saves predate every route except spirit -> human.
    seal.setdefault("return_world", seal.get("upper_world", "spirit"))
    seal.setdefault("suppressed_world", seal.get("lower_world", "human"))
    seal.setdefault("upper_world", seal["return_world"])
    seal.setdefault("lower_world", seal["suppressed_world"])
    return seal


def plan_world_transition(game, request, systems, maps):
    player = game.player
    profiles = systems["world_profiles"]
    source_instance = game.spatial_state.get('current') if player.world in {'rift', 'lost'} else None
    same_space_type = player.world == request.destination and player.world in {'rift', 'lost'}
    direction = (TransitionDirection.LATERAL if same_space_type else
                 classify_transition(profiles, player.world, request.destination))
    if not profiles[request.destination].get("enabled", False):
        raise ValueError("目标界面尚未开放")
    mode = TransitionMode(request.mode)
    if same_space_type and (mode != TransitionMode.RIFT or not request.instance_id
                            or request.instance_id == source_instance):
        raise ValueError('同类独立空间之间必须经有效裂缝前往不同实例')
    scene = game.spatial_state.get('instances', {}).get(request.instance_id)
    if request.destination in {'rift', 'lost'} and (mode != TransitionMode.RIFT or not scene):
        raise ValueError('进入独立空间必须提供真实目标实例')
    if request.instance_id and (request.destination not in {'rift', 'lost'} or not scene
            or (request.destination == 'lost') != (scene.get('kind') == 'lost')):
        raise ValueError('空间落点与目标实例不符')
    seal = normalized_seal(player)
    route = None
    if mode == TransitionMode.SEALED_RETURN:
        if (not seal or player.world != seal["suppressed_world"] or request.destination != seal["return_world"]
                or request.route_id != "sealed_return" or seal.get("merchant_passage")):
            raise ValueError("你没有可在目标上界复原的封存道果")
    elif mode in {TransitionMode.RIFT, TransitionMode.EXPULSION}:
        if request.route_id != f'{mode.value}:{player.world}:{request.destination}':
            raise ValueError('空间路线授权不匹配')
    else:
        route = next((row for row in systems["world_transition_routes"] if row["id"] == request.route_id), None)
        if (not route or not route["enabled"] or route["source"] != player.world
                or route["destination"] != request.destination or route["mode"] != mode.value):
            raise ValueError("此玩法没有获准的跨界路线")
    recovery = bool(route and route.get("seal_recovery"))
    if mode == TransitionMode.EXPEDITION:
        from .heavens.outpost_definitions import ENDPOINTS
        from .heavens.outpost_routes import paired, profile
        from ..person_assignments import outpost_lane_holder
        def crossing_eligible(row, unit, npc):
            a, b = (row['destination'], row['source']) if unit['phase'] == 'returning' else (row['source'], row['destination'])
            ceiling = cultivation_ceiling(systems, b)
            return (systems['world_profiles'][b]['enabled'] and (not ceiling or (npc.realm_index, npc.layer) <= ceiling)
                    and any(r['id'] == f'expedition:{a}:{b}' and r['enabled'] for r in systems['world_transition_routes']))
        if outpost_lane_holder(game, eligible=crossing_eligible, source=player.world, destination=request.destination) not in {None, game.id}:
            raise ValueError('开拓通道正有原门人通行，请等候通道空出')
        rows = game.heavens_state.get('runtime', {}).get('outposts', {}).values()
        authorized = any(
            (row['source'], row['destination']) == (player.world, request.destination)
            and row['issuer_id'] == game.id and row['status'] not in {'withdrawing', 'closed'}
            or (row['destination'], row['source']) == (player.world, request.destination)
            and row['issuer_id'] == game.id and row['visit'] and row['visit']['status'] == 'visiting'
            for row in rows)
        if (not authorized or player.world not in ENDPOINTS or request.destination not in ENDPOINTS
                or player.location_id != ENDPOINTS[player.world] or request.arrival_location != ENDPOINTS[request.destination]
                or not paired(player.world, request.destination) or seal or player.cultivation_suppression
                or not profile(player.world)['minimum'] <= player.realm_index <= profile(player.world)['maximum']):
            raise ValueError('缺少当前落点的开拓往返许可，或修为不符')
        if (player.party or any(n.alive and n.roster_state == 'held' and (n.custody or {}).get('holder_id') == game.id
                               for n in game.inactive_npcs.values())):
            raise ValueError('开拓通道只容本人，须先安置同行者与俘虏')
    if mode == TransitionMode.STUDY:
        from ..person_assignments import route_occupied
        if route_occupied(game, player.world, request.destination, exclude=game.id):
            raise ValueError('个人通道已被回访人物占用，请等候通道空出')
        from .heavens.definitions import VISIT_DESTINATIONS, default_site
        runtime = game.heavens_state.get('runtime', {})
        echoes = ([runtime['sea_echo']] if runtime.get('sea_echo') else []) + list(runtime.get('contacts', {}).values())
        authorized = False
        for echo in echoes:
            origin = default_site(echo['id'])
            destination = default_site(VISIT_DESTINATIONS[echo['id']])
            visit = echo.get('visit')
            outgoing = echo.get('correspondence_completed') and (not visit or visit['status'] == 'preparing')
            returning = visit and visit['status'] == 'visiting'
            for allowed, source, target in ((outgoing, origin, destination), (returning, destination, origin)):
                if (allowed and player.world == source.world and player.location_id == source.location_id
                        and request.destination == target.world and request.arrival_location == target.location_id):
                    authorized = True
        if not authorized or seal or player.realm_index < 9 or player.cultivation_suppression:
            raise ValueError('缺少当前地点的个人访学许可')
        if (player.party or any(n.alive and n.roster_state == 'held' and (n.custody or {}).get('holder_id') == game.id
                               for n in game.inactive_npcs.values())):
            raise ValueError('个人访学路线仅容一人，不能携带队伍或俘虏')
    if seal and mode not in {TransitionMode.SEALED_RETURN, TransitionMode.PASSAGE, TransitionMode.RIFT, TransitionMode.EXPULSION} and not recovery:
        raise ValueError("请先返回原界解除现有封印，不能叠加跨界封印")
    if seal and mode == TransitionMode.PASSAGE and not seal.get("merchant_passage"):
        raise ValueError("普通下界封印须循原路返界解除")
    current = (player.realm_index, player.layer)
    actual = (int(seal["realm_index"]), int(seal["layer"])) if seal else current
    if mode == TransitionMode.EXPEDITION:
        ceiling = cultivation_ceiling(systems, request.destination)
        if ceiling and actual > ceiling:
            raise ValueError('实际修为超过开拓目的界面承载；本路线不代办封印')
    target, action = current, "none"
    if mode == TransitionMode.SEALED_RETURN or recovery or (seal and mode in {TransitionMode.RIFT, TransitionMode.EXPULSION}):
        if not seal:
            raise ValueError("没有需要恢复的道果")
        target, action = actual, "restore"
    elif mode in {TransitionMode.SEALED_DESCENT, TransitionMode.PASSAGE}:
        ceiling = cultivation_ceiling(systems, request.destination, passage=mode == TransitionMode.PASSAGE)
        if ceiling and actual > ceiling:
            target, action = ceiling, "seal"
        elif mode == TransitionMode.SEALED_DESCENT and player.cultivation_suppression and not seal:
            # Suppression already lowered the body rank: record the journey,
            # without replacing the secret art's separate true-rank snapshot.
            action = "visit"
        elif seal:
            target, action = actual, "restore"
    location = request.arrival_location or maps.default_location(request.destination)
    site = maps.location(request.destination, location)
    if mode != TransitionMode.RIFT and target[0] < int(site.get("min_realm_index", 0)):
        raise ValueError("跨界落点的境界要求高于你抵达后的修为")
    return WorldTransitionPlan(player.world, request.destination, direction, mode, request.route_id,
                               request.reason, location, current, target, action, copy.deepcopy(player.sealed_cultivation),
                               site_key(game), source_instance, request.instance_id)


def apply_world_transition(game, plan, ports, *, entourage=None):
    """Commit a validated plan. Market generation stays at the action's RNG boundary.

    The engine's market adapter finalizes the invalidated market after court,
    founder and event effects, preserving the established seeded RNG order.
    """
    from ..rules import max_hp, max_mp
    player = game.player
    if (player.world != plan.source or (player.realm_index, player.layer) != plan.source_rank
            or player.sealed_cultivation != plan.seal_snapshot
            or plan.source_instance != (game.spatial_state.get('current') if player.world in {'rift', 'lost'} else None)
            or plan.source_location is not None and site_key(game) != plan.source_location):
        raise ValueError("跨界计划已失效，请重新规划")
    from ..regional_context import synchronize
    synchronize(game, [plan.source, plan.destination], entering=True)
    game.map_journey = None
    hp, mp = player.hp / max(1, max_hp(player)), player.mp / max(1, max_mp(player))
    ports.cancel_auction(game)
    # Every route shares this boundary, including rifts and reversible visits.
    source_scope = f'{plan.source}:{plan.source_instance}' if plan.source_instance else plan.source
    destination_scope = f'{plan.destination}:{plan.destination_instance}' if plan.destination_instance else plan.destination
    player.infamy_by_scope[source_scope] = player.infamy
    player.race_hostility_by_world[source_scope] = {
        key: value for key, value in player.hostility.items() if key.startswith('race:')}
    player.hostility = {key: value for key, value in player.hostility.items() if not key.startswith('race:')}
    player.hostility.update(player.race_hostility_by_world.get(destination_scope, {}))
    if plan.mode in {TransitionMode.PROGRESSION, TransitionMode.EXPULSION}:
        keep_companion, keep_ids = False, set()
        if entourage:
            keep_companion, keep_ids = entourage.commit(game, plan.destination,
                move_npc=ports.move_npc, arrival_location=plan.arrival_location)
        ports.permanent_departure(game, keep_companion=keep_companion, keep_friend_ids=keep_ids)
    seal = normalized_seal(player)
    if plan.seal_action in {"seal", "visit"}:
        seal = seal or {"realm_index": player.realm_index, "layer": player.layer,
                        "lifespan": player.lifespan, "return_world": plan.source, "upper_world": plan.source,
                        "tribulation_remaining": max(0, player.next_tribulation_age - player.age)
                        if player.next_tribulation_age is not None else None}
        seal.update(suppressed_world=plan.destination, lower_world=plan.destination,
                    route_id=plan.route_id, reason=plan.reason, hp_ratio=hp, mp_ratio=mp)
        if plan.seal_action == "visit":
            seal['visit_only'] = True
        if plan.mode == TransitionMode.PASSAGE:
            seal["merchant_passage"] = True
        player.sealed_cultivation = seal
        player.realm_index, player.layer = plan.target_rank
    elif plan.seal_action == "restore":
        player.realm_index, player.layer = plan.target_rank
        if not seal.get('visit_only'):
            player.lifespan = seal.get("lifespan")
            remaining = seal.get("tribulation_remaining")
            player.next_tribulation_age = player.age + int(remaining) if remaining is not None else None
        player.sealed_cultivation = None
    player.world = plan.destination
    from .soul_lifecycle import second_person
    second = second_person(game)
    if second and plan.mode == TransitionMode.PROGRESSION:
        from .combat.npc_lifecycle import move_world
        from ..content_registry import WORLD_SYSTEMS
        move_world(second, plan.destination, player.age, WORLD_SYSTEMS.get('transcendent_combat', {}))
    if second:
        second.location_id = None
    player.nascent_state.pop('refining', None)
    game.spatial_state['current'] = plan.destination_instance
    player.infamy = player.infamy_by_scope.get(destination_scope, 0.0)
    player._renown_scope = destination_scope
    player.location_id = plan.arrival_location
    if plan.source == 'celestial' and not player.immortal_power_converted:
        player.immortal_conversion_paused_age = player.age
    if plan.destination == 'celestial' and not player.immortal_power_converted:
        if player.immortal_conversion_last_age is None:
            player.immortal_conversion_last_age = player.age
            player.immortal_conversion_checked_units = 0
        elif player.immortal_conversion_paused_age is not None:
            player.immortal_conversion_last_age += max(0, player.age - player.immortal_conversion_paused_age)
        player.immortal_conversion_paused_age = None
    if plan.mode != TransitionMode.PROGRESSION:
        for npc in game.inactive_npcs.values():
            if npc.alive and npc.roster_state == "held" and (npc.custody or {}).get("holder_id") == game.id:
                if ports.move_npc:
                    ports.move_npc(npc, plan.destination, player.age)
                else:
                    npc.world = plan.destination
                if (npc.custody or {}).get('kind') != 'second_nascent':
                    scene = game.spatial_state.get('instances', {}).get(plan.destination_instance)
                    npc.location_id = scene['location_id'] if scene else plan.arrival_location
                sync_offspring(game, npc)
        player.party = []
        player.awaiting_major_breakthrough = False
        player.awaiting_minor_breakthrough = False
        player.awaiting_spirit_realm_crossing = False
        # A rift (including immediate expulsion on landing) is not an attempt.
        if plan.mode not in {TransitionMode.RIFT, TransitionMode.EXPULSION}:
            player.active_breakthrough_aids = []
        player.hp, player.mp = max_hp(player) * hp, max_mp(player) * mp
    if plan.destination == 'celestial' and not player.immortal_power_converted:
        player.mp = min(player.mp, max_mp(player) * player.immortal_conversion_stage / 5)
    ports.clear_market(game)
    result = WorldTransitionResult(plan.source, plan.destination, plan.direction, plan.mode,
                                   plan.route_id, bool(player.sealed_cultivation))
    game._pending_world_market = result
    return result


def finish_world_transition(game, rng, refresh_market):
    """Finish at the existing action boundary, after all business RNG draws."""
    pending = getattr(game, "_pending_world_market", None)
    if pending and game.player.world != pending.destination:
        raise ValueError("跨界坊市结算与目的界面不一致")
    changed = refresh_market(game, rng)
    if pending:
        del game._pending_world_market
    return changed


@dataclass(frozen=True, slots=True)
class EntourageManifest:
    companion_kept: bool
    survivor_ids: frozenset[str]
    survivor_names: tuple[str, ...]
    fallen_names: tuple[str, ...]
    snapshots: tuple[tuple[str, bool, str], ...]

    def __iter__(self):
        yield self.companion_kept
        yield set(self.survivor_ids)
        yield list(self.survivor_names)
        yield list(self.fallen_names)

    def commit(self, game, destination, *, move_npc=None, arrival_location=None):
        player = game.player
        records = [*player.dao_friends, *([player.dao_companion] if player.dao_companion else [])]
        settled = set()
        for npc_id, alive, reason in self.snapshots:
            if npc_id in settled:
                continue
            settled.add(npc_id)
            # Bound relationship views already write to the NPC. Only legacy
            # temporary dictionaries need their own update alongside the person.
            for row in records:
                if str(row.get("id")) != npc_id or isinstance(row, RelationshipRecord):
                    continue
                if alive:
                    if move_npc:
                        move_npc(row, destination, player.age)
                    else:
                        row["world"] = destination
                    if arrival_location is not None:
                        row['location_id'] = arrival_location
                else:
                    row.update(alive=False, death_reason=reason)
            npc = find_person(game, npc_id, include_inactive=True)
            if npc is not None:
                if alive:
                    if move_npc:
                        move_npc(npc, destination, player.age)
                    else:
                        npc.world = destination
                    if arrival_location is not None:
                        npc.location_id = arrival_location
                    npc.departed_age, npc.departure_reason = npc.age, reason
                else:
                    npc.alive, npc.death_reason = False, reason
                sync_offspring(game, npc)
        return self.companion_kept, set(self.survivor_ids)
