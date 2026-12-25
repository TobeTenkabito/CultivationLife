"""Browser regressions for ordinary war terms, family records and logistics."""

import os

from browser_war_settlement import main, navigation_locator, click_control, setup_war
from cultivation_life.rules import add_item
from test_war_encounter_and_extinction import ambush

from scripts.browser_navigation import reveal_subpage
from test_war_scoring_and_depots import defensive_war, family_game
from cultivation_life.system.economy import depot
from cultivation_life.system.economy.ledger import balance, transfer_value


def check(engine, http, playwright):
    browser = playwright.chromium.launch(channel=os.environ.get('WAR_BROWSER'), args=['--disable-gpu'])
    context = browser.new_context(viewport={'width': 1440, 'height': 960}, reduced_motion='reduce')
    # Android 12's stock WebView 91 must be able to render pending terms on load.
    context.add_init_script("delete Object.hasOwn")
    errors, dialogs = [], []

    def confirm(dialog):
        dialogs.append(dialog.message)
        # Cancel each destructive concession once before accepting the same offer.
        if len(dialogs) % 2:
            dialog.dismiss()
        else:
            dialog.accept()

    def open_page():
        page = context.new_page()
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.on('dialog', confirm)
        page.goto(f'http://127.0.0.1:{http.server_port}')
        page.wait_for_function('!!configData')
        return page

    def load(page, game_id, panel='war'):
        page.evaluate('async id=>loadGame(id)', game_id)
        page.wait_for_function("id=>game.id===id && !busy && document.body.classList.contains('in-game')", arg=game_id)
        if not page.locator(f'#{panel}-card').is_visible():
            navigation_locator(page, f'[data-panel-target={panel}]').click()

    def show(g):
        engine.store.save(g)
        load(page, g.id)

    def command(window, label, endpoint='war-peace', expected=200):
        with window.expect_response(lambda r: r.url.endswith('/' + endpoint)) as resp:
            click_control(window.get_by_role('button', name=label, exact=True))
        window.wait_for_function('!busy && !document.body.classList.contains("busy")')
        assert resp.value.status == expected, (label, resp.value.status, resp.value.json().get('error'))
        return resp.value.json()

    page = open_page()
    form = page.locator('.war-peace-form')
    term = form.locator('select').first
    power = form.locator('.conditional-power')
    quote = form.locator('.war-peace-quote')
    demand = form.get_by_role('button', name='以战果提出条件')
    concede = form.get_by_role('button', name='出卖本方利益求和')
    print('Browser', browser.version, flush=True)

    g, war = setup_war(engine)
    show(g)
    assert form.count() == 1 and not form.locator('select').count()
    assert not demand.count() and not concede.count()
    command(page, '签订无条件和平')
    ended = engine.store.load(g.id).wars[0]
    assert ended['status'] == 'ended' and ended['peace_term'] == 'white_peace' and not ended['winner']
    print('开战首回合只开放白和，实际提交无胜负', flush=True)

    g = family_game(engine)
    engine._war_relation(g, 'sect', 'tianjian', g.family.id).update(status='alliance', affinity=100.)
    war = engine._start_war(g, 'sect', 'tianjian', 'wanmo', initiated_by_player=True)
    war.update(battles=2, war_score=40., preliminary_resolved=True)
    show(g)
    page.locator('.war-ally-form select').select_option(g.family.id)
    command(page, '发送参战邀请', 'war-action')
    load(page, g.id)
    assert page.evaluate('game.war_system.wars[0].coalitions.attacker.length') == 2
    term.select_option('change_relation')
    assert demand.is_enabled() and page.locator('#war-list').get_by_role('button', name='主动撤退').count()
    form.locator('.conditional-third').first.select_option('puti')
    command(page, '以战果提出条件')
    assert '菩提寺' in engine.store.load(g.id).history[-1].summary
    print('家族增援后保留和谈与撤退，外交履历包含第三方', flush=True)

    g = family_game(engine)
    for npc in g.sects['puti'].npcs:
        npc.realm_index, npc.layer, npc.age, npc.lifespan = 1, 1, 30, 110
    engine.store.save(g)
    engine.family_action(g.id, 'diplomacy', {'target_id': 'wanmo', 'status': 'war'})
    g = engine._load(g.id)
    g.wars[0].update(battles=2, preliminary_resolved=True)
    show(g)
    term.select_option('change_relation')
    form.locator('.conditional-third').first.select_option('puti')
    form.locator('.conditional-third').last.select_option('vassal')
    assert '菩提寺将依附沈氏' in quote.inner_text()
    command(page, '出卖本方利益求和')
    receipt, = engine.store.load(g.id).wars[0]['peace_relations']
    assert receipt['subject'] == 'puti' and receipt['overlord'] == g.family.id
    print('家族和约依附方向与预览一致', flush=True)

    g, war = setup_war(engine)
    war.update(battles=2, war_score=42.)
    war['escaped']['defender'] = list(war['roster']['defender'])
    treasury = 'organization:sect:tianjian'
    transfer_value(g, 'background:human', treasury, 10000, '军费')
    show(g)
    old = open_page()
    load(old, g.id)
    old.locator('.war-peace-form select').first.select_option('stones')
    command(page, '先锋出阵', 'war-action')
    assert old.evaluate('game.updated_at') != page.evaluate('game.updated_at')
    before = engine.store._path(g.id).read_bytes()
    assert '战局已变化' in command(old, '出卖本方利益求和', expected=400)['error']
    old.wait_for_function("game.war_system.wars[0].winner==='attacker'")
    assert engine.store._path(g.id).read_bytes() == before
    assert balance(engine.store.load(g.id), treasury) == 10000
    old.close()
    print('先锋直接判胜后拒绝旧窗口让步，余额不变', flush=True)

    g = family_game(engine)
    engine._war_relation(g, 'sect', g.family.id, 'wanmo').update(status='alliance', affinity=100.)
    engine.store.save(g)
    engine.family_action(g.id, 'send_sect', {'npc_id': 'family_heir', 'sect_id': 'wanmo'})
    g = engine._load(g.id)
    war = engine._start_war(g, 'sect', 'tianjian', 'wanmo', initiated_by_player=True)
    show(g)
    page.keyboard.press('Escape')
    load(page, g.id, 'family')
    member = page.locator('[data-family-member=family_heir]').first
    blocked = member.get_by_role('button', name='敌方参战中', exact=True, include_hidden=True)
    reveal_subpage(page, blocked)
    assert blocked.is_disabled()
    page.keyboard.press('Escape')
    load(page, g.id)
    command(page, '签订无条件和平')
    page.keyboard.press('Escape')
    load(page, g.id, 'family')
    invite = member.get_by_role('button', name='邀请同行', exact=True, include_hidden=True)
    reveal_subpage(page, invite)
    with page.expect_response(lambda r: r.url.endswith('/family-action')) as response:
        click_control(invite)
    assert response.value.status == 200
    page.wait_for_function('!busy')
    assert engine.store.load(g.id).player.party == [{'id': 'family_heir'}]
    page.keyboard.press('Escape')
    print('家族敌方在役成员禁止邀请，停战后重新开放同行', flush=True)

    for strong in ('attacker', 'defender'):
        g, war = setup_war(engine)
        war.update(battles=2, war_score=100., preliminary_resolved=True)
        for npc in engine._available_warriors(g, war, strong):
            npc.combat_factor = 1e6
        show(g)
        for key in ('annex', 'dissolve'):
            term.select_option(key)
            assert demand.is_enabled() == (strong == 'attacker')
            assert concede.is_enabled() == (strong == 'defender')
            assert '战力比不足' in quote.inner_text()
    print('满分时仍按战力比区分索赔与主动让步', flush=True)

    for key, consequence in [('dissolve', '解散'), ('annex', '并入')]:
        g, war = setup_war(engine)
        war.update(battles=2, war_score=64., preliminary_resolved=True)
        for npc in engine._available_warriors(g, war, 'defender'):
            npc.combat_factor = 1000.
        show(g)
        term.select_option(key)
        assert demand.is_disabled() and concede.is_enabled()
        assert all(text in quote.inner_text() for text in ('天剑宗', '万魔台', consequence))
        before = engine.store._path(g.id).read_bytes()
        click_control(concede)
        assert all(text in dialogs[-1] for text in ('天剑宗', '万魔台', consequence))
        assert engine.store._path(g.id).read_bytes() == before
        command(page, '出卖本方利益求和')
        assert dialogs[-1] == dialogs[-2]
        saved = engine.store.load(g.id)
        assert saved.sects['tianjian'].extinct and saved.wars[0]['peace_term'] == key
        load(page, g.id)
        assert '本方战争分数 64' in page.locator('.war-card>summary').inner_text()
    print('解散与合并让步显示双方名称，取消不写档，确认后才执行', flush=True)

    for score, result in [(-100., '本方天剑宗并入万魔台'), (-70., '本方天剑宗解散，由万魔台接收相关资产')]:
        g, war = setup_war(engine)
        war.update(battles=2, war_score=score, preliminary_resolved=True)
        for npc in engine._available_warriors(g, war, 'defender'):
            npc.combat_factor = 1e6
        show(g)
        command(page, '主动撤退', 'war-action')
        assert result in page.locator('.war-peace-offer').inner_text()
    print('战败和约明确本方后果与接收方', flush=True)

    for score in (20., -20., -100.):
        g, war = defensive_war(engine, score)
        engine._add_war_participant(g, war, 'attacker', 'puti', 'wanmo')
        transfer_value(g, 'background:human', 'organization:sect:wanmo', 10000, '军费')
        show(g)
        assert f'本方战争分数 {int(-score)}' in page.locator('.war-card>summary').inner_text()
        term.select_option('stones')
        assert demand.is_enabled() == (score < 0)
        power.select_option('puti')
        assert '需 25 分' in quote.inner_text() and demand.is_disabled() == (score > -25)
        term.select_option('annex')
        assert '112' in quote.inner_text() and '上限' in quote.inner_text() and demand.is_disabled()
        if score == -20:
            power.select_option('wanmo')
            term.select_option('stones')
            assert '需 20 分' in quote.inner_text()
            command(page, '以战果提出条件')
            assert balance(engine.store.load(g.id), treasury) == 10000
    print('守方战分、盟友加价、切换对象及满分不可索赔通过', flush=True)

    g, war = setup_war(engine)
    war.update(battles=4, war_score=90., preliminary_resolved=True)
    show(g)
    assert '20 分' in page.locator('.war-retreat-hint').inner_text()
    command(page, '主动撤退', 'war-action')
    assert '可用 20 ' in page.locator('.war-peace-offer').inner_text()
    command(page, '接受战败和约', 'war-action')
    assert engine.store.load(g.id).wars[0]['peace_term'] == 'stones'

    for item, held in [('qi_gathering_bead', 0), ('econ_human_2_energy', 5)]:
        g, war = setup_war(engine)
        depot.ensure(g, g.sects['tianjian'])['stock']['item:' + item] = 12
        if held:
            war['logistics']['sides']['attacker']['items'][item] = held
        show(g)
        assert page.locator('[data-war-strategy=resupply]').is_disabled()
    print('领先撤退按 20 分结算，非军需品和过量库存均禁用补给', flush=True)

    for target in ('tianjian', 'wanmo'):
        g = family_game(engine)
        page.keyboard.press('Escape')
        load(page, g.id, 'family')
        button = page.locator('.family-other').filter(has_text=g.sects[target].name).get_by_role(
            'button', name='宣战', exact=True, include_hidden=True).first
        reveal_subpage(page, button)
        click_control(button)
        command(page, '确认宣战', 'family-action')
        g = engine.store.load(g.id)
        war = g.wars[-1]
        war.update(battles=2, preliminary_resolved=True, war_score=100. if target == 'tianjian' else -30.)
        if target == 'tianjian':
            for npc in engine._available_warriors(g, war, 'attacker'):
                npc.combat_factor = 10000000.
        show(g)
        if target == 'tianjian':
            term.select_option('annex')
            command(page, '以战果提出条件')
            page.keyboard.press('Escape')
            load(page, g.id, 'faction')
            create = page.locator('#faction-card').get_by_role('button', name='开宗立派', include_hidden=True)
            reveal_subpage(page, create)
            page.locator('#faction-card input[placeholder=宗门名号]').fill('战后新宗')
            command(page, '开宗立派', 'create-faction')
            saved = engine.store.load(g.id)
            assert saved.sects[saved.player.faction_id].name == '战后新宗' and saved.family.id == g.family.id
        else:
            command(page, '主动撤退', 'war-action')
            command(page, '接受战败和约', 'war-action')
            load(page, g.id)
            assert page.evaluate('()=>[game.family.offspring[0].alive,game.family.roster[0].alive]') == [False, False]
            row = page.locator('.war-rosters small').filter(has_text='沈宁').first
            assert '依约处死' in row.text_content() and '阵亡' not in row.text_content()
    g, war = setup_war(engine)
    add_item(g.player, 'spirit_stone', 500)
    ambush(engine, g, war, 'wm_ji')
    show(g)
    other = open_page()
    load(other, g.id)
    fight = '反击并争取灭杀对方'
    escape = '舍弃少量灵石脱身'
    stale = page.evaluate('game.pending_event.vanguard_id')
    command(other, escape, 'choice')
    g = engine._load(g.id)
    g.diplomacy_unit += 2
    g.player.inventory[:] = [i for i in g.player.inventory if i.id != 'spirit_stone']
    ambush(engine, g, g.wars[0], 'wm_sha')
    engine.store.save(g)
    load(other, g.id)
    current = other.evaluate('game.pending_event.vanguard_id')
    assert current and current != stale
    before = engine.store._path(g.id).read_bytes()
    command(page, fight, 'choice', expected=400)
    assert engine.store._path(g.id).read_bytes() == before
    assert page.evaluate('game.pending_event.vanguard_id') == current
    disabled = page.locator('#event-choices button').filter(has_text=escape)
    assert disabled.is_disabled() and '没有灵石' in disabled.inner_text()
    command(page, fight, 'choice')
    saved = engine.store.load(g.id)
    assert not saved.pending_event and engine._find_npc(saved, 'wm_ji').alive
    assert 'wm_sha' in {n['id'] for n in saved.last_combat_report['enemy_roster']}
    other.close()
    print('双窗口旧伏击拒绝，自动恢复后无灵石仍禁止脱身，新反击提交成功', flush=True)
    assert not errors, errors
    print('家族吞并本宗后成功重新创宗，处死后代重载后两处生死一致', flush=True)
    browser.close()


if __name__ == '__main__':
    main(check)
