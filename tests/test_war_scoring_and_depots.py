"""HTTP regressions for family identity, signed scores and actual four-round shortages."""

import pytest

from cultivation_life.content_registry import WORLD_SYSTEMS
from cultivation_life.system.economy import depot
from cultivation_life.system.war import logistics, supply
from test_other_systems_audit_fixes import api, snapshot
from test_war_settlement_regressions import setup_war


@pytest.fixture(autouse=True)
def no_vote(monkeypatch):
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)


def family_game(e):
    g = e._load(e.create_game('战后族籍', 'none', 'dao', 9910, preset_id='nascent')['id'])
    g.pending_event = None
    g.player.faction_id = 'tianjian'
    g.player.faction_join_age = g.player.age - 10
    g.player.offspring = [dict(id='family_heir', name='沈宁', realm_index=1, layer=1,
                               age=20, lifespan=110, world=g.player.world, alive=True,
                               spirit_root='supreme_wood', path='dao', gender='male',
                               cultivation_started=True, location_id=g.player.location_id)]
    e.store.save(g)
    e.create_family(g.id, '沈氏')
    return e._load(g.id)


def defensive_war(e, score):
    g = e._load(e.create_game('守方战分', 'none', 'dao', 9910, preset_id='nascent')['id'])
    g.player.faction_id = 'tianjian'
    g.pending_event = None
    relation = e._war_relation(g, 'sect', 'wanmo', 'tianjian')
    e._set_diplomatic_relation(g, relation, 'war', 'wanmo', 'tianjian', 'sect', -75)
    w = g.wars[0]
    w.update(battles=2, preliminary_resolved=True, war_score=score)
    return g, w


def test_family_annexation_does_not_occupy_sect_slot(api):
    e, post = api
    g = family_game(e)
    e.family_action(g.id, 'diplomacy', {'target_id': 'tianjian', 'status': 'war'})
    g = e._load(g.id)
    w = g.wars[-1]
    w.update(battles=2, war_score=100., preliminary_resolved=True)
    for npc in e._available_warriors(g, w, 'attacker'):
        npc.combat_factor = 10000000.
    e.store.save(g)
    post(g.id, 'war-peace', war_id=w['id'], term='annex', target_power_id='tianjian')
    saved = e._load(g.id)
    assert saved.sects['tianjian'].extinct and not saved.family.extinct
    assert saved.player.faction_id is None and saved.player.faction_join_age is None
    assert e.get_game(g.id)['faction']['can_found']
    post(g.id, 'create-faction', name='战后新宗')
    new = e._load(g.id)
    assert new.sects[new.player.faction_id].name == '战后新宗' and new.family.id == g.family.id


def test_execution_syncs_family_and_descendant_records(api):
    e, post = api
    g = family_game(e)
    e.family_action(g.id, 'diplomacy', {'target_id': 'wanmo', 'status': 'war'})
    g = e._load(g.id)
    w = g.wars[-1]
    w.update(battles=2, war_score=-30., preliminary_resolved=True)
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='retreat')
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    saved = e._load(g.id)
    heir, = saved.player.offspring
    person, = saved.family.npcs
    assert person.id == heir['id'] and not person.alive and not heir['alive']
    assert heir['death_reason'] == person.death_reason == '战败和约指定处死'
    family = e.get_game(g.id)['family']
    assert all(not family[key][0]['alive'] for key in ('offspring', 'roster'))


@pytest.mark.parametrize('side,score,budget', [
    ('attacker', 90, 20), ('attacker', 0, 20), ('attacker', -90, 90),
    ('defender', -90, 20), ('defender', 45, 45), ('defender', 10, 20)])
def test_retreat_keeps_only_opposing_advantage(api, side, score, budget):
    e, post = api
    g, w = setup_war(e) if side == 'attacker' else defensive_war(e, score)
    w['war_score'] = score
    e.store.save(g)
    view = e.get_game(g.id)['war_system']['wars'][0]
    assert view['retreat_budget'] == budget
    assert view['display_score'] == (score if side == 'attacker' else -score)
    post(g.id, 'war-action', war_id=w['id'], action='retreat')
    saved = e.store.load(g.id).wars[0]
    assert saved['peace_offer']['budget'] == budget
    assert saved['war_score'] == (-budget if side == 'attacker' else budget)


@pytest.mark.parametrize('item,held', [('qi_gathering_bead', 0), ('econ_human_2_energy', 5)])
def test_unneeded_stock_is_not_levied(api, item, held):
    e, post = api
    g, w = setup_war(e)
    entity = g.sects['tianjian']
    depot.ensure(g, entity)['stock']['item:' + item] = 12
    row = w['logistics']['sides']['attacker']
    if held:
        row['items'][item] = held
    e.store.save(g)
    before = snapshot(e, g.id)
    view = e.get_game(g.id)['war_system']['wars'][0]
    assert not next(q for q in view['supply_actions'] if q['action'] == 'resupply')['allowed']
    post(g.id, 'war-action', status=400, war_id=w['id'], action='resupply')
    assert e.store._path(g.id).read_bytes() == before
    assert logistics.replenish(g, e.maps, w, 'attacker') == 0
    assert depot.find(g, entity)['stock']['item:' + item] == 12


@pytest.mark.parametrize('cover_lower_rank,delivered', [(True, 1), (False, 2)])
def test_depot_ships_only_the_missing_quantity_after_loss(api, cover_lower_rank, delivered):
    e, post = api
    g, w = setup_war(e)
    item = 'econ_human_4_healing'
    row = w['logistics']['sides']['attacker']
    market = g.economy_v2['markets'][row['world'] + ':' + row['location']]
    orders = supply.order_plan(g, w, 'attacker', market)
    # Grade four medicine can also cover the grade three group's shortage.
    if cover_lower_rank:
        row['items'].update(orders)
    initial = orders[item] - 1
    row['items'][item] = initial
    depot.ensure(g, g.sects['tianjian'])['stock']['item:' + item] = 12
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='resupply')
    saved = e.store.load(g.id)
    row = saved.wars[0]['logistics']['sides']['attacker']
    assert row['items'][item] == initial + delivered
    sent = 12 - depot.find(saved, saved.sects['tianjian'])['stock']['item:' + item]
    loss = supply.shipping_loss(row, row['distance'])
    assert sent - round(sent * loss) == delivered
    assert sent - 1 - round((sent - 1) * loss) < delivered
    assert 0 < sent < 12
