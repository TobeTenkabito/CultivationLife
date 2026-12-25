"""Click stale local commands, train after recovery and descend below rift visibility."""
import copy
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
from browser_rift_safety import Quiet, load
from cultivation_life import server
from cultivation_life.content_registry import TECHNIQUE_CATALOG
from cultivation_life.engine import GameEngine
from cultivation_life.rules import max_mp
from cultivation_life.runtime import encode_rng
from cultivation_life.soul_rules import soul_cap
from cultivation_life.system import spatial
from scripts.browser_navigation import click_control, navigation_locator
from test_npc_development_special_areas import enter_rift
from test_rift_lifecycle import start


def mapped(page, url, identity):
    load(page, url, identity)
    navigation_locator(page, '[data-panel-target=map]').click()
    panel = page.locator('#spatial-panel')
    panel.wait_for()
    return panel


def stale_click(engine, identity, page, button):
    engine.get_game(identity)
    path = engine.store._path(identity)
    before = path.read_bytes()
    requests = []
    def record(req):
        if '/api/games/' + identity in req.url:
            requests.append(req.method)
    page.bring_to_front()
    page.on('request', record)
    with page.expect_response(lambda res: res.url.endswith('/spatial-action')) as result:
        click_control(button)
    assert result.value.status == 400 and '过期' in result.value.json()['error']
    page.wait_for_function('!busy')
    page.remove_listener('request', record)
    assert requests == ['POST', 'GET'] and path.read_bytes() == before


def check_local(context, engine, url):
    old, other = context.new_page(), context.new_page()
    game = start(engine, 'spirit', 8)
    game.player.layer = 7
    game.player.mp = max_mp(game.player)
    game = enter_rift(engine, game, 'secluded')
    game.rng_state = encode_rng(random.Random(0))
    engine.store.save(game)
    initial = spatial.current(game)['id']
    a = mapped(old, url, game.id)
    b = mapped(other, url, game.id)
    click_control(b.get_by_role('button', name='开辟裂缝'))
    other.wait_for_function('!busy && game.spatial.rifts.length===1')
    click_control(b.locator('.spatial-rift button'))
    other.wait_for_function('id=>!busy && game.spatial.scene.id!==id', arg=initial)
    assert old.evaluate('game.spatial.scene.id') == initial
    explore = a.get_by_role('button', name='探索 · 一年', exact=True)
    stale_click(engine, game.id, old, explore)
    assert explore.is_enabled() and old.evaluate('game.spatial.scene.explored') == 0
    assert old.evaluate('game.spatial.scene.id') == other.evaluate('game.spatial.scene.id')
    other.bring_to_front()
    click_control(b.locator('.map-location').nth(1).locator('button').first)
    other.wait_for_function('!busy && game.spatial.scene.location_id===game.spatial.scene.locations[1].id')
    dest = a.locator('.map-location').nth(1).locator('button').first
    stale_click(engine, game.id, old, dest)
    assert dest.is_disabled() and dest.inner_text() == '所在地'
    assert explore.is_enabled()
    click_control(explore)
    old.wait_for_function('!busy && game.spatial.scene.explored===1')
    saved = engine.store.load(game.id)
    assert saved.player.age == game.player.age + 2
    assert saved.spatial_state['instances'][initial]['explored'] == 0
    assert spatial.current(saved)['explored'] == 1


def check_mobile(context, engine, url):
    page = context.new_page()
    game = start(engine, 'celestial', 9)
    panel = mapped(page, url, game.id)
    toggle = panel.locator('summary', has_text='秘法下界')
    toggle.click()
    descend = panel.get_by_role('button', name='随机新界面')
    assert descend.is_visible() and descend.is_disabled()
    engine.manage_secret_art(game.id, 'suppress', 'activate', 3, 1)
    mapped(page, url, game.id)
    toggle.click()
    assert descend.is_enabled() and not page.evaluate('game.spatial.visible')
    assert not panel.get_by_role('button', name='开辟裂缝').count()
    click_control(descend)
    page.wait_for_function("!busy && game.player.world==='lost'")
    assert not panel.locator('.spatial-rift').count()

    game = enter_rift(engine, start(engine, 'human', 4), 'secluded')
    game.player.divine_sense_technique = copy.deepcopy(TECHNIQUE_CATALOG['TECH_SPIRIT_SENSE'])
    game.player.soul_energy = soul_cap(game.player) * .05
    game.rng_state = encode_rng(random.Random(0))
    engine.store.save(game)
    load(page, url, game.id)
    click_control(page.locator('[data-action=sense_train]').first)
    page.wait_for_function('!busy && game.soul.crisis')
    saved = engine.store.load(game.id)
    assert saved.player.age == game.player.age + 1 and saved.player.soul_energy == 0


def main():
    with tempfile.TemporaryDirectory(prefix='rift-actions-') as folder:
        engine = GameEngine(ROOT, Path(folder) / 'saves')
        with patch.object(server, 'ENGINE', engine), patch.object(server, 'PERSISTENCE_ROOT', Path(folder)), \
                ThreadingHTTPServer(('127.0.0.1', 0), Quiet) as http:
            threading.Thread(target=http.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    for width, height, check in [(1440, 960, check_local), (393, 852, check_mobile)]:
                        context = browser.new_context(viewport=dict(width=width, height=height), reduced_motion='reduce')
                        context.set_default_timeout(60000)
                        errors = []
                        context.on('weberror', lambda event: errors.append(str(event.error)))
                        check(context, engine, f'http://127.0.0.1:{http.server_port}')
                        assert not errors, errors
                        context.close()
                        print(width, check.__name__, 'passed')
                    browser.close()
            finally:
                http.shutdown()


if __name__ == '__main__':
    main()
