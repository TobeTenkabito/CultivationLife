"""Coalition command, depot transport and ordinary treaty regressions through saved games."""

import random
from unittest.mock import Mock

import pytest

from cultivation_life.content_registry import WORLD_SYSTEMS
from cultivation_life.rules import add_item
from cultivation_life.system.economy import depot
from cultivation_life.system.economy.ledger import transfer_value
from cultivation_life.system.war import logistics, requirements, supply
from cultivation_life.world_state import race_pair
from test_other_systems_audit_fixes import api, snapshot
from test_war_scoring_and_depots import family_game
from test_war_settlement_regressions import setup_war


@pytest.fixture(autouse=True)
def no_vote(monkeypatch):
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)


def start(e, g):
    w = e._start_war(g, 'sect', 'tianjian', 'wanmo', initiated_by_player=True)
    w.update(battles=2, war_score=100., preliminary_resolved=True)
    return w


def test_family_reinforcement_keeps_authority_with_principal(api):
    e, post = api
    g = family_game(e)
    e._war_relation(g, 'sect', 'tianjian', g.family.id).update(status='alliance', affinity=100.)
    w = start(e, g)
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='call_allies', ally_id=g.family.id)
    saved = e._load(g.id)
    war = saved.wars[0]
    assert e._participant_side(war, g.family.id) == 'attacker'
    assert e._war_player_identity(saved, war) == 'tianjian'
    e._advance_wars_unit(saved, random.Random(3))
    assert war['controller'] == 'player' and war['battles'] == 2
    assert e._public_war_system(saved)['wars'][0]['can_negotiate']
    post(g.id, 'war-peace', war_id=w['id'], term='white_peace')


@pytest.mark.parametrize('term', ['annex', 'dissolve'])
def test_external_appointment_ends_without_detaching_spouse(api, term):
    e, post = api
    g = family_game(e)
    add_item(g.player, 'spirit_stone', 500)
    e._war_relation(g, 'sect', g.family.id, 'wanmo').update(status='alliance', affinity=100.)
    e.store.save(g)
    e.family_action(g.id, 'marry', {'npc_id': 'family_heir'})
    g = e._load(g.id)
    spouse = next(n for n in g.family.npcs if n.id == 'family_heir').family_traits['spouse_id']
    e.family_action(g.id, 'send_sect', {'npc_id': spouse, 'sect_id': 'wanmo'})
    g = e._load(g.id)
    w = start(e, g)
    for n in e._available_warriors(g, w, 'attacker'):
        n.combat_factor = 1000000.
    e.store.save(g)
    post(g.id, 'war-peace', war_id=w['id'], term=term)
    saved = e._load(g.id)
    member, = [n for n in saved.family.npcs if n.id == spouse]
    assert member.alive and member.family_traits['spouse_id'] == 'family_heir'
    assert member.faction_id == ('tianjian' if term == 'annex' else None)
    assert spouse not in saved.notable_npcs
    assert all(n.id != spouse for sect in saved.sects.values() for n in sect.npcs)
    assert (member in e._sect_members(saved, saved.sects['tianjian'])) == (term == 'annex')


@pytest.mark.parametrize('weak', [True, False])
def test_third_party_vassalage_matches_family_diplomacy(api, weak):
    e, post = api
    g = family_game(e)
    if weak:
        for n in g.sects['puti'].npcs:
            n.realm_index, n.layer, n.age, n.lifespan = 1, 1, 30, 110
    e.store.save(g)
    e.family_action(g.id, 'diplomacy', {'target_id': 'wanmo', 'status': 'war'})
    g = e._load(g.id)
    w = g.wars[0]
    w.update(battles=2, preliminary_resolved=True)
    e.store.save(g)
    expected = g.family.id if weak else 'puti'
    view = e.get_game(g.id)['war_system']['wars'][0]
    assert next(p for p in view['third_parties'] if p['id'] == 'puti')['family_overlord'] == expected
    post(g.id, 'war-peace', war_id=w['id'], term='change_relation', concede=True,
         third_party_id='puti', third_status='vassal')
    saved = e._load(g.id)
    key = race_pair(g.family.id, 'puti')
    relation = saved.sect_relations[key]
    assert relation['overlord'] == expected
    receipt, = saved.wars[0]['peace_relations']
    assert receipt['power_id'] == g.family.id and receipt['third_party_id'] == 'puti'
    assert receipt['overlord'] == expected and receipt['subject'] == relation['subject']
    assert saved.history[-1].state_diff['relations'] == [receipt]
    assert '菩提寺' in saved.history[-1].summary and '沈氏' in saved.wars[0]['logs'][-1]['text']
    e.family_action(g.id, 'diplomacy', {'target_id': 'puti', 'status': 'vassal'})
    assert e._load(g.id).sect_relations[key]['overlord'] == expected


