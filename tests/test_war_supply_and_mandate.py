"""Persisted campaign transport, ordinary supplies and legacy treaty commands."""
from collections import Counter
import random
from unittest.mock import patch

import pytest

from test_strategic_dispatch import command, reserve_game
from test_strategic_war import legacy_case, snapshot
from test_strategic_war_contact import stationed
from test_war_settlement_regressions import api, setup_war
from cultivation_life.content_registry import ITEM_CATALOG
from cultivation_life.engine.composition.strategic_war import bind
from cultivation_life.system.economy import depot
from cultivation_life.system.economy.ledger import balance, transfer_value
from cultivation_life.system.economy.state import ensure_regional_market
from cultivation_life.system.faction_geography import war_site
from cultivation_life.system.strategic_war import dispatch, lifecycle
from cultivation_life.system.war import logistics, requirements, supply


@pytest.mark.parametrize('elapsed', [0, 2])
def test_midmarch_recall_separates_goods_and_cash_until_home(api, elapsed):
    e, post = api
    g, row, c, reserve = reserve_game(e, funding=5000000)
    side = 'attacker'
    lead = g.sects[c['attacker_id']]
    assert lead.id == 'taixuan'
    wallet = logistics.wallet(c, side)
    treasury = depot.treasury(g, lead)
    contents = dict(c['logistics']['sides'][side]['items'])
    cash = balance(g, wallet)
    assert cash and contents
    cost = dispatch.plan(bind(e), g, row, c, reserve)[-1]
    e.store.save(g)
    post(g.id, 'strategic-war', **command(row, c, reserve, cost))

    def reload():
        saved = e._load(g.id)
        child = next(w for w in saved.wars if w['id'] == c['id'])
        return saved, saved.strategic_war_state['wars'][0], child

    g, row, c = reload()
    for _ in range(elapsed):
        g.player.age += 1
        lifecycle._journey(bind(e), g, c)
    stock = depot.ensure(g, g.sects[lead.id])
    stock['stock']['item:spirit_star_marrow'] = 10000 - depot.occupied(stock)
    opening = balance(g, treasury)
    e.store.save(g)
    post(g.id, 'strategic-war', action='withdraw', war_id=row['id'], campaign_id=c['id'],
         org_id=lead.id, org_kind=lead.kind, expected_revision=row['revision'],
         command_seq=2, command_id='recall-lead')
    g, row, c = reload()
    assert balance(g, wallet) == 0 and balance(g, wallet + ':recall') == cash
    cargo = c['cargo_journeys'][side]
    front = c['logistics']['sides'][side]
    assert not front['items'] and cargo['recalled_items'] == contents
    assert cargo['remaining'] == elapsed
    with patch.object(dispatch, 'auto_dispatch'):
        if elapsed:
            g.player.age += 1
            lifecycle.advance(bind(e), g, random.Random(641))
            assert balance(g, treasury) == opening
        g.player.age += 1
        lifecycle.advance(bind(e), g, random.Random(641))
    assert cargo['phase'] == 'home' and cargo['recalled_items'] == contents
    assert balance(g, treasury) == opening + cash and not balance(g, wallet + ':recall')
    assert front['location'] == cargo['origin'] != c['location_id']
    assert c['campaign_phase'] == 'marching' and not c['reinforcements'][-1]['delivered']
    e.store.save(g)
    g, row, c = reload()
    stock = depot.ensure(g, g.sects[lead.id])
    stock['stock']['item:spirit_star_marrow'] -= 100
    before = Counter(stock['stock'])
    for _ in range(2):
        g.player.age += 1
        lifecycle._journey(bind(e), g, c)
    assert Counter(stock['stock']) - before == {'item:'+k: n for k, n in contents.items() if n}
    assert balance(g, treasury) == opening + cash
    assert not any(c['cargo_journeys'][side]['recalled_items'].values())
    r = c['reinforcements'][-1]
    front = c['logistics']['sides'][side]
    with patch.object(dispatch, 'auto_dispatch'):
        for _ in range(r['cargo']['remaining']):
            assert c['campaign_phase'] == 'marching' and not r['delivered']
            assert front['location'] != c['location_id'] and not balance(g, wallet)
            g.player.age += 1
            lifecycle.advance(bind(e), g, random.Random(641))
    assert g.player.age == r['cargo']['departed_age'] + r['cargo']['years']
    assert c['campaign_phase'] == 'engaged' and front['location'] == c['location_id']
    assert not front['items'] and r['delivered'] and balance(g, wallet) == cost
    assert Counter(stock['stock']) - before == {'item:'+k: n for k, n in contents.items() if n}
    lifecycle.withdraw(g, c)
    for _ in range(1000):
        g.player.age += 1
        if lifecycle._journey(bind(e), g, c):
            break
    logistics.refund(g, c)
    assert balance(g, treasury) == opening + cash
    assert balance(g, wallet) == 0


