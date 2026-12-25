"""Spatial actions retain personal effects and settle against the occupied site."""
import copy
import random

import pytest

from cultivation_life import traits
from cultivation_life.debug.runtime import Runtime
from cultivation_life.content_registry import TECHNIQUE_CATALOG
from cultivation_life.engine import GameEngine
from cultivation_life.relationship_records import find_person
from cultivation_life.rules import add_item, max_hp, max_mp, opportunity_required
from cultivation_life.runtime import encode_rng
from cultivation_life.soul_rules import body_cap, soul_cap
from cultivation_life.system import spatial
from test_npc_development_special_areas import enter_rift, new_action, training_case
from test_regional_rifts import enter, node
from test_rift_lifecycle import move, start
from test_spatial_talismans import ROOT
from test_survival_settlement import attach_second


@pytest.fixture
def engine(tmp_path):
    return GameEngine(ROOT, tmp_path / 'saves')


@pytest.mark.parametrize('outcome', ['local', 'secluded', 'passage'])
def test_next_breakthrough_pill_is_not_spent_by_a_rift(engine, outcome):
    game = start(engine, 'human', 4)
    p = game.player
    p.layer = 9
    p.opportunity = opportunity_required(p)
    engine._resolve_breakthroughs(game, random.Random(9))
    add_item(p, 'return_heaven_herb', 2)
    engine.store.save(game)
    engine.use_item(game.id, 'return_heaven_herb')
    game = engine.store.load(game.id)
    enter(engine, game.id, node(engine, game, 'spirit'), outcome)
    view = engine.get_game(game.id)
    assert view['breakthrough']['chance']['aid_bonus'] == pytest.approx(.1)
    with pytest.raises(ValueError, match='已经服用'):
        engine.use_item(game.id, 'return_heaven_herb')
    saved = engine.store.load(game.id).player
    assert saved.active_breakthrough_aids == ['return_heaven_herb']
    assert sum(i.quantity for i in saved.inventory if i.id == 'return_heaven_herb') == 1


@pytest.mark.parametrize('area', ['secluded', 'lost'])
def test_training_cost_per_unit_and_sense_gain_per_year_at_actual_site(engine, area):
    game = enter_rift(engine, start(engine, 'human', 4), area)
    p = game.player
    p.body_technique = copy.deepcopy(TECHNIQUE_CATALOG['TECH_BODY_MORTAL'])
    p.divine_sense_technique = copy.deepcopy(TECHNIQUE_CATALOG['TECH_SPIRIT_SENSE'])
    p.hp, p.mp = max_hp(p), max_mp(p)
    p.body_energy, p.soul_energy = body_cap(p), soul_cap(p)
    engine.store.save(game)
    engine.advance(game.id, 'body_train', 1)
    game = engine.store.load(game.id)
    assert game.player.body_progress > 0
    assert game.player.body_energy == pytest.approx(.9 * body_cap(p))
    annual = []
    for index, units in enumerate((1, 2)):
        if index:
            game = move(engine, game)
        before = game.player
        view = engine.get_game(game.id)
        site = next(r for r in view['map']['locations'] if r['current'])
        expected = engine._sense_training_step(before, site['qi_gain_efficiencies'], site['qi_concentrations'])
        if area == 'secluded':
            expected *= spatial.cfg()['secluded_multiplier']
        engine.advance(game.id, 'sense_train', units)
        game = engine.store.load(game.id)
        after = game.player
        assert after.age - before.age == units * 5
        actual = (after.divine_sense_experience - before.divine_sense_experience) / (units * 5)
        assert actual == pytest.approx(expected)
        annual.append(actual)
    assert annual[0] != annual[1]
    assert after.soul_energy == pytest.approx(.7 * soul_cap(p))
    assert after.hp == pytest.approx(.86 * max_hp(p))
    assert after.mp == pytest.approx(.68 * max_mp(p))


def test_soul_depletion_interrupts_the_first_training_unit(engine):
    game = enter_rift(engine, start(engine, 'human', 4), 'secluded')
    p = game.player
    p.divine_sense_technique = copy.deepcopy(TECHNIQUE_CATALOG['TECH_SPIRIT_SENSE'])
    p.soul_energy = .05 * soul_cap(p)
    game.rng_state = encode_rng(random.Random(0))  # Possession crisis on depletion.
    engine.store.save(game)
    engine.advance(game.id, 'sense_train', 3)
    after = engine.store.load(game.id).player
    assert after.soul_energy == 0 and after.nascent_state['crisis'] == 'possession'
    assert after.age == p.age + 1
    with pytest.raises(ValueError, match='危机'):
        engine.advance(game.id, 'sense_train', 1)


