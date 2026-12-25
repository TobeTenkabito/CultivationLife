"""Two real pages of a disposable save must not silently accept a new death risk."""
import random
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from playwright.sync_api import sync_playwright
from cultivation_life import server
from cultivation_life.engine import GameEngine
from cultivation_life.rules import max_mp
from cultivation_life.runtime import encode_rng
from cultivation_life.system import talismans
from cultivation_life.talisman_content import local_catalog
from scripts.browser_navigation import click_control, navigation_locator
from test_rift_safety import prepare_ward


class Quiet(server.Handler):
    def log_message(self, *args):
        pass


def load(page, url, identity):
    page.goto(url)
    page.wait_for_function('!!configData')
    page.evaluate('async id => loadGame(id)', identity)


def check(browser, engine, url, *, decay):
    width, height = (1440, 960) if decay else (393, 852)
    context = browser.new_context(viewport=dict(width=width, height=height), reduced_motion='reduce')
    context.set_default_timeout(120000)
    errors = []
    context.on('weberror', lambda event: errors.append(str(event.error)))
    page, other = context.new_page(), context.new_page()
    start = dict(world='spirit', realm_index=7, layer=1) if decay else dict(world='human', realm_index=4, layer=1)
    identity = engine.create_game('裂缝风险', 'supreme_metal', 'dao', 20261224, custom_start=start)['id']
    game = engine.store.load(identity)
    game.settings.update(silent_events=True, guixu_event_popup=False)
    game.pending_event = None
    if decay:
        game.player.mp = max_mp(game.player) / 4
    else:
        ward, _ = prepare_ward(engine, game)
        materials, methods = local_catalog(game)
        extra = talismans.receive(game.player, talismans.product(
            methods['talisman_human_4_protection'], [materials['talisman_human_4_ink']] * 2, 'fine'))
        extra['enabled'] = True
    engine.store.save(game)
    load(page, url, identity)
    navigation_locator(page, '[data-panel-target=map]').click()
    panel = page.locator('#spatial-panel')
    if decay:
        opening = panel.get_by_role('button', name='开辟裂缝')
        click_control(opening)
        page.wait_for_function('!busy && game.player.mp===0 && game.spatial.rifts.length===1')
        assert '法力不足' in panel.inner_text() and not opening.count()
    rid = page.evaluate('game.spatial.rifts[0].id')
    card = page.locator(f'.spatial-rift[data-rift-id="{rid}"]')
    button = card.locator('button')
    assert '必死' not in button.inner_text() and button.is_enabled()
    load(other, url, identity)
    if decay:
        click_control(other.locator('[data-action=rest]'))
        other.wait_for_function('age=>!busy && game.player.age===age+50', arg=game.player.age)
    else:
        navigation_locator(other, '[data-panel-target=talisman]').click()
        click_control(other.locator('#talisman-content').get_by_role('button', name='停用', exact=True).last)
        other.wait_for_function('!busy && game.spatial.protection.score===18.954')
    # A normal reload adopts newly generated NPC formations after a long rest.
    # Check that the reload itself changes no other state, then isolate the stale POST.
    path = engine.store._path(identity)
    before_load = engine.store.load(identity).to_dict()
    load(other, url, identity)
    loaded = engine.store.load(identity).to_dict()
    before_load['npc_formations'] = loaded['npc_formations']
    assert loaded == before_load
    page.bring_to_front()
    before = path.read_bytes()
    requests = []
    page.on('request', lambda req: requests.append(req.method) if '/api/games/' + identity in req.url else None)
    with page.expect_response(lambda res: res.url.endswith('/spatial-action')) as result:
        click_control(button)
    assert result.value.status == 400 and '过期' in result.value.json()['error']
    page.wait_for_function('!busy && game.player.alive')
    assert requests == ['POST', 'GET'], requests
    assert path.read_bytes() == before
    assert '必死' in button.inner_text() and button.is_enabled()
    if decay:
        assert '护持要求 0.01' in card.inner_text()
    else:
        assert '护持评分 18.954' in panel.inner_text() and '护持要求 19.00' in card.inner_text()
        click_control(button)
        page.wait_for_function('!busy && !game.player.alive')
        saved = engine.store.load(identity)
        assert not saved.player.alive and '18.954 / 19.00' in saved.player.death_reason
        assert not saved.spatial_state['rifts']
        assert saved.player.talismans[0]['uses'] == ward['uses'] - 1
        assert saved.player.talismans[1]['uses'] == extra['uses']
    assert not errors, errors
    context.close()


