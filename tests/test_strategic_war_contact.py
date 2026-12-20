"""Settlement requires an actual clash and real carrier, including after a reload."""
import random
import pytest

from test_strategic_dispatch import engine, reserve_game
from test_war_negotiation_fixes import deploy
from test_strategic_war import scenario
from cultivation_life.engine.composition.strategic_war import bind
from cultivation_life.system.economy import depot
from cultivation_life.system.economy.enterprise_acquisition import acquire
from cultivation_life.system.strategic_war import lifecycle, dispatch, peace
from cultivation_life.system.strategic_war.materialization import materialize
from cultivation_life.system.war import logistics


def stationed(e, g, c):
    deploy(e, g, c)
    for cargo in c['cargo_journeys'].values():
        cargo.update(phase='stationed', remaining=0)


@pytest.mark.parametrize('reason', ['escaped', 'prison', 'hold'])
def test_empty_or_standing_front_cannot_claim_cash_or_assets(engine, reason):
    g, row = scenario(engine)
    deps = bind(engine)
    loser = materialize(deps, g, row['world'], row['defender'], random.Random(18))
    lifecycle.commit(deps, g, row, g.sects['taixuan'])
    lifecycle.commit(deps, g, row, loser)
    lifecycle._launch(deps, g, row)
    c = next(w for w in g.wars if w['id'] == row['campaigns'][0])
    stationed(engine, g, c)
    account = depot.treasury(g, loser)
    g.intrigue_state['factions'][account.removeprefix('organization:')]['resources'] = 10**9
    estate = acquire(g, engine.maps, loser.world, loser.location_id, 'farm', 'sect', loser.id, account, 8)
    if reason == 'escaped':
        c['escaped']['defender'] = list(c['roster']['defender'])
    elif reason == 'prison':
        for npc in c['roster']['defender']:
            g.intrigue_state.setdefault('npc_prisons', {})[npc] = dict(years_remaining=10)
    else:
        c['stances'] = dict(attacker='hold', defender='hold')
    deps.advance_campaigns(g, random.Random(919), [c])
    assert c['battles'] == 0
    if reason == 'hold':
        assert c['status'] == 'active'
        assert dispatch.recall(g, c, loser)
    lifecycle.receipt(g, row, c)
    assert row['score'] == 100
    for term in ('reparations', 'heavy_reparations', 'economic_rights'):
        with pytest.raises(ValueError):
            peace.package(deps, g, row, 'attacker', term)
    assert estate['owner_id'] == loser.id


def test_recalled_reserve_cannot_inherit_sole_winner_rights(engine):
    g, row, c, org = reserve_game(engine)
    deps = bind(engine)
    stationed(engine, g, c)
    deps.advance_campaigns(g, random.Random(23), [c])
    assert c['battles'] == 1 and c['status'] == 'active'
    dispatch.send(deps, g, row, c, org)
    assert not dispatch.recall(g, c, org)
    g.player.age += 1
    lifecycle._journey(deps, g, c)
    reserve = c['reinforcements'][-1]
    assert reserve['refunded'] and not reserve['delivered']
    c.update(status='peace_ready', winner='attacker')
    lifecycle.receipt(g, row, c)
    lead = g.sects[c['attacker_id']]
    assert peace.coalition_organizations(g, row, c, 'attacker') == [lead]
    for n in deps.members(g, lead):
        n.alive = False
    assert engine._check_sect_extinction(g, lead)
    engine.store.save(g)
    saved = engine._load(g.id)
    updated = next(w for w in saved.strategic_war_state['wars'] if w['id'] == row['id'])
    with pytest.raises(ValueError):
        peace.quote(deps, saved, updated, 'attacker', 'reparations')


def test_last_outbound_reserve_cannot_transport_field_stock(engine):
    g, row, c, org = reserve_game(engine)
    deps = bind(engine)
    stationed(engine, g, c)
    state = c['logistics']['sides']['attacker']
    item = next(iter(g.economy_v2['markets'][f"spirit:{state['location']}"]['commodities']))
    state['items'] = {item: 3}
    dispatch.send(deps, g, row, c, org)
    before = dict(depot.ensure(g, org)['stock'])
    assert not dispatch.recall(g, c, g.sects[c['attacker_id']])
    assert dispatch.recall(g, c, org)
    lifecycle.receipt(g, row, c)
    for _ in range(3000):
        g.player.age += 1
        if lifecycle._journey(deps, g, c):
            break
    assert c['reinforcements'][-1]['refunded']
    logistics.refund(g, c)
    assert depot.ensure(g, org)['stock'] == before
    assert state['items'][item] == 3 and state['location'] == c['location_id']


def test_lost_person_still_at_front_never_shown_as_home(engine):
    g, row, c, org = reserve_game(engine)
    deps = bind(engine)
    dispatch.send(deps, g, row, c, org)
    team = [j for j in c['journeys']['attacker'] if c['roster_owner'][j['person_id']] == org.id]
    for _ in range(1000):
        g.player.age += 1
        lifecycle._journey(deps, g, c)
        if all(j['phase'] == 'stationed' for j in team):
            break
    assert team and all(j['phase'] == 'stationed' and j['origin'] != c['location_id'] for j in team)
    for j in team:
        g.intrigue_state.setdefault('npc_prisons', {})[j['person_id']] = dict(years_remaining=1)
    g.player.age += 1
    lifecycle._journey(deps, g, c)
    for j in team:
        del g.intrigue_state['npc_prisons'][j['person_id']]
    g.player.age += 1
    lifecycle._journey(deps, g, c)
    assert all(j['phase'] == 'lost' and deps.find_person(g, j['person_id']).location_id == c['location_id']
               for j in team)
    engine.store.save(g)
    campaigns = engine.get_game(g.id)['war_system']['strategic']['wars'][0]['campaigns']
    child = next(r for r in campaigns if r['id'] == c['id'])
    view = next(o for o in child['coalitions']['attacker'] if o['id'] == org.id)
    assert view['phase'] == 'lost' and view['count'] == 0
