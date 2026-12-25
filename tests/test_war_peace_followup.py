"""Settlement invariants checked through HTTP, reloads and isolated debug commands."""
import pytest

from cultivation_life.content_registry import FACTION_REWARDS, WORLD_SYSTEMS
from cultivation_life.debug.runtime import Runtime
from cultivation_life.system.economy import depot
from cultivation_life.system.economy.ledger import balance, transfer_value
from test_other_systems_audit_fixes import ROOT, api, snapshot
from test_war_settlement_regressions import setup_war


@pytest.fixture(autouse=True)
def no_vote(monkeypatch):
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)


@pytest.mark.parametrize('score,term', [(100, 'annex'), (70, 'dissolve')])
def test_defeat_resets_sect_membership(api, score, term):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=3, war_score=-float(score), preliminary_resolved=True)
    g.player.faction_contribution = 243
    g.player.faction_join_age = g.player.age - 15
    g.player.faction_reward_preference = next(iter(FACTION_REWARDS))
    org = g.sects['wanmo']
    g.player.location_id = org.location_id
    item = next(k for k, v in depot.catalog(org.world).items() if v['kind'] == 'item' and v['tier'] == 1)
    depot.ensure(g, org)['stock'][item] = 3
    for n in e._available_warriors(g, w, 'defender'):
        n.combat_factor = 1000.
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='retreat')
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    saved = e._load(g.id)
    player = saved.player
    assert saved.wars[0]['peace_term'] == term
    assert player.faction_contribution == 0 and player.faction_reward_preference is None
    if term == 'annex':
        assert player.faction_id == org.id and player.faction_join_age == player.age
        stock = depot.find(saved, saved.sects[org.id])
        before = e.store._path(g.id).read_bytes()
        with pytest.raises(ValueError, match='宗门贡献不足'):
            e.fleet_action(g.id, dict(action='depot_request', owner_id=org.id, item=item,
                                      quantity=1, revision=stock['revision']))
        assert e.store._path(g.id).read_bytes() == before
    else:
        assert player.faction_id is None and player.faction_join_age is None
        assert player.allegiance_race == (player.lineage_race or player.race)


def test_concession_rejects_non_opponents(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=80., preliminary_resolved=True)
    e.store.save(g)
    before = snapshot(e, g.id)
    for invalid in ('puti', 'tianjian'):
        result = post(g.id, 'war-peace', status=400, war_id=w['id'], term='stones',
                      target_power_id=invalid, concede=True)
        assert '对方参战阵营' in result['error']
        assert e.store._path(g.id).read_bytes() == before


def test_supply_budget_requoted_before_any_payment(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=-45., preliminary_resolved=True)
    w['escaped']['attacker'] = list(w['roster']['attacker'])
    source, dest = 'organization:sect:tianjian', 'organization:sect:wanmo'
    transfer_value(g, 'background:human', source, 4, '战败方余款')
    e.store.save(g)
    response = post(g.id, 'war-action', war_id=w['id'], action='retreat')
    goods, cash = response['war_system']['wars'][0]['peace_offer']['demands']
    assert '预计采购 0 灵石' in goods['label'] and '预计实付 4）' in cash['label']
    g = e.store.load(g.id)
    transfer_value(g, 'background:human', source, 86, '府库增加')
    e.store.save(g)
    before = e.store._path(g.id).read_bytes()
    goods, cash = e.get_game(g.id)['war_system']['wars'][0]['peace_offer']['demands']
    assert '预计采购 62 灵石' in goods['label'] and '预计实付 28）' in cash['label']
    assert e.store._path(g.id).read_bytes() == before
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    updated = e.store.load(g.id)
    assert updated.wars[0]['status'] == 'peace_ready'
    assert updated.wars[0]['peace_offer']['revision'] == 1
    assert updated.economy_v2 == g.economy_v2
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace', offer_revision=1)
    saved = e.store.load(g.id)
    assert balance(saved, source) == 0 and balance(saved, dest) == 28


def test_full_receiver_depot_leaves_cash_for_tribute(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=-45., preliminary_resolved=True)
    w['escaped']['attacker'] = list(w['roster']['attacker'])
    source, dest = 'organization:sect:tianjian', 'organization:sect:wanmo'
    transfer_value(g, 'background:human', source, 90, '战败方余款')
    row = depot.ensure(g, g.sects['wanmo'])
    row['stock']['item:qi_gathering_bead'] = 10000 - depot.occupied(row)
    e.store.save(g)
    response = post(g.id, 'war-action', war_id=w['id'], action='retreat')
    goods, cash = response['war_system']['wars'][0]['peace_offer']['demands']
    assert '预计采购 0 灵石' in goods['label'] and '预计实付 90）' in cash['label']
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    saved = e.store.load(g.id)
    assert balance(saved, source) == 0 and balance(saved, dest) == 90
    assert '无可交付物资' in saved.wars[0]['logs'][-1]['text']


def test_debug_vanguard_implicit_and_explicit_tokens(api, tmp_path):
    e, _ = api
    g, w = setup_war(e)
    e.store.save(g)
    source = e.store._path(g.id).read_bytes()
    debug = Runtime(ROOT, tmp_path / 'debug', e.store)
    sid = debug.start(g.id)['session_id']

    def draw():
        revision = debug.load(sid)['current']['game']['updated_at']
        debug.execute(f"war action {w['id']} {revision} conquest", session_id=sid)
        return debug.load(sid)['current']['game']['pending_event']

    def fight(event, key):
        debug.execute('event choose', session_id=sid, request_key=key, expected_revision=debug.load(sid)['revision'],
                      arguments=dict(choice_id='fight', event_id=event['id'], vanguard_id=event['vanguard_id']))

    old = draw()
    debug.execute('event choose delay', session_id=sid)
    new = draw()
    assert old['vanguard_id'] != new['vanguard_id']
    before = debug.load(sid)['current']
    with pytest.raises(RuntimeError) as exc:
        debug.execute(f"event choose fight {new['id']}", session_id=sid)
    assert '先锋对阵已变化' in str(exc.value.__cause__)
    assert debug.load(sid)['current'] == before
    with pytest.raises(RuntimeError) as exc:
        fight(old, 'stale')
    assert '先锋对阵已变化' in str(exc.value.__cause__)
    assert debug.load(sid)['current'] == before
    fight(new, 'current')
    assert not debug.load(sid)['current']['game']['pending_event']
    assert e.store._path(g.id).read_bytes() == source
