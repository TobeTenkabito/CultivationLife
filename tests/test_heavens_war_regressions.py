"""Exercise original charter commands and the regional year step using isolated saves."""

import pytest
from test_heavens_conquest import established, branch, start, tick, local, act, end, conquest, base
from cultivation_life.system.war import requirements, logistics
from cultivation_life.system.economy.ledger import transfer_value, balance
from cultivation_life.world_state import race_pair


def arrived(bundle):
    start(bundle)
    g, r = tick(bundle, lambda g, r: conquest.current(g, r)['campaign_phase'] == 'engaged', 120)
    w = conquest.current(g, r)
    assert w['battles'] == 0 and w['campaign_phase'] == 'engaged'
    assert len(w['roster']['defender']) == 1
    return g, r, w


def test_no_empty_defense_conquest(branch):
    g, r, w = arrived(branch)
    guard = w['roster']['defender'][0]
    person = next(n for n in requirements.deployed_people(g, w, 'defender', arrived_only=True) if n.id == guard)
    person.alive = False
    person.death_reason = '寿终'
    assert not requirements.deployed_people(g, w, 'defender', arrived_only=True)
    branch[0].store.save(g)
    g, r = tick(branch, years=15)
    w = conquest.current(g, r)
    assert w['battles'] == 0 and w['war_score'] < 55
    with pytest.raises(ValueError, match='赢得会战'):
        act(branch, 'outpost_war_vassal')
    g, r = local(branch)
    status = g.sect_relations[race_pair(r['owner_id'], w['defender_id'])]['status']
    assert status != 'vassal' and w['frontier']['victory_battles'] == 0


def test_uninterrupted_occupation(branch):
    start(branch)
    g, r = tick(branch, lambda g, r: conquest.current(g, r)['frontier']['occupation'] == 3, 120)
    w = conquest.current(g, r)
    assert w['frontier']['occupation'] == 3
    wallet = logistics.wallet(w, 'attacker')
    amount = balance(g, wallet)
    transfer_value(g, wallet, 'background:demon', amount, '测试占领军断饷')
    branch[0].store.save(g)
    g, r = tick(branch, years=2)
    assert conquest.current(g, r)['frontier']['occupation'] == 0
    transfer_value(g, 'background:demon', wallet, amount, '测试恢复原军费')
    branch[0].store.save(g)
    g, r = tick(branch, years=2)
    assert not conquest.current(g, r)['frontier']['occupation_awarded']
    g, r = tick(branch, years=3)
    assert conquest.current(g, r)['frontier']['occupation_awarded']


def test_earlier_cargo_can_still_be_settled(branch):
    g, r, w = arrived(branch)
    held = w['logistics']['sides']['attacker']['items']
    assert sum(held.values()) > 0
    bidder = 'market:demon:red_marrow_city'
    act(branch, 'outpost_war_stop')
    g, r = local(branch)
    from cultivation_life.system.economy.state import ensure_regional_market

    for _ in range(180):
        g.player.age += 1
        ensure_regional_market(g, branch[0].maps, 'demon', 'red_marrow_city')
        original = balance(g, bidder)
        transfer_value(g, bidder, 'background:demon', original, '测试当年买家暂缺现款')
        base.year_step(branch[2], g)
        transfer_value(g, 'background:demon', bidder, original, '恢复市场原购买力')
        if conquest.current(g, r) is None:
            break
    assert conquest.current(g, r) is None
    old = conquest.wars(g, r)[0]
    assert conquest.stores.pending(old)
    assert balance(g, bidder) > 0
    other = next(
        s
        for s in g.sects.values()
        if s.world == 'demon' and s.kind == 'sect' and s.id != w['defender_id'] and s.npcs and not s.extinct
    )
    other.location_id = w['location_id']
    other.npcs[0].location_id = other.location_id
    worker = w['roster']['attacker'][0]
    branch[0].store.save(g)
    act(branch, 'outpost_war_start', dict(person_id=worker, rival_id=other.id))
    act(branch, 'outpost_war_stop')
    g, r = end(branch)
    assert len(conquest.wars(g, r)) == 2
    assert conquest.command_war(g, r)['id'] == old['id']
    with pytest.raises(ValueError, match='结清军需'):
        act(branch, 'outpost_withdraw')
    act(branch, 'outpost_war_settle')
    g, r = local(branch)
    assert not any(conquest.stores.pending(w) for w in conquest.wars(g, r))
    with pytest.raises(ValueError, match='待交割'):
        act(branch, 'outpost_war_settle')
    act(branch, 'outpost_withdraw')
    assert local(branch)[1]['status'] == 'withdrawing'