@pytest.mark.parametrize('area', ['secluded', 'lost'])
def test_meditation_bonus_and_annual_recovery(engine, area):
    gains = []
    for meditation in (False, True):
        game = enter_rift(engine, start(engine, 'human', 4), area)
        p = game.player
        p.trait_state = {}
        if meditation:
            assert traits.grant(p.trait_state, 'meditation', '先天')
        p.technique = copy.deepcopy(TECHNIQUE_CATALOG['TECH_BASIC_QI'])
        p.opportunity = 0
        p.hp, p.mp = .4 * max_hp(p), .1 * max_mp(p)
        game.rng_state = encode_rng(random.Random(42))
        engine.store.save(game)
        engine.advance(game.id, 'cultivate', 1)
        after = engine.store.load(game.id).player
        assert after.hp == pytest.approx(.55 * max_hp(p))
        assert after.mp == pytest.approx(.85 * max_mp(p))
        gains.append(after.opportunity)
    assert gains[0] > 0 and gains[1] == pytest.approx(1.04 * gains[0])


def test_old_scene_and_repeated_move_rejected_without_charging(engine):
    game = enter_rift(engine, start(engine, 'human', 4), 'secluded')
    previous = engine.get_game(game.id)['spatial']['site_revision']
    game = enter_rift(engine, game, 'secluded')  # A different instance during the same year.
    current = engine.get_game(game.id)['spatial']
    revision = current['site_revision']
    assert previous != revision
    path = engine.store._path(game.id)
    original = path.read_bytes()
    for payload in ({}, {'site_revision': previous}):
        with pytest.raises(ValueError, match='过期'):
            engine.spatial_action(game.id, 'explore', payload)
        assert path.read_bytes() == original
    game = move(engine, game)
    target = spatial.site_key(game)
    refreshed = engine.get_game(game.id)['spatial']['site_revision']
    before = path.read_bytes()
    for quote in (revision, refreshed):
        with pytest.raises(ValueError, match='过期|已经位于'):
            engine.spatial_action(game.id, 'move', dict(target_id=target, site_revision=quote))
        assert path.read_bytes() == before
    view = engine.spatial_action(game.id, 'explore', dict(site_revision=refreshed))
    assert view['spatial']['scene']['explored'] == 1
    assert view['player']['age'] == game.player.age + 1


def test_carried_person_tracks_local_rifts_and_move_until_release(engine):
    game = training_case(engine)
    second = attach_second(game)
    outside = find_person(game, 'outside-student').location_id
    for step in ('ordinary', 'walk', 'instance'):
        if step == 'walk':
            game = move(engine, enter_rift(engine, game, 'secluded'))
        else:
            before = spatial.site_key(game)
            game.rng_state = encode_rng(random.Random(0))
            enter(engine, game.id, node(engine, game, 'spirit'), 'local')
            game = engine.store.load(game.id)
            assert spatial.site_key(game) != before
        held = find_person(game, 'held', include_inactive=True)
        assert held is game.player.prisoners[0].person
        assert held.location_id == spatial.site_key(game)
        assert find_person(game, second.id, include_inactive=True).location_id is None
        assert find_person(game, 'outside-student').location_id == outside
    new_action(engine, game.id, dict(action='teach', kind='prisoner', target_id='held',
                                    content_id='TECH_BASIC_QI'))
    engine.captive_action(game.id, 'held', 'release')
    game = engine.store.load(game.id)
    freed = find_person(game, 'held')
    assert freed.location_id == spatial.site_key(game) and freed.technique_levels['TECH_BASIC_QI'] == 1
    assert spatial.current(game)['npc_ids'].count('held') == 1


def test_rift_expulsion_retains_the_prepared_pill(engine):
    game = start(engine, 'spirit', 7)
    game.player.layer = 9
    add_item(game.player, 'sanqi_divine_fruit')
    engine.store.save(game)
    engine.use_item(game.id, 'sanqi_divine_fruit')
    game = engine.store.load(game.id)
    enter(engine, game.id, node(engine, game, 'human'))
    saved = engine.store.load(game.id)
    assert saved.player.world == 'spirit'
    assert any('界面排斥' in row.summary for row in saved.history)
    assert saved.player.active_breakthrough_aids == ['sanqi_divine_fruit']


def test_debug_explore_does_not_reuse_a_previous_year(engine, tmp_path):
    game = enter_rift(engine, start(engine, 'human', 4), 'secluded')
    source = engine.store._path(game.id).read_bytes()
    runtime = Runtime(ROOT, tmp_path / 'debug', engine.store)
    sid = runtime.start(game.id)['session_id']
    view = runtime.execute('game view /spatial', session_id=sid)['data']['view']

    def submit(key):
        return runtime.execute('spatial action', session_id=sid,
            arguments=dict(action='explore', site_revision=view['site_revision']),
            expected_revision=runtime.load(sid)['revision'], request_key=key)

    submit('fresh')
    with pytest.raises(RuntimeError) as rejected:
        submit('stale')
    assert '过期' in str(rejected.value.__cause__)
    assert runtime.load(sid)['current']['game']['player']['age'] == game.player.age + 1
    assert engine.store._path(game.id).read_bytes() == source