def check_opening(browser, engine, url):
    context = browser.new_context(viewport=dict(width=1440, height=960), reduced_motion='reduce')
    context.set_default_timeout(120000)
    errors = []
    context.on('weberror', lambda event: errors.append(str(event.error)))
    old, other = context.new_page(), context.new_page()
    identity = engine.create_game('开辟复核', 'supreme_metal', 'dao', 20261224,
        custom_start=dict(world='spirit', realm_index=8, layer=7))['id']
    game = engine.store.load(identity)
    game.settings.update(silent_events=True, guixu_event_popup=False)
    game.pending_event = None
    game.player.mp = max_mp(game.player)
    game.rng_state = encode_rng(random.Random(0))  # First opened rift leads to a secluded instance.
    engine.store.save(game)
    for page in (old, other):
        load(page, url, identity)
        navigation_locator(page, '[data-panel-target=map]').click()

    def opening(page):
        return page.locator('#spatial-panel').get_by_role('button', name='开辟裂缝')

    click_control(opening(other))
    other.wait_for_function('!busy && game.spatial.rifts.length===1')
    click_control(other.locator('.spatial-rift button'))
    other.wait_for_function("!busy && game.player.world==='rift' && !game.spatial.rifts.length")
    old.bring_to_front()
    assert old.evaluate('game.player.world') == 'spirit'
    path = engine.store._path(identity)
    before = path.read_bytes()
    requests = []
    old.on('request', lambda req: requests.append(req.method) if '/api/games/' + identity in req.url else None)
    with old.expect_response(lambda res: res.url.endswith('/spatial-action')) as result:
        click_control(opening(old))
    assert result.value.status == 400 and '过期' in result.value.json()['error']
    old.wait_for_function("!busy && game.player.world==='rift'")
    assert requests == ['POST', 'GET'] and path.read_bytes() == before
    assert opening(old).is_enabled()
    click_control(opening(old))
    old.wait_for_function('!busy && game.spatial.rifts.length===1')
    assert engine.store.load(identity).player.mp == max_mp(game.player) / 2
    rid = old.evaluate('game.spatial.rifts[0].id')
    card = old.locator(f'.spatial-rift[data-rift-id="{rid}"]')
    engine.advance(identity, 'rest', 6)
    load(old, url, identity)
    navigation_locator(old, '[data-panel-target=map]').click()
    assert '尚存 200 年' in card.inner_text() and '濒临崩溃' in card.inner_text()
    assert '必死' in card.inner_text() and card.locator('button').is_enabled()
    click_control(old.locator('#spatial-panel').get_by_role('button', name='前往 · 一年').first)
    old.wait_for_function('!busy && game.spatial.scene.location_id!==game.spatial.rifts[0].location_id')
    assert '尚存 199 年' in card.inner_text() and '濒临崩溃' in card.inner_text()
    assert card.locator('button').is_disabled()
    assert not errors, errors
    context.close()


def main():
    with tempfile.TemporaryDirectory(prefix='rift-safety-') as folder:
        engine = GameEngine(ROOT, Path(folder) / 'saves')
        with patch.object(server, 'ENGINE', engine), patch.object(server, 'PERSISTENCE_ROOT', Path(folder)), \
                ThreadingHTTPServer(('127.0.0.1', 0), Quiet) as http:
            threading.Thread(target=http.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    for decay in (True, False):
                        check(browser, engine, f'http://127.0.0.1:{http.server_port}', decay=decay)
                    check_opening(browser, engine, f'http://127.0.0.1:{http.server_port}')
                    browser.close()
            finally:
                http.shutdown()
    print('Rift UI passed: stale entry and opening, one refresh, risk, mana, 200/199 years and remote gate')


if __name__ == '__main__':
    main()
