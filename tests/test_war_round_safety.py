"""Regressions for empty deployments, stale orders, logistics and treaty effects."""
import random
from unittest.mock import patch

import pytest

from test_guard_workforce_fixes import deploy_guard
from test_other_systems_audit_fixes import api, snapshot
from test_strategic_dispatch import reserve_game
from test_strategic_peace import finished, offer_command
from test_war_settlement_regressions import setup_war
from cultivation_life.engine.composition.strategic_war import bind
from cultivation_life.runtime import encode_rng
from cultivation_life.system.economy import depot, fleet_network
from cultivation_life.system.economy.ledger import balance, transfer_value
from cultivation_life.system.strategic_war import lifecycle, peace
from cultivation_life.system.war import logistics, requirements


@pytest.mark.parametrize('mode', ['ai', 'round', 'auto'])
def test_empty_attacker_cannot_generate_field_victories(api, mode):
    e, post = api
    g, w = setup_war(e, mode != 'ai')
    for side in ('attacker', 'defender'):
        transfer_value(g, 'background:human', logistics.wallet(w, side), 100000, '初始军费')
    w['escaped']['attacker'] = list(w['roster']['attacker'])
    if mode == 'round':
        e.store.save(g)
        post(g.id, 'war-action', action='round', war_id=w['id'], expected_battles=w['battles'])
    else:
        g.settings['auto_advance_player_wars'] = mode == 'auto'
        for i in range(10):
            e._advance_wars_unit(g, random.Random(42 + i))
        e.store.save(g)
    saved = e.store.load(g.id)
    actual = saved.wars[0]
    assert actual['status'] == ('ended' if mode == 'ai' else 'peace_ready')
    assert actual['winner'] == 'defender' and actual['war_score'] == -20
    assert actual['battles'] == actual['logistics']['round'] == 0
    assert not saved.sects['tianjian'].extinct and saved.player.faction_id == 'tianjian'


def test_player_can_fight_without_friendly_npcs(api):
    e, post = api
    g, w = setup_war(e)
    w['escaped']['attacker'] = list(w['roster']['attacker'])
    e.store.save(g)
    with patch.object(e, '_combat', wraps=e._combat) as combat:
        post(g.id, 'war-action', action='participate_round', war_id=w['id'], expected_battles=w['battles'])
    combat.assert_called_once()
    assert e.store.load(g.id).wars[0]['battles'] == 1


def test_solo_victory_holds_the_front_for_this_round_only(api):
    e, post = api
    g, w = setup_war(e)
    for side in ('attacker', 'defender'):
        transfer_value(g, 'background:human', logistics.wallet(w, side), 100000, '战前经费')
    w['escaped']['attacker'] = list(w['roster']['attacker'])
    w['escaped']['defender'] = [n.id for n in e._available_warriors(g, w, 'defender') if n.realm_index >= 4]
    e.store.save(g)
    post(g.id, 'war-action', action='participate_round', war_id=w['id'], expected_battles=0)
    saved = e.store.load(g.id)
    actual = saved.wars[0]
    assert saved.player.hp > 0 and '你亲自击退' in actual['logs'][-1]['text']
    assert actual['status'] == 'active' and actual['morale']['attacker'] > 0 and actual['war_score'] > 0
    assert actual['battles'] == actual['logistics']['round'] == 1
    post(g.id, 'war-action', action='round', war_id=w['id'], expected_battles=1)
    actual = e.store.load(g.id).wars[0]
    assert actual['winner'] == 'defender' and actual['logistics']['round'] == 1


def test_stale_round_orders_are_rejected_before_spending(api):
    e, post = api
    g, w = setup_war(e)
    for side in ('attacker', 'defender'):
        transfer_value(g, 'background:human', logistics.wallet(w, side), 100000, '战前经费')
    e.store.save(g)
    post(g.id, 'war-action', action='round', war_id=w['id'], expected_battles=0)
    before = snapshot(e, g.id)
    assert e.store.load(g.id).wars[0]['status'] == 'active'
    for action in ('round', 'participate_round'):
        for stale in (None, 0, True, '1', 2):
            post(g.id, 'war-action', status=400, action=action, war_id=w['id'], expected_battles=stale)
            assert e.store._path(g.id).read_bytes() == before
    post(g.id, 'war-action', action='participate_round', war_id=w['id'], expected_battles=1)
    actual = e.store.load(g.id).wars[0]
    assert actual['battles'] == actual['logistics']['round'] == 2
    assert '你在战场上不敌' in actual['logs'][-1]['text'] and '切磋' not in actual['logs'][-1]['text']


