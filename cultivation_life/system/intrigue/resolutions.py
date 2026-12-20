from __future__ import annotations
from ...definition_data import definition as _content_definition

from ...race_diplomacy import relations_for
from ..semantic_events import emit
from ..faction_geography import can_enter_faction, faction_site
import copy
import random
import uuid
from typing import Any
from ...content_registry import RACE_DEFINITIONS, REALMS, WORLD_SYSTEMS
from ...models import GameState, HistoryRecord, SectNpc
from ...runtime import decode_rng, encode_rng, now_iso
from ...world_state import race_pair
from .dependencies import IntrigueResolutionsDependencies
from ..war.policy import system_war_allowed, can_intervene


RECRUIT_NAMES = _content_definition(__name__, "RECRUIT_NAMES")


def _intrigue_vote_chance(
    deps: IntrigueResolutionsDependencies, game: GameState, npc: SectNpc, resolution_type: str, kind: str,
    faction_id: str, target_id: str, proposer_id: str,
) -> tuple[float, list[str]]:
    traits = deps._ensure_intrigue_personality(game, npc)
    if resolution_type == "make_peace":
        return 1.0, ["战争已经发生，停战提案优先止损"]
    faction_record = deps._ensure_intrigue_faction(game, kind, faction_id)
    style = deps._intrigue_governance_style(game, npc) if npc.id == faction_record.get("controller_id") else traits.get("governance_style") or faction_record.get("policy")
    chance = 0.5
    reasons: list[str] = []
    style_bias = {
        "balance": {"make_peace": .14, "investment": .08, "declare_war": -.10},
        "internal": {"mass_recruitment": .18, "disciple_recruitment": .18, "investment": .16, "declare_war": -.12},
        "diplomacy": {"form_alliance": .20, "make_peace": .18, "declare_war": -.18, "break_alliance": -.10},
        "military": {"declare_war": .22, "intervene_war": .16, "make_peace": -.10},
    }
    if style in style_bias:
        chance += style_bias[style].get(resolution_type, 0)
        reasons.append(deps.STYLE_LABELS[str(style)])
    if target_id and kind in {"sect", "race"} and resolution_type in {"declare_war", "form_alliance", "break_alliance"}:
        relations = game.sect_relations if kind == "sect" else relations_for(game)
        relation_affinity = float(relations.get(race_pair(faction_id, target_id), {}).get("affinity", 0))
        relation_bias = max(-.22, min(.22, relation_affinity / 320.0))
        if resolution_type == "form_alliance":
            chance += relation_bias
        elif resolution_type == "declare_war":
            chance -= relation_bias
        else:
            chance -= relation_bias * .7
        if abs(relation_bias) >= .04:
            reasons.append("既有外交关系良好" if relation_affinity > 0 else "既有外交关系恶劣")
    primary = str(traits.get("primary"))
    if resolution_type in {"declare_war", "intervene_war"}:
        if primary in {"fanatical", "forceful", "warlike"}:
            chance += .16; reasons.append(deps.PERSONALITY_LABELS[primary] + "倾向强硬")
        if primary in {"cautious", "restrained", "smooth"}:
            chance -= .15; reasons.append(deps.PERSONALITY_LABELS[primary] + "厌恶冒险")
        if target_id and kind == "sect" and target_id in game.sects:
            own_power = sum(deps._npc_power(row) for row in deps._intrigue_members(game, kind, faction_id) if row.alive)
            target_power = sum(deps._npc_power(row) for row in deps._intrigue_members(game, kind, target_id) if row.alive)
            target_power += sum(deps._npc_power(npc2) for npc2 in deps._intrigue_guest_npcs(game, kind, target_id))
            if own_power < target_power:
                chance -= min(.28, (target_power / max(1.0, own_power) - 1) * .12); reasons.append("敌强且有客卿威慑")
    elif resolution_type in {"form_alliance", "make_peace"} and primary in {"smooth", "generous", "open"}:
        chance += .12; reasons.append(deps.PERSONALITY_LABELS[primary] + "重视关系")
    if float(npc.affinity or 0) > 40 and proposer_id == deps.PLAYER_ID:
        chance += .08; reasons.append("与提案人交好")
    if deps._intrigue_is_imprisoned(game, npc.id):
        chance = 0
    return max(.05, min(.95, chance)), reasons


def _intervention_target(game, kind, faction_id, target_id):
    war = next((w for w in game.wars if w.get("id") == target_id), None)
    if not can_intervene(game, war, kind, faction_id):
        raise ValueError("只能介入同界可增援的普通宗门战局")
    return war


