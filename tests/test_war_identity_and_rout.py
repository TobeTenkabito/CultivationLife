"""HTTP regressions for the lifetime of sects, deployed people and individual ambushes."""
import random
from unittest.mock import Mock

import pytest

from cultivation_life.content_registry import WORLD_SYSTEMS
from cultivation_life.relationship_records import find_person
from cultivation_life.rules import add_item
from cultivation_life.runtime import encode_rng
from cultivation_life.system.economy import depot
from cultivation_life.system.economy.ledger import balance, transfer_value
from cultivation_life.system.war.requirements import deployed_people
from cultivation_life.world_state import race_pair
from test_other_systems_audit_fixes import api, snapshot
from test_war_encounter_and_extinction import ambush
from test_war_membership_and_finance import clan_war, prepare
from test_war_scoring_and_depots import defensive_war, family_game
from test_war_settlement_regressions import setup_war


@pytest.fixture(autouse=True)
def no_vote(monkeypatch):
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)


@pytest.mark.parametrize('merge', [False, True])
def test_refounded_sect_has_independent_people_accounts_and_treaties(api, merge):
    e, post = api
    g = family_game(e)
    g.player.faction_id = g.player.faction_join_age = None
    e.store.save(g)
    post(g.id, 'create-faction', name='玄青门')
    g = e._load(g.id)
    old = g.player.faction_id
    previous = g.sects[old].npcs[1].id
    if merge:
        g, w = clan_war(e, g, old)
    else:
        w = e._start_war(g, 'sect', old, 'wanmo', initiated_by_player=True)
    other = g.family.id if merge else 'wanmo'
    account = 'organization:sect:' + old
    transfer_value(g, 'background:human', account, 12345, '战前资金')
    item = next(k for k, v in depot.catalog('human').items() if v['kind'] == 'item' and v['tier'] == 1)
    depot.ensure(g, g.sects[old])['stock'][item] = 11
    prepare(e, g, w, 'attacker' if merge else 'defender')
    post(g.id, 'war-peace', war_id=w['id'], term='annex' if merge else 'dissolve',
         target_power_id=old if merge else other, concede=not merge)
    before = e._load(g.id)
    assert before.sects[old].extinct and not before.player.faction_id
    post(g.id, 'create-faction', name='无极新宗')
    g = e._load(g.id)
    new = g.player.faction_id
    assert new != old and g.sects[old].name == '玄青门'
    assert balance(g, account) == balance(before, account)
    assert not balance(g, 'organization:sect:' + new)
    assert not (depot.find(g, g.sects[new]) or {}).get('stock', {}).get(item)
    assert g.sect_relations[race_pair(old, other)]['war_truce_until_unit'] > g.diplomacy_unit
    assert not g.sect_relations.get(race_pair(new, other), {}).get('war_truce_until_unit')
    assert all(find_person(g, n.id) is n for n in g.sects[new].npcs)
    victim = g.sects[new].npcs[1].id
    w = e._start_war(g, 'sect', new, 'puti', initiated_by_player=True)
    w.update(battles=2, preliminary_resolved=True, war_score=-30.)
    e.store.save(g)
    payload = dict(war_id=w['id'], term='execute', concede=True)
    post(g.id, 'war-peace', status=400, target_id=previous, **payload)
    post(g.id, 'war-peace', target_id=victim, **payload)
    saved = e._load(g.id)
    assert find_person(saved, previous).alive and not find_person(saved, victim).alive
    assert saved.wars[-1]['roster_deaths'][victim] == 'execution'
    if merge:
        _, fresh = clan_war(e, saved, new)
        assert fresh['defender_id'] == new


def test_stale_ambush_cannot_spend_or_kill_on_new_target(api):
    e, post = api
    g, w = setup_war(e)
    add_item(g.player, 'spirit_stone', 500)
    ambush(e, g, w, 'wm_ji')
    e.store.save(g)
    first = e.get_game(g.id)['pending_event']
    post(g.id, 'choice', event_id=first['id'], choice_id='escape', vanguard_id=first['vanguard_id'])
    g = e._load(g.id)
    g.diplomacy_unit += 2
    ambush(e, g, g.wars[0], 'wm_sha')
    e.store.save(g)
    second = e.get_game(g.id)['pending_event']
    assert second['id'] == first['id'] and second['vanguard_id'] != first['vanguard_id']
    before = snapshot(e, g.id)
    for action in ('fight', 'escape'):
        for token in (first['vanguard_id'], None):
            error = post(g.id, 'choice', status=400, event_id=first['id'], choice_id=action, vanguard_id=token)
            assert '遭遇已变化' in error['error'] and e.store._path(g.id).read_bytes() == before
    post(g.id, 'choice', event_id=second['id'], choice_id='fight', vanguard_id=second['vanguard_id'])
    assert not e.store.load(g.id).pending_event