def test_dispatch_cannot_extend_expiring_mandate(api):
    e, post = api
    g, row, c, org = reserve_game(e)
    deadline = row['deadline_age']
    g.player.age = row['last_age'] = deadline - 1
    row['commanders']['attacker']['expires'] = deadline + 100
    stationed(e, g, c)
    c['next_battle_age'] = deadline
    cost = dispatch.plan(bind(e), g, row, c, org)[-1]
    e.store.save(g)
    post(g.id, 'strategic-war', **command(row, c, org, cost))
    g = e._load(g.id)
    row = g.strategic_war_state['wars'][0]
    c = next(w for w in g.wars if w['id'] == c['id'])
    assert row['deadline_age'] == deadline
    g.player.age += 1
    with patch.object(dispatch, 'auto_dispatch') as automatic:
        lifecycle.advance(bind(e), g, random.Random(643))
    automatic.assert_not_called()
    assert row['status'] in {'settling', 'ended'} and c['battles'] == 0
    assert c['reinforcements'][-1]['refunded']


def test_earlier_reserve_delivery_stays_at_front_when_lead_turns_back(api):
    e, _ = api
    g, row, c, reserve = reserve_game(e, funding=5000000)
    deps = bind(e)
    side = 'attacker'
    lead = g.sects[c['attacker_id']]
    wallet = logistics.wallet(c, side)
    cash = balance(g, wallet)
    lead_before = balance(g, depot.treasury(g, lead))
    ally_before = balance(g, depot.treasury(g, reserve))
    paid = dispatch.send(deps, g, row, c, reserve)
    r = c['reinforcements'][-1]
    for _ in range(r['cargo']['years']):
        g.player.age += 1
        lifecycle._journey(deps, g, c)
    assert r['delivered'] and c['cargo_journeys'][side]['phase'] == 'outbound'
    assert not dispatch.recall(g, c, lead)
    assert balance(g, wallet) == paid and balance(g, wallet + ':recall') == cash
    g.player.age += 1
    lifecycle.advance(deps, g, random.Random(641))
    front = c['logistics']['sides'][side]
    assert c['campaign_phase'] == 'engaged' and front['location'] == c['location_id']
    assert not front['items'] and balance(g, wallet) == paid
    assert balance(g, depot.treasury(g, lead)) == lead_before
    lifecycle.withdraw(g, c)
    for _ in range(1000):
        g.player.age += 1
        if lifecycle._journey(deps, g, c):
            break
    assert r['cargo']['phase'] == c['cargo_journeys'][side]['phase'] == 'home'
    logistics.refund(g, c)
    assert balance(g, depot.treasury(g, lead)) == lead_before + cash
    assert balance(g, depot.treasury(g, reserve)) == ally_before
    assert balance(g, wallet) == balance(g, wallet + ':recall') == 0


def test_shared_items_cannot_prepay_two_realm_groups(api):
    e, _ = api
    g, w = setup_war(e)
    side = 'attacker'
    book = w['logistics']['sides'][side]
    market = g.economy_v2['markets']['human:'+book['location']]
    people = e._available_warriors(g, w, side)
    w['escaped'][side].extend(n.id for n in people[2:])
    people[0].realm_index, people[1].realm_index = 1, 2
    requirements.refresh(g, w, side)
    book['items'].clear()
    for category in requirements.SHARES:
        high = requirements.suitable(market, category+':2')
        shared = next(i for i in requirements.suitable(market, category+':1') if i in high)
        book['items'][shared] = 1
    transfer_value(g, 'background:human', logistics.wallet(w, side), 100000, '预拨军需')
    e.store.save(g)
    public = e.get_game(g.id)['war_system']['wars'][0]
    assert public['supplies'][side]['turns'] < 1
    assert next(a for a in public['supply_actions'] if a['action']=='resupply')['allowed']
    assert supply.order_plan(g, w, side, market)
    assert supply.consume_battle(g, w, side) == 0
    # The higher group prepaid its next battle. The next pieces go to the lower group.
    for key in book['items']:
        book['items'][key] = 1
    assert supply.turns(g, w, side) >= 4
    for _ in range(4):
        assert supply.consume_battle(g, w, side) == 1


