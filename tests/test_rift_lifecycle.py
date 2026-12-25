"""Exercise actual spatial commands and saved clocks across releases and revisits."""
import random
from unittest.mock import patch

import pytest

from cultivation_life.engine import GameEngine
from cultivation_life.relationship_records import find_person
from cultivation_life.rules import max_mp
from cultivation_life.runtime import encode_rng
from cultivation_life.system import spatial
from rift_helpers import entry_payload, opening_payload
from test_npc_development_special_areas import enter_rift
from test_regional_rifts import enter, node
from test_spatial_talismans import ROOT


def start(engine, world, realm, path='dao'):
    view = engine.create_game('空间复核', 'supreme_metal', path, 20261224,
                              custom_start=dict(world=world, realm_index=realm, layer=1))
    game = engine.store.load(view['id'])
    game.settings.update(silent_events=True, guixu_event_popup=False)
    game.pending_event = None
    game.player.mp = max_mp(game.player)
    engine.store.save(game)
    return game


def move(engine, game):
    scene = spatial.current(game)
    dest = next(r['id'] for r in scene['locations'] if r['id'] != scene['location_id'])
    engine.spatial_action(game.id, 'move', {'target_id': dest, 'site_revision': spatial.site_revision(game)})
    return engine.store.load(game.id)


def test_real_capture_release_and_first_tribulation_deadline(tmp_path):
    engine = GameEngine(ROOT, tmp_path)
    game = start(engine, 'spirit', 8, 'demonic')
    npc = next(n for n in engine._all_world_npcs(game)
               if n.world == 'spirit' and n.alive and n.realm_index == 6 and n.next_tribulation_age is None)
    npc.affinity = 100
    engine.store.save(game)
    engine.contact_action(game.id, npc.id, 'friend')
    engine.begin_relationship_capture(game.id, 'friend', npc.id)
    with patch.object(random.Random, 'random', return_value=0):
        engine.choose(game.id, 'ambush', event_id='EVT_RELATION_CAPTURE_001')
        engine.choose(game.id, 'soul_seal', event_id='EVT_RELATION_CAPTURE_002')
    game = engine.store.load(game.id)
    assert game.player.prisoners[0]['id'] == npc.id
    game.rng_state = encode_rng(random.Random(0))
    engine.store.save(game)
    opened = engine.spatial_action(game.id, 'open', opening_payload(game))
    game = engine.store.load(game.id)
    engine.spatial_action(game.id, 'enter', entry_payload(game, opened['spatial']['rifts'][0]['id']))
    engine.captive_action(game.id, npc.id, 'release')
    game = engine.store.load(game.id)
    assert spatial.current(game)['kind'] == 'secluded'
    assert spatial.current(game)['npc_ids'].count(npc.id) == 1
    resident = find_person(game, npc.id)
    assert resident.next_tribulation_age is None
    first_age = resident.age
    game = move(engine, game)
    assert find_person(game, npc.id).next_tribulation_age == first_age + 3000
    engine.advance(game.id, 'rest', 1)
    shown = engine.get_game(game.id)['spatial']
    engine.spatial_action(game.id, 'explore', {'site_revision': shown['site_revision']})
    resident = find_person(engine.store.load(game.id), npc.id)
    assert resident.alive and resident.age == first_age + 102
    assert resident.next_tribulation_age == first_age + 3000 and resident.tribulation_count == 0


def test_returning_to_lost_world_keeps_resident_years_remaining(tmp_path):
    engine = GameEngine(ROOT, tmp_path)
    game = start(engine, 'celestial', 9)
    engine.manage_secret_art(game.id, 'suppress', 'activate', 4, 1)
    game = engine.store.load(game.id)
    game.rng_state = encode_rng(random.Random(0))
    engine.store.save(game)
    engine.spatial_action(game.id, 'descend', {})
    game = engine.store.load(game.id)
    scene_id = spatial.current(game)['id']
    npc = next(n for n in spatial.people(game) if n.realm_index >= 6)
    assert npc.next_tribulation_age == npc.age + 3000
    npc.next_tribulation_age = npc.age + 3
    engine.store.save(game)
    game = move(engine, game)
    enter(engine, game.id, node(engine, game, 'spirit'))
    engine.advance(game.id, 'rest', 1)
    engine.spatial_action(game.id, 'descend', {'target_id': scene_id})
    game = move(engine, engine.store.load(game.id))
    resident = find_person(game, npc.id)
    assert resident.age == npc.age + 2 and resident.alive
    assert resident.next_tribulation_age == resident.age + 1 and resident.tribulation_count == 0
    game = move(engine, game)
    resident = find_person(game, npc.id)
    assert resident.tribulation_count == 1 and resident.next_tribulation_age == resident.age + 3000


