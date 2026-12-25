"""Rift risk previews, resource settlement and instance-local movement."""
import copy
import random
from unittest.mock import Mock

import pytest

from cultivation_life.debug.runtime import Runtime
from cultivation_life.rules import max_mp
from cultivation_life.system import spatial, talismans
from cultivation_life.system.world_transition_system import WorldTransitionPorts, apply_world_transition
from cultivation_life.talisman_content import local_catalog
from test_spatial_talismans import ROOT, occupy, ready


def prepare_ward(engine, game):
    game.player.realm_index = 4
    game.settings.update(silent_events=True, guixu_event_popup=False)
    materials, methods = local_catalog(game)
    ward = talismans.receive(game.player, talismans.product(
        methods['talisman_human_2_protection'], [materials['talisman_human_2_ink']] * 2, 'fine'))
    ward['enabled'] = True
    row = spatial.new_rift(game, random.Random(1), engine.maps, controlled=True)
    row.update(requirement=19, controlled=False)
    engine.store.save(game)
    return ward, row


def test_rift_risk_is_checked_before_spending_or_death(ready):
    engine, game = ready
    ward, row = prepare_ward(engine, game)
    other = spatial.new_rift(game, random.Random(2), engine.maps, controlled=True)
    engine.store.save(game)
    shown = engine.get_game(game.id)['spatial']
    assert shown['protection']['score'] == 18.954
    first, second = shown['rifts']
    assert first['entry_revision'] != second['entry_revision']
    assert engine.get_game(game.id)['spatial']['rifts'] == shown['rifts']
    assert all('destination' not in r for r in shown['rifts'])
    path = engine.store._path(game.id)
    before = path.read_bytes()
    for payload in ({'target_id': row['id']},
                    {'target_id': row['id'], 'entry_revision': 'stale'},
                    {'target_id': other['id'], 'entry_revision': first['entry_revision']}):
        with pytest.raises(ValueError, match='过期'):
            engine.spatial_action(game.id, 'enter', payload)
        assert path.read_bytes() == before
    payload = dict(target_id=row['id'], entry_revision=first['entry_revision'])
    engine.spatial_action(game.id, 'enter', payload)
    saved = engine.store.load(game.id)
    assert not saved.player.alive and '18.954 / 19.00' in saved.player.death_reason
    assert saved.player.talismans[0]['uses'] == ward['uses'] - 1
    assert [r['id'] for r in saved.spatial_state['rifts']] == [other['id']]
    with pytest.raises(ValueError):
        engine.spatial_action(game.id, 'enter', payload)
    assert engine.store.load(game.id).player.talismans[0]['uses'] == ward['uses'] - 1


def test_ward_change_invalidates_preview_and_equal_score_survives(ready, monkeypatch):
    engine, game = ready
    ward, row = prepare_ward(engine, game)
    ward['protection'] = 20
    row['requirement'] = 13
    engine.store.save(game)
    preview = engine.get_game(game.id)['spatial']
    assert preview['protection']['score'] == preview['rifts'][0]['requirement']
    payload = dict(target_id=row['id'], entry_revision=preview['rifts'][0]['entry_revision'])
    engine.talisman_action(game.id, 'toggle', {'talisman_id': ward['id']})
    path = engine.store._path(game.id)
    before = path.read_bytes()
    with pytest.raises(ValueError, match='过期'):
        engine.spatial_action(game.id, 'enter', payload)
    assert path.read_bytes() == before
    fresh = engine.talisman_action(game.id, 'toggle', {'talisman_id': ward['id']})
    payload['entry_revision'] = fresh['spatial']['rifts'][0]['entry_revision']
    monkeypatch.setattr(spatial, 'outcome_weights', lambda r: {'local': 1})
    engine.spatial_action(game.id, 'enter', payload)
    saved = engine.store.load(game.id)
    assert saved.player.alive and not saved.spatial_state['rifts']
    assert saved.player.talismans[0]['uses'] == ward['uses'] - 1


