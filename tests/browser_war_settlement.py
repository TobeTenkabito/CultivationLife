"""Reproduce invalid postwar states through the actual war panel on new saves."""

from pathlib import Path
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from cultivation_life import server
from cultivation_life.engine import GameEngine
from cultivation_life.content_registry import WORLD_SYSTEMS
from cultivation_life.system.war import logistics
from cultivation_life.system.territory import state as territory
from cultivation_life.system.economy.ledger import transfer_value, balance
from scripts.browser_navigation import navigation_locator, click_control
from test_war_settlement_regressions import setup_war
from test_strategic_war import legacy_case


def check(e, http, p):
    browser = p.chromium.launch(args=['--disable-gpu'])
    page = browser.new_context(viewport=dict(width=1440, height=960), reduced_motion='reduce').new_page()
    confirmations = []

    def dialog(d):
        if '让步处死本方' in d.message:
            confirmations.append(d.message)
            if len(confirmations) == 1:
                d.dismiss()
                return
        d.accept()

    page.on('dialog', dialog)
    page.goto(f'http://127.0.0.1:{http.server_port}')
    page.wait_for_function('!!configData')

    def show(g):
        e.store.save(g)
        page.evaluate('async id=>loadGame(id)', g.id)
        page.wait_for_function('id=>!busy&&game.id===id', arg=g.id)
        if not page.locator('#war-card').is_visible():
            navigation_locator(page, '[data-panel-target=war]').click()

    def submit(label, endpoint='war-action'):
        with page.expect_response(lambda r: r.url.endswith('/' + endpoint)) as resp:
            click_control(page.locator('#war-list').get_by_role('button', name=label, exact=True))
        page.wait_for_function('!busy')
        print(label, resp.value.status, flush=True)
        return resp.value.status

    def other_window(game_id):
        other = page.context.new_page()
        other.on('dialog', lambda d: d.accept())
        other.goto(page.url)
        other.wait_for_function('!!configData')
        other.evaluate('async id=>loadGame(id)', game_id)
        other.wait_for_function('id=>!busy&&game.id===id', arg=game_id)
        if not other.locator('#war-card').is_visible():
            navigation_locator(other, '[data-panel-target=war]').click()
        return other

    def choose(window, label, status):
        with window.expect_response(lambda r: r.url.endswith('/choice')) as response:
            click_control(window.locator('#event-choices button').filter(has_text=label).first)
        assert response.value.status == status
        window.wait_for_function('!busy && !document.body.classList.contains("busy")')

    g, w = setup_war(e)
    show(g)
    old = other_window(g.id)
    assert submit('跳过先锋，命主力会战') == 200
    before = e.store.load(g.id)
    with old.expect_response(lambda r: r.url.endswith('/war-action')) as response:
        click_control(old.get_by_role('button', name='亲自参加第 1 场会战', exact=True))
    assert response.value.status == 400 and response.value.request.post_data_json['expected_battles'] == 0
    old.wait_for_function('!busy && game.war_system.wars[0].battles===1')
    assert not old.locator('body.busy').count()
    current = e.store.load(g.id)
    assert current.wars == before.wars and current.player.hp == before.player.hp
    with old.expect_response(lambda r: r.url.endswith('/war-action')) as response:
        click_control(old.get_by_role('button', name='亲自参加第 2 场会战', exact=True))
    assert response.value.status == 200 and response.value.request.post_data_json['expected_battles'] == 1
    old.wait_for_function('!busy && game.war_system.wars[0].battles===2')
    old.close()

    g, w = setup_war(e)
    show(g)
    assert submit('先锋出阵') == 200
    old = other_window(g.id)
    first = old.evaluate('game.pending_event.vanguard_id')
    choose(page, '暂缓出阵', 200)
    if not page.locator('#war-card').is_visible():
        navigation_locator(page, '[data-panel-target=war]').click()
    assert submit('先锋出阵') == 200
    before = e.store.load(g.id)
    second = before.pending_event['vanguard_id']
    assert second != first
    choose(old, '率队出阵', 400)
    assert old.evaluate('game.pending_event.vanguard_id') == second
    assert old.locator('#event-body').inner_text() == before.pending_event['body']
    current = e.store.load(g.id)
    assert current.wars == before.wars and current.pending_event == before.pending_event
    assert (current.player.hp, current.player.mp) == (before.player.hp, before.player.mp)
    choose(old, '率队出阵', 200)
    saved = e.store.load(g.id)
    assert not saved.pending_event and saved.wars[0]['logistics']['round'] == 1
    assert '你在战场上不敌' in saved.wars[0]['logs'][-1]['text']
    old.close()
    print('双窗口旧军令和旧先锋事件拒绝、刷新及再次出阵通过', flush=True)

    g, w = setup_war(e)
    w.update(battles=2, war_score=-40.)
    show(g)
    page.locator('.war-peace-form select').first.select_option('white_peace')
    other = other_window(g.id)
    with other.expect_response(lambda r: r.url.endswith('/war-action')) as resp:
        click_control(other.locator('#war-list').get_by_role('button', name='主动撤退', exact=True))
    assert resp.value.status == 200
    other.wait_for_function('!busy')
    other.close()
    before = e.store._path(g.id).read_bytes()
    assert submit('以战果提出条件', 'war-peace') == 400
    assert e.store._path(g.id).read_bytes() == before
    page.wait_for_function("!busy && game.war_system.wars[0].status==='peace_ready'")
    assert not page.locator('.war-peace-form').count()
    page.keyboard.press('Escape')
    g = e.store.load(g.id)
    victim = g.wars[0]['peace_offer']['demands'][0]['target_id']
    npc = e._find_npc(g, victim)
    npc.alive = False
    npc.death_reason = '寿终'
    show(g)
    assert submit('接受战败和约') == 200
    page.locator('.war-peace-offer').get_by_text('和约已更新', exact=False).wait_for()
    new = e.store.load(g.id).wars[0]
    assert new['status'] == 'peace_ready' and new['peace_offer']['revision'] == 1
    assert all(d['target_id'] != victim for d in new['peace_offer']['demands'])
    assert submit('接受战败和约') == 200
    ended = e.store.load(g.id).wars[0]
    assert ended['status'] == 'ended' and ended['peace_terms'] == new['peace_offer']['demands']
    g, w = setup_war(e)
    w['morale'] = dict(attacker=1.0, defender=1.0)
    for s in ('attacker', 'defender'):
        for key in [logistics.wallet(w, s), 'organization:sect:' + w[s + '_id']]:
            transfer_value(g, key, 'background:human', balance(g, key), '测试双边断供')
        w['logistics']['sides'][s]['items'].clear()
    show(g)
    assert submit('跳过先锋，命主力会战') == 200
    assert e.store.load(g.id).wars[0]['winner'] is None
    assert not page.locator('.war-peace-form select').count()
    assert submit('双方相持，签订白和', 'war-peace') == 200
    w = e.store.load(g.id).wars[0]
    assert w['status'] == 'ended' and w['winner'] is None and w['peace_term'] == 'white_peace'
    assert not page.locator('body.busy').count()
    g, w = setup_war(e)
    e._war_relation(g, 'sect', 'tianjian', 'puti').update(status='alliance', affinity=100.)
    wallet = logistics.wallet(w, 'attacker')
    transfer_value(g, 'background:human', wallet, 1000000, '验收军费')
    w.update(battles=2, war_score=45.)
    escaped = w['roster']['defender'][0]
    w['escaped']['defender'].append(escaped)
    show(g)
    page.locator('.war-ally-form select').first.select_option('puti')
    assert submit('发送参战邀请') == 200
    card = page.locator('.war-strategy').filter(has=page.locator('[data-war-strategy=scout]'))
    quote = card.text_content()
    before = balance(e.store.load(g.id), wallet)
    assert submit('侦察敌情') == 200
    assert f"灵石 {before - balance(e.store.load(g.id), wallet)}；" in quote
    assert page.locator('[data-war-strategy=scout]').first.is_disabled()
    page.locator('.war-peace-form select').first.select_option('execute')
    target = page.locator('.war-peace-form .conditional-target')
    assert not target.locator(f'option[value="{escaped}"]').count()
    victim = target.input_value()
    assert victim and submit('以战果提出条件', 'war-peace') == 200
    saved = e.store.load(g.id)
    assert e._find_npc(saved, escaped).alive and not e._find_npc(saved, victim).alive

    g, w = setup_war(e)
    for side in ('attacker', 'defender'):
        w['morale'][side] = 1.
        w['logistics']['sides'][side]['items'].clear()
        for key in [logistics.wallet(w, side), 'organization:sect:' + w[side + '_id']]:
            transfer_value(g, key, 'background:human', balance(g, key), '断供')
    show(g)
    assert submit('先锋出阵') == 200
    with page.expect_response(lambda r: r.url.endswith('/choice')) as choice:
        click_control(page.locator('#event-choices button').filter(has_text='率队出阵').first)
    assert choice.value.status == 200
    page.wait_for_function('!busy && !game.pending_event')
    if not page.locator('#war-card').is_visible():
        navigation_locator(page, '[data-panel-target=war]').click()
    assert submit('双方相持，签订白和', 'war-peace') == 200
    assert not page.locator('body.busy').count()

    g, w, victim = legacy_case(e)
    w['controller'] = 'player'
    show(g)
    assert not page.get_by_role('button', name='接受战败和约').count()
    legacy = page.locator('.strategy-legacy').filter(has_text='旧族战待接续')
    legacy.locator('summary').click()
    assert e._find_npc(g, victim).name in legacy.inner_text()
    stale = e.store.load(g.id)
    e._find_npc(stale, victim).alive = False
    e.store.save(stale)
    with patch.object(e, '_vote_probability', return_value=1.):
        for revision in (0, 1):
            with page.expect_response(lambda r: r.url.endswith('/strategic-war')) as response:
                click_control(legacy.get_by_role('button', name='表决结清原案'))
            assert response.value.status == 200
            assert response.value.request.post_data_json['offer_revision'] == revision
            page.wait_for_function('!busy')
            saved = e.store.load(g.id)
            if revision == 0:
                assert saved.wars[0]['status'] == 'peace_ready'
                replacement = saved.wars[0]['peace_offer']['demands'][0]['target_id']
                target = e._find_npc(saved, replacement)
                assert target.alive and target.name in legacy.inner_text()
                assert '原案条款已更新' in legacy.inner_text()
            else:
                assert saved.wars[0]['status'] == 'ended' and not e._find_npc(saved, replacement).alive
                assert not legacy.count() and not page.locator('body.busy').count()
    print('旧族战复核与重新表决通过', flush=True)
    g, w = setup_war(e, False)
    g.player.realm_index = 4
    show(g)
    panel = page.locator('#war-list')
    assert not panel.get_by_role('button', name='跳过先锋，命主力会战').count()
    assert panel.get_by_role('button', name='亲自参加第 1 场会战').is_enabled()
    assert '下一次外交行动' in panel.inner_text()

    g, w = setup_war(e)
    show(g)
    assert submit('先锋出阵') == 200
    stale = e.store.load(g.id)
    ids = stale.pending_event['runtime']['enemy_ids']
    for key in ids:
        npc = e._find_npc(stale, key)
        npc.alive, npc.death_reason = False, '寿终'
    e.store.save(stale)
    page.evaluate('async id=>loadGame(id)', g.id)
    page.wait_for_function('!busy && !!game.pending_event')
    with page.expect_response(lambda r: r.url.endswith('/choice')) as choice:
        click_control(page.locator('#event-choices button').filter(has_text='率队出阵').first)
    assert choice.value.status == 200
    page.wait_for_function('!busy && !game.pending_event')
    saved = e.store.load(g.id)
    assert saved.wars[0]['logistics'] == stale.wars[0]['logistics']
    assert not saved.wars[0]['preliminary_resolved'] and not page.locator('body.busy').count()
    if not page.locator('#war-card').is_visible():
        navigation_locator(page, '[data-panel-target=war]').click()
    assert submit('先锋出阵') == 200
    assert not set(ids).intersection(e.store.load(g.id).pending_event['runtime']['enemy_ids'])

    g, w = setup_war(e)
    w.update(battles=2, war_score=31.)
    show(g)
    page.locator('.war-peace-form select').first.select_option('execute')
    enemy = page.locator('.conditional-target').input_value()
    own = page.locator('.conditional-concession-target')
    concede = panel.get_by_role('button', name='出卖本方利益求和')
    assert own.is_visible() and not own.input_value() and concede.is_disabled()
    candidates = e._available_warriors(g, w, 'attacker')
    selected = candidates[-1]
    own.select_option(selected.id)
    before = e.store._path(g.id).read_bytes()
    click_control(concede)
    assert selected.name in confirmations[0] and e.store._path(g.id).read_bytes() == before
    assert submit('出卖本方利益求和', 'war-peace') == 200
    saved = e.store.load(g.id)
    assert confirmations == [confirmations[0]] * 2
    assert e._find_npc(saved, enemy).alive
    assert [n.id for n in candidates if not e._find_npc(saved, n.id).alive] == [selected.id]
    print('指挥权交接、过期先锋重选与让步点名通过', flush=True)
    def funded():
        g, w = setup_war(e)
        for side in ('attacker', 'defender'):
            transfer_value(g, 'background:human', logistics.wallet(w, side), 100000, '前线军费')
        return g, w

    def reject_old(old, label, endpoint='war-action'):
        before = e.store._path(g.id).read_bytes()
        revision = old.evaluate('game.updated_at')
        assert revision != page.evaluate('game.updated_at')
        with old.expect_response(lambda r: r.url.endswith('/' + endpoint)) as response:
            click_control(old.locator('#war-list').get_by_role('button', name=label, exact=True))
        assert response.value.request.post_data_json['expected_revision'] == revision
        assert response.value.status == 400 and '战局已变化' in response.value.json()['error']
        old.wait_for_function('v=>!busy && !document.body.classList.contains("busy") && game.updated_at===v',
                              arg=page.evaluate('game.updated_at'))
        assert e.store._path(g.id).read_bytes() == before
        print('过期指令已拦截并刷新', label, flush=True)

    g, w = funded()
    w.update(battles=2, war_score=45., preliminary_resolved=True)
    w['morale']['defender'] = 1.
    w['logistics']['round'] = 2
    for who in ('tianjian', 'wanmo'):
        transfer_value(g, 'background:human', 'organization:sect:' + who, 100000, '战前府库')
    show(g)
    old = other_window(g.id)
    old.locator('.war-peace-form select').first.select_option('stones')
    assert submit('命主力会战（本人不参战）') == 200
    assert e.store.load(g.id).wars[0]['winner'] == 'attacker'
    reject_old(old, '出卖本方利益求和', 'war-peace')
    assert old.evaluate('game.war_system.wars[0].winner') == 'attacker'
    old.close()

    g, w = funded()
    show(g)
    old = other_window(g.id)
    assert submit('先锋出阵') == 200
    choose(page, '率队出阵', 200)
    assert page.evaluate('game.war_system.wars[0].preliminary_resolved')
    assert page.evaluate('game.war_system.wars[0].battles') == 0
    reject_old(old, '跳过先锋，命主力会战')
    old.close()

    g, w = funded()
    show(g)
    old = other_window(g.id)
    stale_scout = other_window(g.id)
    assert submit('侦察敌情') == 200
    assert submit('跳过先锋，命主力会战') == 200
    reject_old(old, '主动撤退')
    reject_old(stale_scout, '侦察敌情')
    assert stale_scout.locator('[data-war-strategy=scout]').is_enabled()
    old.close()
    stale_scout.close()

    g, w = funded()
    show(g)
    assert submit('半数动员') == 200
    for strategy, label in [('scout', '侦察敌情'), ('forage', '因粮于敌')]:
        old = other_window(g.id)
        assert submit('全员动员') == 200
        selector = f'[data-war-strategy={strategy}] + small'
        assert old.locator(selector).inner_text() != page.locator(selector).inner_text()
        reject_old(old, label)
        assert old.locator(selector).inner_text() == page.locator(selector).inner_text()
        old.close()
        assert submit('半数动员') == 200

    g, w = funded()
    w['escaped']['attacker'] = list(w['roster']['attacker'])
    show(g)
    for action in ('scout', 'forage'):
        assert page.locator(f'[data-war-strategy={action}]').is_disabled()
    assert page.locator('[data-war-strategy=deploy_half]').is_enabled()

    g, w = setup_war(e)
    transfer_value(g, 'background:human', logistics.wallet(w, 'attacker'), 500, '前线军费')
    show(g)
    assert submit('因粮于敌') == 200
    assert '空手而归' in page.locator('#war-list').inner_text()
    assert page.locator('[data-war-strategy=resupply]').is_disabled()
    assert '补给机会保留' in page.locator('#war-list').inner_text()
    assert submit('主动撤退') == 200
    assert '预计实付 0' in page.locator('.war-peace-offer').inner_text()
    assert submit('接受战败和约') == 200
    assert '实付 0' in e.store.load(g.id).wars[0]['logs'][-1]['text']
    print('无兵禁用、空补给、零缴获及零赔付通过', flush=True)
    form = page.locator('.war-peace-form')
    accounts = ['organization:sect:' + power for power in ('tianjian', 'wanmo', 'puti')]
    for label, expected in [('出卖本方利益求和', [90000, 100000, 110000]),
                            ('以战果提出条件', [110000, 100000, 90000])]:
        g, w = setup_war(e)
        e._add_war_participant(g, w, 'defender', 'puti', 'wanmo')
        w.update(battles=2, war_score=80., preliminary_resolved=True)
        for account in accounts:
            transfer_value(g, 'background:human', account, 100000, '战前府库')
        show(g)
        form.locator('select').first.select_option('stones')
        form.locator('.conditional-power').select_option('puti')
        assert submit(label, 'war-peace') == 200
        saved = e.store.load(g.id)
        assert [balance(saved, key) for key in accounts] == expected
    print('对敌方盟友让步和索赔的收付方向通过', flush=True)

    for amount, payable in [(90, 28), (3500, 3500)]:
        g, w = setup_war(e)
        w.update(battles=2, war_score=-45. if amount == 90 else -50., preliminary_resolved=True)
        if amount == 90:
            w['escaped']['attacker'] = list(w['roster']['attacker'])
        transfer_value(g, 'background:human', accounts[0], amount, '战败方府库')
        show(g)
        assert submit('主动撤退') == 200
        assert f'预计实付 {payable}）' in page.locator('.war-peace-offer').inner_text()
        before = e.store.load(g.id)
        assert balance(before, accounts[0]) == amount
        first = before.wars[0]['peace_offer']['demands'][0]
        assert submit('接受战败和约') == 200
        saved = e.store.load(g.id)
        assert [balance(saved, key) for key in accounts[:2]] == [0, payable]
        record, = [row for row in saved.history if row.event_id == 'SYS_WAR_PEACE']
        assert record.summary == saved.wars[0]['logs'][-1]['text']
        assert record.state_diff['terms'] == [first['term'], 'stones']
        assert f'上供灵石 {payable}' in record.summary
        if amount == 3500:
            victim = e._find_npc(saved, first['target_id'])
            assert not victim.alive and victim.name in record.summary
            page.evaluate('async id=>loadGame(id)', g.id)
            assert record.summary in page.locator('#history-list').text_content()
        else:
            assert '缴纳丹药与装备' in record.summary
    print('组合和约报价、实付及重载履历通过', flush=True)

    with patch.dict(WORLD_SYSTEMS['intrigue_dlc'], enabled=True):
        for term, hint in [('destroy_outpost', '驻地，仅捣毁据点'), ('remove_influence', '驻地，将强制迁移')]:
            g, w = setup_war(e)
            w.update(battles=2, war_score=60., preliminary_resolved=True)
            place = g.sects['wanmo'].location_id
            territory.ensure(g, e.maps, 'human')[place]['wanmo']['outpost'] = True
            show(g)
            form.locator('select').first.select_option(term)
            target = form.locator('.conditional-target')
            target.select_option(place)
            assert hint in target.locator('option:checked').inner_text()
            assert submit('以战果提出条件', 'war-peace') == 200
            saved = e.store.load(g.id)
            assert saved.wars[0]['peace_term'] == term
            assert (saved.sects['wanmo'].location_id == place) == (term == 'destroy_outpost')
            after = territory.snapshot(saved, e.maps, 'human').get(place, {}).get('wanmo', {})
            assert not after.get('outpost')
            assert after.get('value', 0) == (100 if term == 'destroy_outpost' else 0)
    print('驻地捣毁据点与强制迁移提示、实际结算通过', flush=True)
    browser.close()


def main(run_check=check):
    with tempfile.TemporaryDirectory() as path, patch.dict(WORLD_SYSTEMS['intrigue_dlc'], enabled=False):
        e = GameEngine(ROOT, Path(path) / 'saves')

        class Handler(server.Handler):
            def log_message(self, *args):
                pass

        with patch.object(server, 'ENGINE', e), patch.object(server, 'PERSISTENCE_ROOT', Path(path)):
            with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as http:
                t = threading.Thread(target=http.serve_forever, daemon=True)
                t.start()
                try:
                    with sync_playwright() as p:
                        run_check(e, http, p)
                finally:
                    http.shutdown()
                    t.join()


if __name__ == '__main__':
    main()