def test_repeated_vanguard_draw_and_existing_pending_save(api):
    e, post = api
    g, w = setup_war(e)
    # A single candidate guarantees that identity cannot be inferred from the roster.
    w['escaped']['defender'] = w['roster']['defender'][1:]
    e.store.save(g)
    def draw():
        return post(g.id, 'war-action', action='conquest', war_id=w['id'])['pending_event']
    old = draw()
    post(g.id, 'choice', event_id=old['id'], choice_id='delay', vanguard_id=old['vanguard_id'])
    current = draw()
    assert current['runtime'] == old['runtime'] and current['vanguard_id'] != old['vanguard_id']
    before = snapshot(e, g.id)
    for choice in ('fight', 'delay'):
        for token in (None, old['vanguard_id']):
            post(g.id, 'choice', status=400, event_id=old['id'], choice_id=choice, vanguard_id=token)
            assert e.store._path(g.id).read_bytes() == before
    # A pre-fix structure-13 save may already be waiting for a choice.
    saved = e.store.load(g.id)
    del saved.pending_event['vanguard_id']
    e.store.save(saved)
    post(g.id, 'choice', event_id=old['id'], choice_id='delay')
    assert not e.store.load(g.id).pending_event


@pytest.mark.parametrize('term, concede, outcome', [
    ('stones', True, ('defender', 'attacker')),
    ('stones', False, ('attacker', 'defender')),
    ('white_peace', False, (None, None)),
])
def test_treaty_replaces_both_victory_fields(api, term, concede, outcome):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=45.)
    w['escaped']['defender'] = list(w['roster']['defender'])
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='round', expected_battles=2)
    assert e.store.load(g.id).wars[0]['winner'] == 'attacker'
    with patch.object(e, '_vote_probability', return_value=1.):
        result = post(g.id, 'war-peace', war_id=w['id'], term=term, concede=concede)
    for actual in (result['war_system']['wars'][0], e.store.load(g.id).wars[0]):
        assert actual['status'] == 'ended' and (actual['winner'], actual['loser']) == outcome


def test_concession_requires_explicit_eligible_own_target_before_vote(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=31.)
    escaped, chosen = e._available_warriors(g, w, 'attacker')[-2:]
    w['escaped']['attacker'].append(escaped.id)
    enemy = e._available_warriors(g, w, 'defender')[0]
    e.store.save(g)
    args = dict(war_id=w['id'], term='execute', concede=True, target_power_id='wanmo')
    before = snapshot(e, g.id)
    with patch.object(e, '_intrigue_resolve', wraps=e._intrigue_resolve) as vote:
        for identity in ('', enemy.id, escaped.id):
            post(g.id, 'war-peace', status=400, target_id=identity, **args)
            assert e.store._path(g.id).read_bytes() == before
        vote.assert_not_called()
    with patch.object(e, '_vote_probability', return_value=1.):
        post(g.id, 'war-peace', target_id=chosen.id, **args)
    saved = e.store.load(g.id)
    assert saved.wars[0]['status'] == 'ended' and not e._find_npc(saved, chosen.id).alive
    assert e._find_npc(saved, enemy.id).alive and e._find_npc(saved, escaped.id).alive


