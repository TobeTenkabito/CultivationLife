from __future__ import annotations

from typing import Any
from ...content_registry import FACTION_SYSTEMS
from ...models import GameState, HistoryRecord
from ...runtime import decode_rng, encode_rng, now_iso
from ..dependencies import ChoiceDependencies
from ...system import generated_events
from ...system import trial_sites
from ...system import buildings
from ...system.ghost.progression import reincarnation_block_reason


def choose(deps: ChoiceDependencies, game_id: str, choice_id: str, *, event_id: str | None = None, vanguard_id: str | None = None) -> dict[str, Any]:
    game = deps._load(game_id)
    if not game.player.alive:
        raise ValueError("此生已经结束")
    pending = game.pending_event
    if not pending:
        raise ValueError("当前没有待处理事件")
    # Older structure-13 pending encounters may have no instance ID.
    if pending.get("vanguard_id") != vanguard_id:
        if pending['id'] == 'EVT_ENCOUNTER_AMBUSH_001':
            raise ValueError("战区遭遇已变化，请核对当前伏击者后再选择")
        raise ValueError("先锋对阵已变化，请核对当前名单后再选择")
    if buildings.is_event(pending):
        return deps._building_action(game_id, 'choose', choice_id=choice_id, event_id=event_id)
    if trial_sites.is_trial(pending):
        _, floor = trial_sites.current(game)
        if not floor:
            raise ValueError('活动试境已经变化')
        if choice_id == 'pause':
            if event_id != pending['id']:
                raise ValueError('本层事件已变化，请重新查看')
            action = 'pause'
        else:
            action = 'choose'
        return deps._trial_site_action(game_id, action, dict(floor_id=floor['id'], revision=floor['revision'],
                                                             event_id=event_id, choice_id=choice_id))
    if event_id is not None and pending['id'] != event_id:
        raise ValueError('待处理事件已经变化，请查看当前事件后再选择')
    offered = next((row for row in pending.get('choices', []) if row.get('id') == choice_id), None)
    if offered is None:
        raise ValueError('当前事件没有提供此选项')
    if offered.get('enabled') is False:
        raise ValueError(offered.get('disabled_reason', '当前条件不满足'))
    generated = generated_events.is_generated(pending)
    if generated and event_id is None:
        raise ValueError("提交随机异闻必须提供本次事件编号")
    if generated:
        event = generated_events.definition_for(game, pending)
        generated_events.require_scene(game, game.generated_event_state["active"], choice_id)
    else:
        event = deps.events_by_id[pending["id"]]
    followup_event = pending.get("_followup_event")
    tags = event.get("tags", [])
    history_tags = pending.get("_history_tags", tags)
    shareholder_option = (
        game.player.realm_index >= 4 and "faction" in tags and "duty" in tags and "war" not in tags
    )
    synthetic_choices = {
        "__delegate_faction_task": {
            "id": "__delegate_faction_task",
            "effects": [{"type": "add_faction_contribution", "value": -int(FACTION_SYSTEMS["shareholder_delegate_cost"])}],
        },
        "__decline_faction_task": {
            "id": "__decline_faction_task",
            "effects": [{"type": "add_faction_contribution", "value": -int(FACTION_SYSTEMS["shareholder_decline_cost"])}],
        },
    }
    choice = synthetic_choices.get(choice_id) if shareholder_option else None
    choice = choice or next((entry for entry in event["choices"] if entry["id"] == choice_id), None)
    if choice is None:
        raise ValueError("事件选项不存在")
    if choice.get("conditions") and not deps._condition(choice["conditions"], game):
        raise ValueError(choice.get("disabled_reason", "当前条件不满足"))
    if any(effect.get('type') == 'ghost_reincarnate' for effect in choice.get('effects', [])):
        reason = reincarnation_block_reason(game.player)
        if reason:
            raise ValueError(reason)

    rng = decode_rng(game.seed, game.rng_state)
    pending["_choice_id"] = choice_id
    before = deps._snapshot(game.player)
    summaries: list[str] = []
    result = "resolved"
    # 先摘下旧事件，使通用 queue_event 效果可以安全接续剧情链。
    game.pending_event = None
    for effect in choice.get("effects", []):
        required_result = effect.get("if_result")
        if required_result and result not in required_result:
            continue
        outcome, text = deps._effect(effect, game, pending, rng)
        summaries.append(text)
        if outcome:
            result = outcome
        if not game.player.alive:
            break
    generated_result = generated_events.finish(game, pending, choice_id) if generated else None
    after = deps._snapshot(game.player)
    if generated:
        summaries.insert(0, choice["result_text"])
    difference = deps._diff(before, after)
    if generated_result:
        difference["generated_event"] = generated_result
    game.history.append(HistoryRecord(
        event["id"], event.get("version", 1), game.player.age, event["title"], choice_id, result,
        " ".join(filter(None, summaries)) or choice.get("result_text", "你做出了选择。"),
        difference, history_tags,
    ))
    deps._resolve_breakthroughs(game, rng)
    deps._enforce_guixu_rank_boundary(game, "breakthrough")
    deps._ensure_market(game, rng)
    if game.pending_event is None:
        deps._maybe_artifact_synthesis(game, rng)
    if followup_event and game.player.alive:
        deps._queue_followup_event(game, followup_event)
    game.updated_at = now_iso()
    game.rng_state = encode_rng(rng)
    deps.store.save(game)
    return deps.present(game)


def _queue_followup_event(game: GameState, event: dict[str, Any]) -> None:
    """将必得奖励接到当前事件链末端，避免被渡劫或剧情事件覆盖。"""
    if game.pending_event is None:
        game.pending_event = event
        return
    tail = game.pending_event
    while tail.get("_followup_event"):
        tail = tail["_followup_event"]
    tail["_followup_event"] = event
