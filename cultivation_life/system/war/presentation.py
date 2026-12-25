from __future__ import annotations
from typing import Any
from ...models import GameState
from .policy import demand_cost, retreat_award, side_score, third_parties
import copy
from ..territory.rules import enabled as territory_enabled
from .dependencies import WarPresentationDependencies
from .peace import can_sign_conditions, power_ratio, ratio_required, recipient_label


def _public_war_system(deps: WarPresentationDependencies, game: GameState) -> dict[str, Any]:
    wars = []
    blocked = bool(game.pending_event or game.active_trial or not game.player.alive or game.player.imprisonment or game.player.ghost_captor)
    visible_wars = [
        war for war in game.wars
        if not war.get('strategic_war_id') and not war.get('outpost_id') and (game.debug_world_news or war.get("world") == game.player.world)
    ]
    ongoing = [w for w in visible_wars if w['status'] != 'ended']
    history = [w for w in visible_wars if w['status'] == 'ended']
    for war in [*reversed(ongoing), *reversed(history[-20:])]:
        deps._ensure_war_shape(game, war)
        public = copy.deepcopy(war)
        public.pop("logistics", None)
        names = public.pop("power_names", {})

        def power_name(identity):
            return names.get(identity) or deps._war_side_name(game, war["kind"], identity)

        public["attacker_name"] = power_name(war["attacker_id"])
        public["defender_name"] = power_name(war["defender_id"])
        public["player_side"] = (war.get("player_side") if war["status"] == "ended"
                                 else deps._player_war_side(game, war))
        from .logistics import public as public_logistics, action_quotes
        public["supplies"] = public_logistics(game, war, public["player_side"], maps=deps.maps)
        public["action_blocked"] = blocked
        has_voice = bool(war.get("kind") != "race" and public["player_side"]
                         and war.get("status") in {"active", "peace_ready"} and deps._player_has_war_voice(game, war))
        public["player_controls"] = not blocked and has_voice and war.get("controller") == "player"
        public["awaiting_command"] = (has_voice and war.get("controller") == "ai"
                                      and war["status"] == "active" and min(war["morale"].values()) > 0)
        can_order = public["player_controls"] and war["status"] == "active"
        public["display_score"] = side_score(war, public["player_side"])
        if can_order:
            public["retreat_budget"] = round(retreat_award(war, public["player_side"]))
        public["supply_actions"] = action_quotes(game, war, public["player_side"], deps.maps) if can_order else []
        public["can_participate"] = bool(
            war.get("kind") != 'race' and war.get("status") == "active" and public["player_side"]
            and not blocked
        )
        public["can_negotiate"] = public["player_controls"]
        public["white_peace_only"] = (int(war.get("battles", 0)) < 2 if war["status"] == "active"
                                      else not war.get("winner"))
        public["coalitions"] = {
            side: [{**row, "name": power_name(row["id"])}
                   for row in war["coalitions"][side]]
            for side in ("attacker", "defender")
        }
        cooldown = int(deps._war_rules().get("ally_call_cooldown_units", 3))
        player_side = public["player_side"]
        if public["can_negotiate"] and war["kind"] == "sect" and not public["white_peace_only"]:
            enemy = "defender" if player_side == "attacker" else "attacker"
            parties = {}
            if can_sign_conditions(game, war, war[f"{player_side}_id"]):
                for row in war["coalitions"][enemy]:
                    if can_sign_conditions(game, war, row["id"]):
                        parties[row["id"]] = power_ratio(deps, game, war, player_side, row["id"])
            public["demand_ratios"] = parties
            if parties:
                public["concession_ratio"] = power_ratio(deps, game, war, enemy, war[f"{player_side}_id"])
            else:
                public["white_peace_only"] = True
                public["no_peace_partner"] = True
        callable_allies: list[dict[str, Any]] = []
        if can_order:
            for row in deps._allied_powers(game, war, player_side):
                prior = war["called_allies"].get(f"{player_side}:{row['id']}")
                if prior and (prior.get("accepted") or game.diplomacy_unit - int(prior.get("unit", 0)) < cooldown):
                    continue
                callable_allies.append({
                    **row, "name": deps._war_side_name(game, war["kind"], row["id"]),
                    "caller_name": deps._war_side_name(game, war["kind"], row["caller_id"]),
                    "chance_percent": round(float(row["chance"]) * 100),
                })
        public["callable_allies"] = callable_allies
        public["can_call_allies"] = bool(callable_allies)
        from ..territory.peace import targets as territorial_targets
        public['territory_targets']={row['id']:territorial_targets(game,deps.maps,war['world'],row['id'])
                                    for side in ('attacker','defender') for row in war['coalitions'][side]} if war['kind']=='sect' else {}
        public["power_summary"] = {
            side: deps._war_power_profile(game, war, side) for side in ("attacker", "defender")
        }
        formation_contexts = deps._war_formation_contexts(game, war)
        public["formation_summary"] = {}
        for formation_side in ("attacker", "defender"):
            context = formation_contexts[formation_side]
            public["formation_summary"][formation_side] = {
                key: copy.deepcopy(context.get(key)) for key in (
                    "active", "name", "owner_name", "source_kind", "source_id", "integrity",
                    "modifier", "conditions", "stability", "core_nature", "metrics",
                )
            }
            public["power_summary"][formation_side]["formation_modifier"] = float(context["modifier"])
            public["power_summary"][formation_side]["effective_composite"] = round(
                float(public["power_summary"][formation_side]["composite"])
                * float(context["modifier"]), 1,
            )
        public["third_parties"] = third_parties(game, war)
        if (public["can_negotiate"] and not public["white_peace_only"] and war['kind'] == 'sect'
                and game.family and not game.family.extinct
                and any(row['id'] == game.family.id for rows in war['coalitions'].values() for row in rows)):
            public["family_id"] = game.family.id
            for third in public["third_parties"]:
                third["family_overlord"] = deps._family_vassal_parties(game, game.sects[third['id']])[0]
        deaths = public.pop('roster_deaths', {})
        settled = war['status'] == 'ended' and 'roster_deaths' in war
        eligible = {npc.id for side in ("attacker", "defender")
                    for npc in deps._available_warriors(game, war, side)} if public['can_negotiate'] and not public['white_peace_only'] else set()
        public["roster"] = {
            side: [{"id": npc.id, "name": npc.name, "realm_name": deps._npc_realm_name(npc),
                    "combat_power": round(deps._npc_power(npc), 1), "can_execute": npc.id in eligible,
                    "alive": npc.id not in deaths if settled else npc.alive, "war_death": deaths.get(npc.id),
                    "escaped": npc.id in set(war.get("escaped", {}).get(side, [])), "wounds": npc.wounds,
                    "owner_id": war["roster_owner"].get(npc.id, war[f"{side}_id"]),
                    "owner_name": power_name(war["roster_owner"].get(npc.id, war[f"{side}_id"]))}
                   for npc_id in war.get("roster", {}).get(side, []) if (npc := deps._find_npc(game, npc_id))]
            for side in ("attacker", "defender")
        }
        if public.get("peace_offer"):
            demands = public["peace_offer"].get("demands", [])
            if (war['kind'] == 'sect' and war['status'] == 'peace_ready'
                    and player_side and player_side == public['peace_offer'].get('recipient_side')):
                from .peace import quote_player_demands
                quote_player_demands(game, deps.maps, deps._war_rules(), war, player_side, demands)
            for demand in demands:
                demand["target_power_name"] = power_name(demand.get("target_power_id", ""))
                proposer = public["peace_offer"].get("proposer_side")
                if proposer in ("attacker", "defender"):
                    demand["label"] = recipient_label(demand["term"], demand.get("label", ""),
                                                      public[f"{proposer}_name"], demand["target_power_name"])
                victim = deps._find_npc(game, demand.get("target_id", ""))
                demand["target_name"] = victim.name if victim else ""
                if demand.get('term') in {'remove_influence','destroy_outpost'}:
                    site=deps.maps.location(war['world'],demand.get('target_id',''))
                    demand['target_name']=site['name'] if site else ''
        wars.append(public)
    return {
        "wars": wars,
        "active_count": sum(
            war.get("status") in {"active", "peace_ready"} and war.get("world") == game.player.world
            for war in game.wars
        ),
        "terms": {
            key: {
                "name": value[0], "cost": value[1],
                "ally_cost": demand_cost(key, value[1], deps._war_rules(), ally=True),
                "power_ratio": ratio_required(deps._war_rules(), key),
            }
            for key, value in deps.WAR_TERM_DEFS.items()
            if key not in {'remove_influence','destroy_outpost'} or territory_enabled()
        },
    }