@pytest.mark.parametrize('reason', ['death', 'escape'])
def test_stale_vanguard_does_not_substitute_or_charge(api, reason):
    e, post = api
    g, w = setup_war(e)
    e.store.save(g)
    event = post(g.id, 'war-action', war_id=w['id'], action='conquest')['pending_event']
    stale = e.store.load(g.id)
    missing = stale.pending_event['runtime']['enemy_ids'][0]
    if reason == 'death':
        npc = e._find_npc(stale, missing)
        npc.alive, npc.death_reason = False, '寿终'
    else:
        stale.wars[0]['escaped']['defender'].append(missing)
    e.store.save(stale)
    with patch.object(e, '_combat', wraps=e._combat) as combat:
        post(g.id, 'choice', choice_id='fight', event_id='EVT_WAR_VANGUARD_001',
             vanguard_id=event['vanguard_id'])
        combat.assert_not_called()
    saved = e.store.load(g.id)
    assert not saved.pending_event and not saved.wars[0]['preliminary_resolved']
    assert (saved.player.hp, saved.player.mp) == (stale.player.hp, stale.player.mp)
    for key in ('morale', 'battles', 'logistics', 'war_score'):
        assert saved.wars[0][key] == stale.wars[0][key]
    event = post(g.id, 'war-action', war_id=w['id'], action='conquest')['pending_event']
    retry = e.store.load(g.id)
    assert missing not in retry.pending_event['runtime']['enemy_ids']
    retry.pending_event['runtime']['required_power'] = 1.
    e.store.save(retry)
    with patch.object(e, '_combat', wraps=e._combat) as combat:
        post(g.id, 'choice', choice_id='fight', event_id='EVT_WAR_VANGUARD_001',
             vanguard_id=event['vanguard_id'])
    assert combat.call_args.args[1]['target_power'] > 1
    assert e.store.load(g.id).wars[0]['preliminary_resolved']


@pytest.mark.parametrize('occupied', [1, 2])
def test_fleet_receipts_require_review_of_capacity_changes(api, occupied):
    e, post = api
    g, row, child = finished(e)
    world = row['world']
    region = g.economy_v2['transport']['worlds'][world]

    def fill(org, count):
        owned = fleet_network.active_fleets(g, world, 'sect', org.id)
        for _ in range(count - len(owned)):
            fleet_network.new_fleet(g, region, world, org.id, 'sect', org.location_id, '产权测试')
        return sorted(f['id'] for f in fleet_network.active_fleets(g, world, 'sect', org.id))

    targets = fill(g.sects[child['defender_id']], 2)
    original = offer_command(e, g, row, 'economic_rights')
    fill(g.sects[child['attacker_id']], occupied)
    updated = offer_command(e, g, row, 'economic_rights')
    assert updated['expected_quote'] != original['expected_quote']
    effect = peace.package(bind(e), g, row, 'attacker', 'economic_rights')['effects'][0]
    assert effect['fleets'] == targets[:2 - occupied]
    assert effect['released'] == targets[2 - occupied:]
    e.store.save(g)
    before = snapshot(e, g.id)
    post(g.id, 'strategic-war', status=400, **original)
    assert e.store._path(g.id).read_bytes() == before
    with patch.object(e, '_vote_probability', return_value=1.):
        post(g.id, 'strategic-war', **updated)
    saved = e.store.load(g.id)
    treaty = saved.strategic_war_state['wars'][0]['treaty']
    assert treaty['effects'] == [effect]
    receipt, = next(w for w in saved.wars if w['id'] == child['id'])['economic_transfers']
    fleets = saved.economy_v2['transport']['worlds'][world]['fleets']
    for key in ('fleets', 'released'):
        assert receipt[key] == effect[key]
    assert all(fleets[k]['owner_id'] == child['attacker_id'] for k in effect['fleets'])
    assert all(fleets[k]['owner_kind'] == 'independent' for k in effect['released'])


def test_scout_uses_current_enemy_then_preserves_snapshot(api):
    e, post = api
    g, w = setup_war(e)
    for side in ('attacker', 'defender'):
        transfer_value(g, 'background:human', logistics.wallet(w, side), 100000, '初始军费')
    row = w['logistics']['sides']['defender']
    available = e._available_warriors(g, w, 'defender')
    w['escaped']['defender'] = [n.id for n in available if n.realm_index == 4]
    market = g.economy_v2['markets']['human:' + row['location']]
    row['items'].clear()
    for key in requirements.SHARES:
        for level in (2, 3):
            item = requirements.suitable(market, f'{key}:{level}')[0]
            row['items'][item] = 8
    g.rng_state = encode_rng(random.Random(1))
    e.store.save(g)
    shown = post(g.id, 'war-action', war_id=w['id'], action='scout')
    intel = shown['war_system']['wars'][0]['supplies']['defender']
    saved = e.store.load(g.id)
    war = saved.wars[0]
    current = logistics.public(saved, war, None)['defender']
    assert current['turns'] > 0 and intel['snapshot_turns'] == pytest.approx(current['turns'])
    assert war['logistics']['intel']['attacker']['need'] == current['need']
    assert intel['need'] is None and not intel['items'] and not intel['realm_groups']
    war['escaped']['defender'].clear()
    assert logistics.public(saved, war, None)['defender']['turns'] == 0
    assert logistics.public(saved, war, 'attacker')['defender']['snapshot_turns'] == intel['snapshot_turns']