def test_consumed_natural_exit_reopens_after_one_interval_and_logs_actual_site(tmp_path):
    engine = GameEngine(ROOT, tmp_path)
    game = enter_rift(engine, start(engine, 'spirit', 6), 'secluded')
    original = spatial.current(game)['location_id']
    assert spatial.opening_quote(game)['reason']
    first = game.player.age + 160
    for due in (first, first + 160):
        engine.advance(game.id, 'rest', 7)
        game = engine.store.load(game.id)
        assert game.player.age == due - 20 and not game.spatial_state['rifts']
        game.rng_state = encode_rng(random.Random(1))
        engine.store.save(game)
        engine.advance(game.id, 'rest', 1)
        game = engine.store.load(game.id)
        row, = game.spatial_state['rifts']
        assert row['created_age'] == due and row['natural_exit']
        assert spatial.current(game)['next_open_age'] == row['expires_age'] + 160
        # First landing stays on site, second lands on a different map.
        game.rng_state = encode_rng(random.Random(2 if due == first else 0))
        engine.store.save(game)
        engine.spatial_action(game.id, 'enter', entry_payload(game, row['id']))
        game = engine.store.load(game.id)
        scene = spatial.current(game)
        assert not game.spatial_state['rifts'] and scene['next_open_age'] == due + 160
        here = next(r for r in scene['locations'] if r['id'] == scene['location_id'])
        assert here['name'] in game.history[-1].summary
        assert (here['id'] == original) == ('原地' in game.history[-1].summary) == (due == first)


def test_opening_requires_current_site_mana_and_unused_quote(tmp_path):
    engine = GameEngine(ROOT, tmp_path)
    game = start(engine, 'spirit', 8)
    game.player.layer = 7
    game.player.mp = max_mp(game.player)
    game = enter_rift(engine, game, 'secluded')
    scene = spatial.current(game)
    scene['next_open_age'] = game.player.age + 1
    game.rng_state = encode_rng(random.Random(1))
    engine.store.save(game)
    old = opening_payload(game)
    game = move(engine, game)
    natural, = game.spatial_state['rifts']
    assert natural['natural_exit']
    deadline = spatial.current(game)['next_open_age']
    path = engine.store._path(game.id)
    fresh = opening_payload(game)
    before = path.read_bytes()
    for invalid in ({}, old, {'opening_revision': 'stale'}):
        with pytest.raises(ValueError, match='过期'):
            engine.spatial_action(game.id, 'open', invalid)
        assert path.read_bytes() == before
    engine.spatial_action(game.id, 'open', fresh)
    with pytest.raises(ValueError, match='过期'):
        engine.spatial_action(game.id, 'open', fresh)
    saved = engine.store.load(game.id)
    assert saved.player.mp == game.player.mp - max_mp(game.player) / 4
    manual = saved.spatial_state['rifts'][-1]
    assert manual['id'] != natural['id'] and not manual.get('natural_exit')
    saved.rng_state = encode_rng(random.Random(3))  # local roll, then map 1
    engine.store.save(saved)
    enter(engine, game.id, manual['id'], 'local')
    saved = engine.store.load(game.id)
    assert spatial.current(saved)['next_open_age'] == deadline
    assert saved.spatial_state['rifts'] == [natural]
    assert spatial.site_key(saved) == natural['location_id']
    # A manual opening in the very same year must not extend a consumed natural exit.
    engine.spatial_action(game.id, 'open', opening_payload(saved))
    game = engine.store.load(game.id)
    assert game.spatial_state['rifts'][-1]['expires_age'] == natural['expires_age']
    enter(engine, game.id, natural['id'], 'local')
    saved = engine.store.load(game.id)
    assert spatial.current(saved)['next_open_age'] == saved.player.age + 160


def test_existing_exit_and_resident_deadlines_are_bounded_on_action(tmp_path):
    engine = GameEngine(ROOT, tmp_path)
    game = enter_rift(engine, start(engine, 'spirit', 6), 'secluded')
    scene = spatial.current(game)
    # Simulate an existing structure-13 exit without the origin flag.
    row = spatial.new_rift(game, random.Random(8), engine.maps, controlled=True)
    row.pop('natural_exit')
    scene['next_open_age'] = row['expires_age'] + 160
    engine.store.save(game)
    game = move(engine, game)
    assert spatial.current(game)['next_open_age'] == row['expires_age'] + 160
    game.spatial_state['rifts'].clear()  # Previously consumed, original deadline still saved.
    engine.store.save(game)
    engine.get_game(game.id)
    assert spatial.current(engine.store.load(game.id))['next_open_age'] == row['expires_age'] + 160
    resumed = move(engine, game)
    assert spatial.current(resumed)['next_open_age'] == game.player.age + 160

    game = enter_rift(engine, resumed, 'lost')
    npc = spatial.people(game)[0]
    npc.realm_index, npc.lifespan = 6, None
    npc.next_tribulation_age = game.player.age + 3000
    engine.store.save(game)
    updated = find_person(move(engine, game), npc.id)
    assert updated.next_tribulation_age == npc.age + 3000