@pytest.mark.parametrize('allied, sold_out', [(False, True), (False, False), (True, False)])
def test_depot_shipments_follow_delivery_not_market_budget(api, allied, sold_out):
    e, post = api
    g, w = setup_war(e)
    side = 'attacker'
    row = w['logistics']['sides'][side]
    market = g.economy_v2['markets'][row['world'] + ':' + row['location']]
    if allied:
        e._add_war_participant(g, w, side, 'puti', 'tianjian')
    item = 'econ_human_3_energy' if allied else 'econ_human_4_healing'
    row['items'].update(supply.order_plan(g, w, side, market))
    row['items'][item] -= 1
    depot.ensure(g, g.sects['tianjian'])['stock']['item:' + item] = 12
    funds = requirements.energy(g, w, side) * 4
    if sold_out:
        for product in market['commodities'].values():
            product['stock'] = 0
    if allied:
        funds = supply.procurement_budget(g, w, side) - int(supply.price(g, row, item))
    transfer_value(g, 'background:human', logistics.wallet(w, side), funds, '军费')
    e.store.save(g)
    before = snapshot(e, g.id)
    view = e.get_game(g.id)['war_system']['wars'][0]
    assert e.store._path(g.id).read_bytes() == before
    assert next(q for q in view['supply_actions'] if q['action'] == 'resupply')['allowed']
    route = view['supplies'][side]
    assert route['distance'] == logistics.front(g, e.maps, w, side)[2]
    if allied:
        assert route['base'] != route['stock_base'] and route['distance'] != row['distance']
    assert view['supplies']['defender']['stock_base'] is None
    post(g.id, 'war-action', war_id=w['id'], action='resupply')
    saved = e.store.load(g.id)
    after = saved.wars[0]['logistics']['sides'][side]
    assert after['location'] == row['location'] and after['distance'] == route['distance']
    sent = 12 - depot.find(saved, saved.sects['tianjian'])['stock']['item:' + item]
    assert sent == (1 if allied else 2)
    assert after['items'][item] == row['items'][item] + 1
    assert after['contributions']['tianjian'] == sent * supply.price(g, row, item)
    post(g.id, 'war-action', war_id=w['id'], action='resupply', status=400)


def test_early_peace_only_and_postwar_death(api):
    e, post = api
    g, w = setup_war(e)
    e.store.save(g)
    view = e.get_game(g.id)['war_system']['wars'][0]
    assert view['can_negotiate'] and view['white_peace_only']
    post(g.id, 'war-peace', war_id=w['id'], term='stones', status=400)
    post(g.id, 'war-peace', war_id=w['id'], term='white_peace')
    saved = e._load(g.id)
    npc = e._find_npc(saved, w['roster']['defender'][0])
    npc.alive, npc.death_reason = False, '寿元耗尽'
    e.store.save(saved)
    view = e.get_game(g.id)['war_system']['wars'][0]
    row = next(r for r in view['roster']['defender'] if r['id'] == npc.id)
    assert row['alive'] and not row['war_death'] and not view['can_negotiate']


def test_battle_death_and_execution_are_distinct(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=100., preliminary_resolved=True)
    rng = Mock(random=lambda: 0., choices=lambda rows, **kwargs: rows[:1])
    fallen, victim = e._available_warriors(g, w, 'defender')[:2]
    e._resolve_abstract_defeat(g, w, 'defender', rng)
    assert not fallen.alive
    e.store.save(g)
    post(g.id, 'war-peace', war_id=w['id'], term='execute', target_id=victim.id)
    saved = e._load(g.id)
    roster = e._public_war_system(saved)['wars'][0]['roster']['defender']
    assert {n['id']: n['war_death'] for n in roster if not n['alive']} == {
        fallen.id: 'battle', victim.id: 'execution'}
    saved.wars[0].pop('roster_deaths')
    legacy = e._public_war_system(saved)['wars'][0]['roster']['defender']
    assert not any(n['war_death'] for n in legacy)


def test_weighted_stock_reallocation_and_explicit_cap(api):
    e, _ = api
    g, war = setup_war(e)
    item = 'econ_human_4_healing'
    side = 'attacker'
    row = war['logistics']['sides'][side]
    market = g.economy_v2['markets'][row['world'] + ':' + row['location']]
    row['items'].update(supply.order_plan(g, war, side, market))
    row['items'][item] -= 3
    first = supply.DepotOffer({'stock': {'item:' + item: 10}}, loss=.7, weight=1)
    second = supply.DepotOffer({'stock': {'item:' + item: 1}}, loss=.02, weight=4)
    supply.plan_shipments(g, war, side, [first, second])
    # Second is owed most of the order but has one piece. The first must cover two,
    # with loss rounded once on six shipped pieces rather than two separate trips.
    assert first.shipments == {item: 6} and second.shipments == {item: 1}
    assert first.stock['stock']['item:' + item] == 10
    unit = supply.price(g, row, item)
    assert supply.depot_plan(g, war, side, first.stock, unit, .7) == {}
    assert supply.depot_plan(g, war, side, first.stock, 2 * unit, .7) == {item: 2}