def _intrigue_resolve(
    deps: IntrigueResolutionsDependencies, game: GameState, kind: str, faction_id: str, resolution_type: str,
    target_id: str, player_vote: bool | None, proposer_id: str, rng: random.Random,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if resolution_type == "intervene_war":
        _intervention_target(game, kind, faction_id, target_id)
    if resolution_type not in deps.RESOLUTION_LABELS:
        raise ValueError("未知重大决议")
    if kind=='sect' and resolution_type in {'mass_recruitment','disciple_recruitment'}:
        from ..sect_membership import recruiting
        if not recruiting(game,faction_id):raise ValueError('宗门已暂停招收新弟子')
    from ..territory.actions import ACTIONS, validate
    if resolution_type in ACTIONS:
        if kind!='sect':raise ValueError('地方影响力决议仅适用于宗门')
        validate(game,deps.maps,game.sects.get(faction_id),resolution_type,target_id,
                 (context or {}).get('policy',''),(context or {}).get('rival_id',''))
    if resolution_type=='relocate':
        from ..organization_relocation import validate as validate_relocation
        validate_relocation(game,deps.maps,kind,faction_id,target_id)
    record = deps._ensure_intrigue_faction(game, kind, faction_id)
    if resolution_type == 'imprison_member':
        from .custody import validate_imprisonment, prison_terms
        validate_imprisonment(game, record, deps._intrigue_members(game, kind, faction_id), target_id)
        prison_terms((context or {}).get('years', 10), (context or {}).get('reason', ''))
    if resolution_type == 'replace_leader':
        from .leadership import validate as validate_leader
        validate_leader(game, record, deps._intrigue_members(game, kind, faction_id), target_id)
    ballots: list[dict[str, Any]] = []
    if deps._intrigue_has_decision_authority(game, kind, faction_id) and player_vote is not None:
        ballots.append({"id": deps.PLAYER_ID, "name": game.player.name, "vote": bool(player_vote), "player": True, "reasons": ["一人一票"]})
    voters = {npc.id: npc for npc in deps._intrigue_members(game, kind, faction_id)}
    for guest in deps._intrigue_guest_npcs(game, kind, faction_id):
        voters.setdefault(guest.id, guest)
    if resolution_type in ACTIONS or resolution_type=='relocate':
        from ..organization_relocation import candidates
        entity=deps._intrigue_entity(game,kind,faction_id)
        world=entity.world if entity else game.player.world
        eligible={n.id for n in candidates(game,kind,faction_id,world)}
        voters={identity:npc for identity,npc in voters.items() if identity in eligible}
    for npc in voters.values():
        if not deps._intrigue_has_decision_authority(game, kind, faction_id, npc.id):
            continue
        chance, reasons = deps._intrigue_vote_chance(game, npc, resolution_type, kind, faction_id, target_id, proposer_id)
        ballots.append({"id": npc.id, "name": npc.name, "vote": rng.random() < chance, "chance": round(chance, 3), "player": False, "reasons": reasons})
    if not ballots:
        raise ValueError("当前势力没有具备决策权的成员")
    yes = sum(bool(row["vote"]) for row in ballots)
    passed = yes > len(ballots) / 2
    state = deps._intrigue_state(game)
    state["sequence"] = int(state.get("sequence", 0)) + 1
    resolution = {
        "id": f"resolution_{state['sequence']}", "faction_id": faction_id, "faction_name": deps._intrigue_faction_name(game, kind, faction_id),
        "kind": kind, "type": resolution_type, "type_name": deps.RESOLUTION_LABELS[resolution_type],
        "proposer_id": proposer_id, "target_id": target_id, "votes": ballots,
        "yes": yes, "total": len(ballots), "result": "passed" if passed else "rejected", "age": game.player.age,
    }
    if resolution_type == 'imprison_member':
        resolution.update(years=(context or {}).get('years', 10), reason=(context or {}).get('reason', '').strip()[:40] or '违抗势力法令')
    if resolution_type == "declare_war" and proposer_id != deps.PLAYER_ID and not system_war_allowed(game, kind, faction_id, target_id):
        passed = False
    if passed:
        deps._intrigue_apply_resolution(game, record, resolution_type, target_id, rng, context={**(context or {}), "initiated_by_player": proposer_id == deps.PLAYER_ID})
        if proposer_id == deps.PLAYER_ID and resolution_type == "declare_war":
            emit(game, "diplomacy.proposal_passed", status="war")
        if resolution_type == "disciple_recruitment":
            pending = record.get("pending_recruitment") or {}
            resolution["candidate_count"] = len(pending.get("candidates", []))
    state["resolutions"].append(resolution)
    state["resolutions"] = state["resolutions"][-80:]
    summary = f"{resolution['faction_name']}就“{resolution['type_name']}”议决：{yes}/{len(ballots)} 票赞成，决议{'通过' if passed else '未通过'}。"
    diplomacy_resolution = resolution_type in {"declare_war", "make_peace", "form_alliance", "break_alliance"}
    event_id = (
        "SYS_PLAYER_SECT_VOTE" if diplomacy_resolution and proposer_id == deps.PLAYER_ID and kind == "sect" else
        "SYS_PLAYER_RACE_VOTE" if diplomacy_resolution and proposer_id == deps.PLAYER_ID and kind == "race" else
        "SYS_INTRIGUE_RESOLUTION"
    )
    state_diff = copy.deepcopy(resolution)
    if diplomacy_resolution and target_id:
        state_diff["races" if kind == "race" else "sects"] = [faction_id, target_id]
    entity = deps._intrigue_entity(game, kind, faction_id)
    event_world = entity.world if entity else game.player.world
    game.history.append(HistoryRecord(
        event_id, 1, game.player.age, "势力决议", resolution_type,
        "passed" if passed else "rejected", summary, state_diff,
        ["system", "intrigue", "vote", kind, *( ["diplomacy"] if diplomacy_resolution else [] ), "world_news", f"world:{event_world}"],
    ))
    return resolution


def _intrigue_apply_resolution(
    deps: IntrigueResolutionsDependencies, game: GameState, record: dict[str, Any], resolution_type: str,
    target_id: str, rng: random.Random, *, context: dict[str, Any] | None = None,
) -> None:
    kind, faction_id = str(record["kind"]), str(record["id"])
    if kind=='sect' and resolution_type in {'mass_recruitment','disciple_recruitment'}:
        from ..sect_membership import recruiting
        if not recruiting(game,faction_id):return
    if resolution_type == 'imprison_member':
        from .custody import imprison
        imprison(game, record, deps._intrigue_members(game, kind, faction_id), target_id,
                 years=(context or {}).get('years', 10), reason=(context or {}).get('reason', ''),
                 imprisoned_by=deps.PLAYER_ID if (context or {}).get('initiated_by_player') else record.get('controller_id'))
        return
    if resolution_type == 'replace_leader':
        from .leadership import appoint
        appoint(game, record, deps._intrigue_members(game, kind, faction_id), target_id)
        return
    from ..territory.actions import ACTIONS, apply
    if resolution_type in ACTIONS:
        return apply(game,deps.maps,game.sects.get(faction_id),resolution_type,target_id,rng,
                     (context or {}).get('policy',''),(context or {}).get('rival_id',''))
    if resolution_type=='relocate':
        from ..organization_relocation import relocate
        relocate(game,deps.maps,kind,faction_id,target_id)
        return
    if resolution_type in {"declare_war", "make_peace", "form_alliance", "break_alliance"}:
        status = {"declare_war": "war", "make_peace": "truce", "form_alliance": "alliance", "break_alliance": "neutral"}[resolution_type]
        relations = relations_for(game) if kind == "race" else game.sect_relations
        if kind not in {"sect", "race"} or not target_id:
            return
        relation = relations.setdefault(race_pair(faction_id, target_id), {"affinity": 0.0, "status": "neutral", "since_age": game.player.age})
        if status != "war" and (relation.get("status") == "war" or deps._active_war(game, kind, faction_id, target_id)):
            # Field wars still use the established war-peace settlement flow.
            return
        deps._set_diplomatic_relation(game, relation, status, faction_id, target_id, kind,
                                       {"war": -75.0, "truce": -5.0, "alliance": 80.0, "neutral": 0.0}[status],
                                       initiated_by_player=bool((context or {}).get("initiated_by_player")))
        if resolution_type=='declare_war' and kind=='sect' and not (context or {}).get('initiated_by_player'):
            from ..territory.peace import targets
            from ..territory.state import snapshot
            war=deps._active_war(game,kind,faction_id,target_id)
            if war:
                book=snapshot(game,deps.maps,war['world'])
                border=[r for r in targets(game,deps.maps,war['world'],target_id)
                        if any(faction_id in book.get(n,{}) for n,_ in deps.maps._graphs[war['world']][r['id']])]
                if border:
                    goal=rng.choice(border)
                    war['territory_goal']=dict(term='destroy_outpost' if goal['outpost'] else 'remove_influence',location=goal['id'],target_id=target_id)
                    war['location_id']=goal['id']
    elif resolution_type == "mass_recruitment" and kind in {"sect", "family"}:
        entity = deps._intrigue_entity(game, kind, faction_id)
        if not entity:
            return
        for _ in range(rng.randint(2, 4)):
            index = uuid.uuid4().hex[:10]
            realm_index = rng.choices([0, 1, 2], weights=[4, 5, 1], k=1)[0]
            lifespan_range = REALMS[realm_index].lifespan
            age = rng.randint(16, 42)
            lifespan = max(age + 1, rng.randint(*lifespan_range)) if lifespan_range else None
            npc = SectNpc(f"intrigue_recruit_{index}", rng.choice(RECRUIT_NAMES),
                          "新晋成员", realm_index, 1, age, lifespan, path=entity.path,
                          race=entity.allegiance_race or "human", world=entity.world,
                          affinity=rng.uniform(8, 28), location_id=entity.location_id,
                          faction_id=faction_id if kind == "sect" else None)
            if not can_enter_faction(entity, npc):
                continue
            npc.trait_state = game.next_npc_birth("intrigue_recruit")
            from ..npc_possessions import initialize_new
            initialize_new(npc, game.seed)
            entity.npcs.append(npc)
            deps._ensure_intrigue_personality(game, npc)
        record["unrest"] = max(0.0, float(record.get("unrest", 0)) - 2)
    elif resolution_type == "disciple_recruitment" and kind == "sect":
        filters = deps._normalize_intrigue_recruitment_filters(
            game, (context or {}).get("filters"),
        )
        record["pending_recruitment"] = deps._generate_intrigue_recruitment_session(
            game, faction_id, filters, rng,
        )
        record["unrest"] = max(0.0, float(record.get("unrest", 0)) - 1)
    elif resolution_type == "investment":
        from ..economy.organizations import register, key, pay
        entity = deps._intrigue_entity(game, kind, faction_id)
        if entity:
            register(game, kind, faction_id, entity.world)
            pay(game, f'background:{entity.world}', key(kind, faction_id), 25, '组织投资经营结算')
        record["unrest"] = max(0.0, float(record.get("unrest", 0)) - 4)
    elif resolution_type == "policy" and target_id in deps.STYLE_LABELS:
        record["policy"] = target_id
    elif resolution_type == "intervene_war":
        war = _intervention_target(game, kind, faction_id, target_id)
        deps._add_war_participant(game, war, "defender", faction_id, war["defender_id"])
        record["intervention_target"] = target_id
        deps._append_war_log(game, war, "介入战争",
                             f"{deps._intrigue_faction_name(game, kind, faction_id)}经决议介入战局，加入防御阵营。")


def intrigue_propose_resolution(
    deps: IntrigueResolutionsDependencies, game_id: str, kind: str, resolution_type: str, target_id: str = "", player_vote: bool = True,
    *, years: int = 10, reason: str = '',
) -> dict[str, Any]:
    game = deps._load(game_id)
    if not deps._intrigue_enabled():
        raise ValueError("《明争暗斗：合纵连横》DLC 尚未启用")
    if game.pending_event or game.player.imprisonment:
        raise ValueError("当前状态无法召开势力议事")
    if kind=='race' and (not game.player.alive or game.player.ghost_captor):
        raise ValueError('当前不能代表种族处理外交')
    faction_id = deps._intrigue_player_faction_id(game, kind)
    if not faction_id or not deps._intrigue_has_decision_authority(game, kind, faction_id):
        raise ValueError("你没有该势力的决策权")
    if resolution_type == "disciple_recruitment":
        raise ValueError("扩招徒弟需要先设置筛选条件")
    if resolution_type in {"declare_war", "make_peace", "form_alliance", "break_alliance"}:
        if kind == "sect" and (target_id not in game.sects or game.sects[target_id].kind == "institution" or target_id == faction_id):
            raise ValueError("目标宗门无效")
        if kind == "race" and (target_id not in RACE_DEFINITIONS or target_id == faction_id):
            raise ValueError("目标种族无效")
        if kind=='race' and any(w['world']==game.player.world and w['status']!='ended'
            and {w['attacker'],w['defender']}=={faction_id,target_id} for w in game.strategic_war_state.get('wars',[])):
            raise ValueError('此案已进入战争统筹，请在战争页办理军令或总和谈')
        if resolution_type != "declare_war" and deps._active_war(game, kind, faction_id, target_id):
            raise ValueError("战争已经进入征伐阶段，请在战争窗口提交和约；和约仍会先经过势力表决")
    rng = decode_rng(game.seed, game.rng_state)
    deps._intrigue_resolve(game, kind, faction_id, resolution_type, target_id, bool(player_vote), deps.PLAYER_ID, rng,
                          context={'years':years, 'reason':reason} if resolution_type == 'imprison_member' else None)
    game.rng_state = encode_rng(rng)
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)