@pytest.mark.parametrize('action', ['round', 'participate_round', 'auto'])
def test_supply_collapse_before_combat_spares_guard(api, action):
    e, post = api
    g = e._load(e.create_game('护山阵', 'none', 'dao', 9910, preset_id='nascent')['id'])
    g.pending_event = None
    g.player.faction_id = 'tianjian'
    org = g.sects['tianjian']
    org.founded_by_player = True
    org.founder_player_id = g.id
    g.player.location_id = org.location_id
    g = deploy_guard(e, post, g)
    rel = e._war_relation(g, 'sect', 'wanmo', 'tianjian')
    e._set_diplomatic_relation(g, rel, 'war', 'wanmo', 'tianjian', 'sect', -80)
    w = g.wars[-1]
    w['location_id'] = g.player.location_id
    assert e._sect_guard_power(g, 'tianjian', world=w['world'], location_id=w['location_id']) > 0
    for side in ('attacker', 'defender'):
        w['morale'][side] = 1.
        w['logistics']['sides'][side]['items'].clear()
        for key in (logistics.wallet(w, side), depot.treasury(g, g.sects[w[side + '_id']])):
            transfer_value(g, key, 'background:human', balance(g, key), '断供')
    if action == 'auto':
        g.settings['auto_advance_player_wars'] = True
        e._advance_wars_unit(g, random.Random(42))
        e.store.save(g)
    else:
        e.store.save(g)
        post(g.id, 'war-action', action=action, war_id=w['id'], expected_battles=w['battles'])
    saved = e.store.load(g.id)
    guard = saved.player.formation_ground_arrays[0]
    assert guard['durability'] == 100 and guard['battles'] == 0
    actual = saved.wars[-1]
    assert actual['status'] == 'peace_ready' and actual['winner'] is None
    assert actual['battles'] == 0 and actual['logistics']['round'] == 1


def test_voice_waits_for_actual_handover(api):
    e, post = api
    g, w = setup_war(e, False)
    g.player.realm_index = 4
    w['battles'] = 2
    e.store.save(g)
    shown = e.get_game(g.id)['war_system']['wars'][0]
    assert shown['awaiting_command'] and shown['can_participate']
    assert not any(shown[key] for key in ('player_controls', 'can_negotiate', 'can_call_allies', 'supply_actions'))
    post(g.id, 'war-action', status=400, action='round', war_id=w['id'], expected_battles=shown['battles'])
    g = e.store.load(g.id)
    e._advance_wars_unit(g, random.Random(42))
    e.store.save(g)
    shown = e.get_game(g.id)['war_system']['wars'][0]
    assert shown['player_controls'] and shown['supply_actions'] and shown['can_negotiate']
    assert not shown['awaiting_command']
    post(g.id, 'war-action', action='round', war_id=w['id'], expected_battles=shown['battles'])


def test_initial_deadline_excludes_preparation_and_reinforcements(api):
    e, _ = api
    g, row, _, _ = reserve_game(e)
    arrivals = []
    for child in g.wars:
        if child.get('strategic_war_id') != row['id']:
            continue
        initial = [j for group in child['journeys'].values() for j in group if not j.get('reinforcement')]
        initial.extend(child['cargo_journeys'].values())
        arrival = child['deployment_age'] + max(j['years'] for j in initial)
        assert child['next_battle_age'] == arrival + 10
        arrivals.append(arrival)
    assert row['deadline_age'] == max(arrivals) + 200
    deps, rng = bind(e), random.Random(641)
    for year in range(g.player.age + 1, max(arrivals) + 201):
        assert row['status'] == 'active'
        g.player.age = year
        lifecycle.advance(deps, g, rng)
    assert row['status'] == 'settling'
    assert all(c['status'] in {'withdrawing', 'ended'} for c in g.wars if c.get('strategic_war_id') == row['id'])
    e.store.save(g)
    assert e.store.load(g.id).strategic_war_state['wars'][0]['status'] == 'settling'