@pytest.mark.parametrize('mode', ['enemy', 'escaped', 'ordinary'])
def test_same_sect_exception_requires_actual_enemy_ambusher(api, mode):
    e, post = api
    g, w = clan_war(e, family_game(e), 'tianjian')
    victims = e._available_warriors(g, w, 'defender')
    victim = min(victims, key=e._npc_power)
    for n in victims:
        if n is not victim:
            n.realm_index, n.layer = 5, 7
    p = g.player
    p.faction_warnings.append('same_sect_kill:tianjian')
    p.faction_contribution, p.faction_reward_preference = 123, 'opportunity'
    g.rng_state = encode_rng(random.Random(3))
    target = ambush(e, g, w, victim.id)
    if mode == 'escaped':
        w['escaped']['defender'].append(victim.id)
    elif mode == 'ordinary':
        target.pop('war_id')  # Same opponent and current war, unrelated encounter.
    e.store.save(g)
    post(g.id, 'choice', event_id=g.pending_event['id'], choice_id='fight',
         vanguard_id=g.pending_event['vanguard_id'])
    saved = e._load(g.id)
    assert not find_person(saved, victim.id).alive
    player = saved.player
    if mode == 'enemy':
        assert player.faction_id == 'tianjian' and player.faction_join_age == p.faction_join_age
        assert player.faction_contribution == 123 and player.faction_reward_preference == 'opportunity'
        assert player.faction_warnings == p.faction_warnings and not player.hostility.get('sect:tianjian')
    else:
        assert player.faction_id is None and player.faction_join_age is None
        assert not player.faction_contribution and player.faction_reward_preference is None
        assert player.allegiance_race == (p.lineage_race or p.race)
        assert player.hostility['sect:tianjian'] >= 90


def test_roster_blocks_expulsion_until_peace_and_preserves_person(api, monkeypatch):
    e, post = api
    g, w = clan_war(e, family_game(e))
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', True)
    assert e.get_game(g.id)['family']['roster'][0]['war_assigned']
    for phase in ('active', 'peace_ready', 'withdrawing'):
        w['status'] = phase
        e.store.save(g)
        before = snapshot(e, g.id)
        for route in ('family-action', 'intrigue-personnel'):
            error = post(g.id, route, status=400, action='expel', kind='family', npc_id='family_heir')
            assert '参战名册' in error['error']
            assert e.store._path(g.id).read_bytes() == before
    w['status'] = 'active'
    e.store.save(g)
    with monkeypatch.context() as disabled:
        disabled.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)
        post(g.id, 'war-peace', war_id=w['id'], term='white_peace')
    assert not e.get_game(g.id)['family']['roster'][0]['war_assigned']
    post(g.id, 'family-action', action='expel', npc_id='family_heir')
    saved = e._load(g.id)
    assert find_person(saved, 'family_heir') is saved.notable_npcs['family_heir']
    assert not saved.family.npcs and saved.player.offspring[0]['family_traits']['expelled']


@pytest.mark.parametrize('missing', [False, True])
def test_conflicted_or_missing_person_cannot_fight_or_be_executed(api, missing):
    e, post = api
    if missing:
        g, w = clan_war(e, family_game(e))
        victim = g.family.npcs.pop()
        g.player.offspring[0].setdefault('family_traits', {})['expelled'] = True
    else:
        from copy import deepcopy
        g, w = setup_war(e)
        victim = e._available_warriors(g, w, 'attacker')[0]
        old = deepcopy(victim)
        old.name, old.faction_id = '旧宗门人', None
        g.notable_npcs[old.id] = old
    w.update(battles=2, preliminary_resolved=True)
    e.store.save(g)
    g = e._load(g.id)
    w = g.wars[0]
    available = e._available_warriors(g, w, 'attacker')
    assert available == deployed_people(g, w, 'attacker')
    assert victim.id not in [n.id for n in available]
    before = snapshot(e, g.id)
    result = post(g.id, 'war-peace', status=400, war_id=w['id'], term='execute', target_id=victim.id, concede=True)
    assert '参战名册' in result['error'] and e.store._path(g.id).read_bytes() == before


@pytest.mark.parametrize('field', [True, False])
def test_last_fallen_member_closes_sect_before_treaty(api, field):
    e, post = api
    g, w = defensive_war(e, -100.)
    for n in e._sect_members(g, g.sects['wanmo']):
        if n.id != 'wm_sha':
            n.alive = False
            w.setdefault('roster_deaths', {})[n.id] = 'battle'
    for n in e._available_warriors(g, w, 'defender'):
        n.combat_factor = 1e6
    assert not g.sects['wanmo'].extinct
    if field:
        g.rng_state = encode_rng(random.Random(1))
        e.store.save(g)
        post(g.id, 'war-action', war_id=w['id'], action='round', expected_battles=2)
    else:
        e._resolve_abstract_defeat(g, w, 'attacker', Mock(random=lambda: 0., choices=lambda rows, **kw: rows[:1]))
        e.store.save(g)
    saved = e.store.load(g.id)
    assert saved.wars[0]['roster_deaths']['wm_sha'] == 'battle' and saved.sects['wanmo'].extinct
    assert sum(h.event_id == 'SYS_SECT_EXTINCT' for h in saved.history) == 1
    assert e.get_game(g.id)['war_system']['wars'][0]['white_peace_only']
    post(g.id, 'war-peace', status=400, war_id=w['id'], term='vassal')
    post(g.id, 'war-peace', war_id=w['id'], term='white_peace')


@pytest.mark.parametrize('score,loser,expected', [
    (100., 'attacker', -20.), (-100., 'defender', 20.),
    (-77., 'attacker', -77.), (78., 'defender', 78.), (100., 'both', 0.),
])
def test_rout_does_not_transfer_losers_lead(api, score, loser, expected):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, preliminary_resolved=True, war_score=score)
    for side in ('attacker', 'defender'):
        if loser in {side, 'both'}:
            w['escaped'][side] = list(w['roster'][side])
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='round', expected_battles=2)
    saved = e.store.load(g.id).wars[0]
    assert saved['status'] == 'peace_ready' and saved['war_score'] == expected
    if loser == 'attacker':
        assert saved['peace_offer']['budget'] == abs(expected)
    if expected == 20.:
        post(g.id, 'war-peace', status=400, war_id=w['id'], term='vassal')