@pytest.mark.parametrize('kind', ['lost', 'secluded'])
def test_stale_plan_after_moving_within_an_instance(ready, kind):
    engine, game = ready
    scene = occupy(engine, game, kind)
    plan = engine._plan_world_transition(game, 'human', 'rift')
    target = scene['locations'][1]['id']
    engine.spatial_action(game.id, 'move', {'target_id': target, 'site_revision': spatial.site_revision(game)})
    moved = engine.store.load(game.id)
    assert spatial.current(moved)['location_id'] == target
    before = copy.deepcopy(moved.to_dict())
    ports = WorldTransitionPorts(Mock(), Mock(), Mock())
    with pytest.raises(ValueError, match='失效'):
        apply_world_transition(moved, plan, ports)
    ports.cancel_auction.assert_not_called()
    assert moved.to_dict() == before
    fresh = engine._plan_world_transition(moved, 'human', 'rift')
    assert fresh.source_location == target
    engine._apply_world_transition(moved, fresh)
    assert moved.player.world == 'human'


def test_open_requires_exact_quarter_of_max_mana(ready):
    engine, game = ready
    occupy(engine, game)
    p = game.player
    p.realm_index, p.layer = 8, 7
    cost = max_mp(p) / 4
    p.mp = cost - 0.25
    engine.store.save(game)
    assert not engine.get_game(game.id)['spatial']['can_open']
    before = engine.store._path(game.id).read_bytes()
    with pytest.raises(ValueError, match='法力'):
        engine.spatial_action(game.id, 'open')
    assert engine.store._path(game.id).read_bytes() == before
    p.mp = cost
    engine.store.save(game)
    shown = engine.get_game(game.id)['spatial']
    assert shown['can_open']
    opening = {'opening_revision': shown['opening_requirement']['opening_revision']}
    opened = engine.spatial_action(game.id, 'open', opening)
    assert not opened['spatial']['can_open']
    assert engine.store.load(game.id).player.mp == 0


def test_debug_requires_the_same_entry_revision(ready, tmp_path):
    engine, game = ready
    _, row = prepare_ward(engine, game)
    source = engine.store._path(game.id).read_bytes()
    runtime = Runtime(ROOT, tmp_path / 'debug', engine.store)
    sid = runtime.start(game.id)['session_id']
    view = runtime.execute('game view /spatial', session_id=sid)['data']['view']
    def enter(key, revision):
        return runtime.execute('spatial action', session_id=sid,
            arguments=dict(action='enter', target_id=row['id'], entry_revision=revision),
            expected_revision=runtime.load(sid)['revision'], request_key=key)
    with pytest.raises(RuntimeError) as rejected:
        enter('stale', 'stale')
    assert '过期' in str(rejected.value.__cause__)
    enter('fresh', view['rifts'][0]['entry_revision'])
    assert not runtime.load(sid)['current']['game']['player']['alive']
    assert engine.store._path(game.id).read_bytes() == source


def test_debug_opening_requires_a_fresh_quote(ready, tmp_path):
    engine, game = ready
    occupy(engine, game)
    game.player.realm_index, game.player.layer = 8, 7
    game.player.mp = max_mp(game.player)
    engine.store.save(game)
    source = engine.store._path(game.id).read_bytes()
    runtime = Runtime(ROOT, tmp_path / 'debug', engine.store)
    sid = runtime.start(game.id)['session_id']
    view = runtime.execute('game view /spatial', session_id=sid)['data']['view']
    quote = view['opening_requirement']

    def submit(key):
        return runtime.execute('spatial action', session_id=sid,
            arguments=dict(action='open', opening_revision=quote['opening_revision']),
            expected_revision=runtime.load(sid)['revision'], request_key=key)

    submit('fresh')
    with pytest.raises(RuntimeError) as rejected:
        submit('stale')
    assert '过期' in str(rejected.value.__cause__)
    saved = runtime.load(sid)['current']['game']
    assert saved['player']['mp'] == game.player.mp - quote['cost']
    assert len(saved['spatial_state']['rifts']) == 1
    assert engine.store._path(game.id).read_bytes() == source
