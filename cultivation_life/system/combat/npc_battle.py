"""Bounded NPC-only engagements using the same voisinage/tier arbitration.

NPC combat still uses a compact conventional exchange. It cannot bypass a
voisinage by adding power, rolling an unrelated casualty or resetting resources.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping

from .contracts import CapabilitySource, Combatant, voisinage_definitions, resolve_source
from .voisinages import VoisinageBattle
from .ordinary import exchange_damage
from .npc_lifecycle import prepare, commit_condition


@dataclass(frozen=True)
class NpcEngagement:
    outcome: str
    killed: tuple[str, ...]
    suppressed: tuple[str, ...]
    rounds: tuple[dict[str, Any], ...]
    escaped: tuple[str, ...] = ()


def resolve_local_engagement(attackers, defenders, config, rng, *, now=None, sources=None,
                             attacker_objective='repel', defender_objective='repel'):
    """Actual bounded encounters, including mortals, with persistent wounds.

    Repelling a combatant does not capture them or transfer a map location.
    Higher capabilities use the existing arbitration and resource settlement.
    """
    special = resolve_npc_engagement(attackers, defenders, config, rng, now=now, sources=sources,
                                    attacker_objective=attacker_objective, defender_objective=defender_objective)
    if special is not None:
        return special
    if not attackers or not defenders:
        raise ValueError('局部交战须有双方实际人物')
    vitality = {'player': 1.0, 'enemy': 1.0}
    powers = {side: sum(max(1.0, power) for _, power in roster)
              for side, roster in [('player', attackers), ('enemy', defenders)]}
    rounds = []
    for index in range(8):
        damage = {side: exchange_damage(powers[other] * vitality[other], powers[side],
                    powers[other] / powers[side], rng.uniform(.9, 1.1),
                    coefficient=.135, minimum=.045, maximum=.42)
                  for side, other in [('player', 'enemy'), ('enemy', 'player')]}
        for side in vitality:
            vitality[side] = max(0.0, vitality[side]-damage[side])
        rounds.append(dict(round=index+1, player_condition=vitality['player'], enemy_condition=vitality['enemy']))
        if min(vitality.values()) <= (0 if 'kill' in {attacker_objective, defender_objective} else .3):
            break
    killed = []
    for side, roster in [('player', attackers), ('enemy', defenders)]:
        for npc, _ in roster:
            lethal = (defender_objective if side == 'player' else attacker_objective) == 'kill'
            if lethal:
                commit_condition(npc, dict(vitality=vitality[side], body=vitality[side], suppressed=False),
                                 lethal=True, now=now)
                if not npc.alive:
                    killed.append(npc.id)
            else:
                npc.wounds = min(4, npc.wounds + max(1, int((1-vitality[side])*3)))
    difference = vitality['player']-vitality['enemy']
    outcome = 'stalemate' if abs(difference) < .08 else 'victory' if difference > 0 else 'defeat'
    return NpcEngagement(outcome, tuple(killed), (), tuple(rounds))


def resolve_npc_engagement(attackers: list[tuple[Any, float]], defenders: list[tuple[Any, float]],
                           config: Mapping[str, Any], rng: Any, *, max_rounds: int = 5,
                           now: float | None = None,
                           sources: Mapping[str, CapabilitySource] | None = None,
                           attacker_objective: str = "kill", defender_objective: str = "kill") -> NpcEngagement | None:
    # Most background encounters are mortal. Do not parse definitions or build
    # a voisinage battle for them, and preserve the legacy RNG sequence.
    from ..cultivation_ranks import npc_golden_light
    from ..combat_loadout import npc_attribute_sources
    sources = npc_attribute_sources(attackers, defenders, sources)
    if not sources and not any(npc.transcendence or (npc.immortal_body_level and npc_golden_light(npc))
                               for roster in (attackers, defenders) for npc, _ in roster):
        return None
    definitions = voisinage_definitions(config)
    owners = {npc.id: npc for npc, _ in [*attackers, *defenders]}
    resources = {}
    units = []
    for side, roster in (("player", attackers), ("enemy", defenders)):
        for npc, power in roster:
            source = (sources or {}).get(npc.id)
            imitation = bool(source and any(d.id.startswith('spirit:') for d in source.voisinages))
            resources[npc.id] = prepare(npc, now, config, imitation=imitation)
            capabilities = resolve_source(resources[npc.id].state, definitions, (sources or {}).get(npc.id))
            if capabilities.technique_effects:
                from ..npc_mana import prepare as prepare_mana
                from ..technique_effect_provider import context as technique_context
                mana = prepare_mana(npc, now)
                capabilities = replace(capabilities, mana_capacity=mana['capacity'], mana_initial=mana['current'],
                                       technique_context=technique_context(npc))
            from ..divine_lights import profile
            lights,levels=profile(npc)
            from ..wuyun import profile as aggregate_profile
            from ..monster_body import profile as monster_profile
            from ..ghost_body import profile as ghost_profile
            capabilities=replace(capabilities,divine_lights=lights,divine_light_levels=levels,
                                 body_mechanisms=aggregate_profile(npc) or monster_profile(npc) or ghost_profile(npc),body_voisinage_resistance=0.)
            if capabilities.resource_link != "independent":
                raise ValueError("NPC resources must be independent")
            from ..cultivation_ranks import rank_for
            multiplier = 1 + .5 * max(0, (npc.realm_index - 9) * 3 + (npc.layer - 1) // 3) if npc.world == 'celestial' else 1
            capabilities = replace(capabilities, ward_tier=2 if npc_golden_light(npc) else 1, ward_cost=0, investment_limit=max((d.max_investment for d in capabilities.voisinages), default=0) * multiplier)
            units.append(Combatant(npc.id, npc.name, side, max(1.0, power), capabilities,
                                   cultivation_rank=rank_for(npc.realm_index, npc.layer),
                                   body_integrity=max(.01, 1 - npc.wounds * .15)))
    from ...traits import SPECIAL_EFFECTS, has_attack_engraving
    battle = VoisinageBattle(units, contest_ratio=float(config.get("contest_ratio", 1.25)))
    if not battle.enabled and not any(s.unit.capabilities.attributes.get("ward") or has_attack_engraving(s.unit.capabilities.attributes) or
            set(s.unit.capabilities.attributes.get("traits", ())) & set(SPECIAL_EFFECTS["unarmed_npc_combat"]) for s in battle.units.values()):
        return None  # No combat RNG or combat costs on the conventional path.
    battle.set_objectives(attacker_objective, defender_objective)
    ongoing_rules = any(row['trigger'] != 'battle_start' for u in units for row in u.capabilities.semantic_rules)
    reports = []
    for round_no in range(1, max(1, min(8, max_rounds)) + 1):
        p = max(0.0, 1 - battle.ordinary_loss("player"))
        e = max(0.0, 1 - battle.ordinary_loss("enemy"))
        frame = battle.begin_round(round_no, player_condition=p, enemy_condition=e, player_mp=1, enemy_mp=1,
                                   rng=rng,first_side='player' if battle.totals['player']>=battle.totals['enemy'] else 'enemy')
        if frame.ordinary and battle.verdict() is None:
            p_power, e_power = battle.totals["player"], battle.totals["enemy"]
            semantic = battle.semantic_ordinary_start()
            if battle.techniques or battle.semantics:
                p = max(0., 1 - battle.ordinary_loss('player'))
                e = max(0., 1 - battle.ordinary_loss('enemy'))
            p_initiative = battle.first_initiative('player')
            e_initiative = battle.first_initiative('enemy')
            first = p_initiative * p_power * (semantic['player']['mobility'] + semantic['player']['sense']) >= e_initiative * e_power * (semantic['enemy']['mobility'] + semantic['enemy']['sense'])
            if frame.divine_first is not None:first=frame.divine_first=='player'
            after = battle.semantic_initiative(first)
            for side in ('player', 'enemy'):
                for stat in semantic[side]:
                    semantic[side][stat] *= after[side][stat]
            ps, es = semantic['player'], semantic['enemy']
            dealt = exchange_damage(p_power * p * ps['might'] * ps['sustain'], e_power * (.72 + .28 * e) * es['guard'], p_power * ps['breach'] / (e_power * es['guard']),
                                    rng.uniform(.90, 1.10), coefficient=.135, minimum=.045, maximum=.42)
            received = exchange_damage(e_power * e * es['might'] * es['sustain'], p_power * (.72 + .28 * p) * ps['guard'], e_power * es['breach'] / (p_power * ps['guard']),
                                       rng.uniform(.90, 1.10), coefficient=.135, minimum=.045, maximum=.42)
            # Compact equivalent of the player initiative/morale disadvantages.
            morale = {side: sum(s.morale * s.unit.power for s in battle.units.values() if s.unit.side == side)
                            / battle.totals[side] for side in ('player', 'enemy')}
            factors = {side: (.6 + .4 * morale[side] / 100) * (.65 + .35 * frame.stat_factors[side]['sense'])
                       for side in ('player', 'enemy')}
            if ongoing_rules or p_initiative != 1. or e_initiative != 1.:
                factors['player'] *= ps['sense'] * (1.05 if first else .97)
                factors['enemy'] *= es['sense'] * (.97 if first else 1.05)
            battle.ordinary_damage(dealt * factors['player'], received * factors['enemy'],breach_ratios={
                'player':p_power*ps['breach']/(e_power*es['guard']),
                'enemy':e_power*es['breach']/(p_power*ps['guard'])})
        battle.finish_round(player_mp=1, enemy_mp=1)
        reports.append({"round": round_no, "voisinage": battle.report(), "events": list(frame.events)})
        if battle.verdict() is not None:
            break
    killed, suppressed, escaped = [], [], []
    for update in battle.updates():
        npc = owners[update["id"]]
        resources[npc.id].commit(update["current"])
        if 'mana_current' in update and npc.ordinary_mana is not None:
            from ..npc_mana import commit as commit_mana
            commit_mana(npc, update['mana_current'])
        body_escaped=commit_condition(npc, update, lethal=True, now=now)
        # UnitState already withdraws ordinary people at 12% vitality. Publish
        # that actual withdrawal so a campaign cannot redeploy the same person
        # as a fresh, full-condition defender in its next exchange.
        withdrew=(0<update['vitality']<=.12 and not update['escape_locked'] and not update['suppressed'])
        if update['escaped'] or body_escaped or withdrew:escaped.append(npc.id)
        if update["suppressed"]:
            suppressed.append(npc.id)
        elif update["vitality"] <= 0 and not npc.alive:
            killed.append(npc.id)
            npc.alive, npc.death_reason = False, "仙域斗法中陨落"
    return NpcEngagement(battle.verdict() or "stalemate", tuple(killed), tuple(suppressed), tuple(reports),tuple(escaped))
