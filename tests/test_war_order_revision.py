"""Real HTTP requests against isolated saves for ordinary war orders."""
import random
from unittest.mock import patch

import pytest

from cultivation_life.system.economy.ledger import balance, transfer_value
from cultivation_life.system.war import logistics
from test_other_systems_audit_fixes import api, snapshot
from test_war_settlement_regressions import setup_war


def test_old_orders_are_atomic_even_without_a_new_main_battle(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=45.)
    e._war_relation(g, 'sect', 'tianjian', 'puti').update(status='alliance', affinity=100.)
    transfer_value(g, 'background:human', logistics.wallet(w, 'attacker'), 100000, '前线军费')
    e.store.save(g)
    old = e.get_game(g.id)
    new = post(g.id, 'war-action', action='call_allies', ally_id='puti', war_id=w['id'],
               expected_revision=old['updated_at'])
    original = old['war_system']['wars'][0]
    current = new['war_system']['wars'][0]
    assert current['battles'] == original['battles']
    assert current['supply_actions'] != original['supply_actions']
    before = e.store._path(g.id).read_bytes()
    for revision in (None, '', 1, old['updated_at']):
        for action in ('round', 'participate_round', 'scout', 'forage', 'retreat'):
            result = post(g.id, 'war-action', status=400, war_id=w['id'], action=action,
                          expected_revision=revision, expected_battles=original['battles'])
            assert '战局已变化' in result['error']
        for concede in (False, True):
            result = post(g.id, 'war-peace', status=400, war_id=w['id'], term='stones',
                          concede=concede, expected_revision=revision)
            assert '战局已变化' in result['error']
    assert e.store._path(g.id).read_bytes() == before
    post(g.id, 'war-action', action='scout', war_id=w['id'], expected_revision=new['updated_at'])


def test_empty_roster_cannot_spend_or_gain_intelligence(api):
    e, post = api
    g, w = setup_war(e)
    transfer_value(g, 'background:human', logistics.wallet(w, 'attacker'), 100000, '前线军费')
    w['escaped']['attacker'] = list(w['roster']['attacker'])
    e.store.save(g)
    before = snapshot(e, g.id)
    for action in ('scout', 'forage'):
        error = post(g.id, 'war-action', status=400, war_id=w['id'], action=action)
        assert '在役修士' in error['error']
    assert e.store._path(g.id).read_bytes() == before
    logistics.begin_round(g, e.maps, w, random.Random(3))
    assert 'attacker:forage' not in w['logistics']['actions']


def test_resupply_needs_delivery_and_can_use_existing_cash(api):
    e, post = api
    g, w = setup_war(e)
    key = logistics.wallet(w, 'attacker')
    e.store.save(g)
    before = snapshot(e, g.id)
    error = post(g.id, 'war-action', status=400, war_id=w['id'], action='resupply')
    assert '补给机会保留' in error['error'] and before == e.store._path(g.id).read_bytes()

    g = e.store.load(g.id)
    transfer_value(g, 'background:human', key, 100000, '前线自购')
    e.store.save(g)
    before = snapshot(e, g.id)
    with patch.object(logistics, 'replenish', return_value=0) as blocked:
        post(g.id, 'war-action', status=400, war_id=w['id'], action='resupply')
        blocked.assert_called_once()
    assert before == e.store._path(g.id).read_bytes()
    post(g.id, 'war-action', war_id=w['id'], action='resupply')
    saved = e.store.load(g.id)
    book = saved.wars[0]['logistics']
    assert book['actions']['attacker:resupply'] == 0
    assert sum(book['sides']['attacker']['items'].values()) > 0 and balance(saved, key) < 100000
    assert '府库拨付折值 0' in saved.wars[0]['logs'][-1]['text']


@pytest.mark.parametrize('funds, paid', [(0, 0), (123, 123), (15000, 10000)])
def test_tribute_preview_and_actual_transfer(api, funds, paid):
    e, post = api
    g, w = setup_war(e)
    source, destination = 'organization:sect:tianjian', 'organization:sect:wanmo'
    if funds:
        transfer_value(g, 'background:human', source, funds, '府库')
    e.store.save(g)
    response = post(g.id, 'war-action', war_id=w['id'], action='retreat')
    war = response['war_system']['wars'][0]
    assert f'预计实付 {paid}）' in war['peace_offer']['demands'][0]['label']
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    saved = e.store.load(g.id)
    assert balance(saved, source) == funds - paid and balance(saved, destination) == paid
    message = saved.wars[0]['logs'][-1]['text']
    assert (f'上供灵石 {paid}' if paid else '未向万魔台支付灵石赔款（实付 0）') in message


def test_pending_legacy_tribute_is_read_only_and_reconfirmed(api):
    e, post = api
    g, w = setup_war(e)
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='retreat')
    g = e.store.load(g.id)
    g.wars[0]['peace_offer']['demands'][0]['label'] = '上供大量灵石'
    e.store.save(g)
    before = e.store._path(g.id).read_bytes()
    shown = e.get_game(g.id)['war_system']['wars'][0]
    assert '预计实付 0' in shown['peace_offer']['demands'][0]['label']
    assert e.store._path(g.id).read_bytes() == before
    updated = post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    offer = updated['war_system']['wars'][0]
    assert offer['status'] == 'peace_ready' and offer['peace_offer']['revision'] == 1
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace', offer_revision=1)
    assert e.store.load(g.id).wars[0]['status'] == 'ended'


def test_debug_commands_use_the_isolated_page_revision(api, tmp_path):
    from cultivation_life.debug.registry import CommandError
    from cultivation_life.debug.runtime import Runtime
    from test_other_systems_audit_fixes import ROOT

    e, _ = api
    g, w = setup_war(e)
    e.store.save(g)
    source = e.store._path(g.id).read_bytes()
    debug = Runtime(ROOT, tmp_path / 'debug', e.store)
    sid = debug.start(g.id)['session_id']
    revision = debug.load(sid)['current']['game']['updated_at']
    debug.execute(f"war action {w['id']} {revision} deploy_half", session_id=sid)
    before = debug.load(sid)['current']
    for order in (f"war action {w['id']} {revision} retreat", f"war peace {w['id']} {revision} white_peace"):
        with pytest.raises(RuntimeError) as exc:
            debug.execute(order, session_id=sid)
        assert '战局已变化' in str(exc.value.__cause__)
    with pytest.raises(CommandError, match='特质页面已过期'):
        debug.execute(f'trait config ward water {revision}', session_id=sid)
    with pytest.raises(RuntimeError) as exc:
        debug.execute(f"race council motion 1 {revision} invalid human rotate", session_id=sid)
    assert '本界本族议席' in str(exc.value.__cause__)
    assert debug.load(sid)['current'] == before
    assert e.store._path(g.id).read_bytes() == source