def test_scout_quote_after_first_battle_losses(api):
    e, post = api
    g, w = setup_war(e)
    account = logistics.wallet(w, 'attacker')
    transfer_value(g, 'background:human', account, 100000, '预拨军需')
    e.store.save(g)
    public = post(g.id, 'war-action', war_id=w['id'], expected_battles=w['battles'], action='round')['war_system']['wars'][0]
    saved = e._load(g.id)
    current = requirements.refresh(saved, saved.wars[0], 'attacker', persist=False)
    assert sum(current.values()) < len(w['roster']['attacker'])
    assert public['supplies']['attacker']['realm_groups'] == {str(k):n for k,n in current.items()}
    quote = next(a for a in public['supply_actions'] if a['action']=='scout')
    before = balance(saved, account)
    post(g.id, 'war-action', war_id=w['id'], action='scout')
    assert f"灵石 {before-balance(e.store.load(g.id), account)}；" in quote['description']


@pytest.mark.parametrize('materials_only', [True, False])
def test_supplies_pays_only_pills_and_equipment(api, materials_only):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=55.)
    location = war_site(e.maps, w)['id']
    ensure_regional_market(g, e.maps, 'human', location)
    goods = g.economy_v2['markets']['human:'+location]['commodities']
    if materials_only:
        for k, r in goods.items():
            if supply.category(k) != 'material':
                r['stock'] = 0
        assert any(r['stock'] >= 1 for r in goods.values())
    transfer_value(g, 'background:human', 'organization:sect:wanmo', 1000000, '赔付预算')
    e.store.save(g)
    before = Counter({i.id:i.quantity for i in g.player.inventory})
    with patch.object(e, '_vote_probability', return_value=1.):
        post(g.id, 'war-peace', term='supplies', war_id=w['id'])
    saved = e._load(g.id)
    assert saved.wars[0]['status'] == 'ended'
    received = Counter({i.id:i.quantity for i in saved.player.inventory}) - before
    if materials_only:
        assert not received and '无可交付物资' in saved.wars[0]['logs'][-1]['text']
    else:
        assert 1 <= sum(received.values()) <= 3
        assert all({'pill','equipment','artifact','weapon'}.intersection(ITEM_CATALOG[k].tags) for k in received)


def test_only_council_may_settle_legacy_war(api):
    e, post = api
    g, c, victim = legacy_case(e)
    c['controller'] = 'player'
    e.store.save(g)
    before = snapshot(e, g.id)
    for route, args in [('war-action', dict(action='accept_ai_peace')), ('war-peace', dict(term='white_peace'))]:
        result = post(g.id, route, status=400, war_id=c['id'], **args)
        assert '旧族战' in result['error']
        assert e.store._path(g.id).read_bytes() == before
    assert e._find_npc(e._load(g.id), victim).alive


def test_legacy_vote_requires_fresh_execution_target(api):
    e, post = api
    g, c, victim = legacy_case(e)
    e._find_npc(g, victim).alive = False
    e.store.save(g)
    args = dict(action='settle_legacy', legacy_id=c['id'], expected_battles=3, expected_status='peace_ready')
    with patch.object(e, '_vote_probability', return_value=1.) as vote:
        shown = post(g.id, 'strategic-war', command_id='review', command_seq=1, **args)
        vote.assert_not_called()
    current = shown['war_system']['strategic']['legacy_wars'][0]
    saved = e._load(g.id)
    updated = saved.wars[0]['peace_offer']
    assert current['allowed'] and current['offer_revision'] == updated['revision'] == 1
    new_id = updated['demands'][0]['target_id']
    replacement = e._find_npc(saved, new_id)
    assert replacement.alive and new_id != victim and replacement.name in current['terms'][0]
    before = snapshot(e, g.id)
    post(g.id, 'strategic-war', status=400, command_id='stale', command_seq=2, offer_revision=0, **args)
    assert e.store._path(g.id).read_bytes() == before
    with patch.object(e, '_vote_probability', return_value=1.):
        post(g.id, 'strategic-war', command_id='confirm', command_seq=2, offer_revision=1, **args)
    saved = e._load(g.id)
    assert saved.wars[0]['status'] == 'ended' and not e._find_npc(saved, new_id).alive
    assert saved.race_relations['human|woodborn']['adopted_world'] == 'spirit'
