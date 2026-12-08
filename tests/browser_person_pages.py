"""Exercise the public character pages and known-name cards on desktop and touch."""
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright
from cultivation_life import server
from cultivation_life.engine import GameEngine
from cultivation_life.models import HistoryRecord, SectNpc
from cultivation_life.rules import add_item
from cultivation_life.traits import grant, mastery


def preview_game(engine):
    game = engine._load(engine.create_game('江闻笛', 'supreme_water', 'dao', 19)['id'])
    game.pending_event = None
    player = game.player
    player.realm_index = 1
    player.trait_state = {}
    mastery(player, 'light:kan')
    grant(player.trait_state, 'bamboo_edge', 'artifact:green_bamboo_sword')
    add_item(player, 'green_bamboo_sword')
    visitor = SectNpc('preview-friend', '杜青蘅', '采药人', 1, 3, 36, 120,
                      world=player.world, location_id=player.location_id, affinity=45,
                      main_technique_id='TECH_OPEN_SONGCHUANG_WATER_MAIN', main_technique_level=3,
                      combat_artifact_id='spirit_sword', treasure_item_id='soul_lamp')
    grant(visitor.trait_state, 'bamboo_edge', 'artifact:green_bamboo_sword')
    game.notable_npcs[visitor.id] = visitor
    wanderer = SectNpc('preview-wanderer-2', '秦鹤汀', '过路客', 3, 1, 70, 400,
                       world=player.world, location_id=player.location_id,
                       combat_artifact_id='spirit_sword', treasure_item_id='soul_lamp')
    game.notable_npcs[wanderer.id] = wanderer
    departed = SectNpc('preview-departed', '许泊舟', '旧识', 7, 3, 183, 1500,
                       world='spirit', departed_age=player.age, departure_reason='离去')
    game.notable_npcs[departed.id] = departed
    game.history.append(HistoryRecord('preview', 1, player.age, '药圃相逢', None, 'met',
                                      '杜青蘅放下竹篓，指给你看石缝里初生的药苗。秦鹤汀倚树听着。许泊舟曾在此结庐。'))
    engine.store.save(game)
    return game


def main():
    output = ROOT / 'build' / 'person-pages-preview'
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        engine = GameEngine(ROOT, root / 'saves')
        game = preview_game(engine)

        class Handler(server.Handler):
            def log_message(self, *args):
                pass

        with patch.object(server, 'ENGINE', engine), patch.object(server, 'PERSISTENCE_ROOT', root), \
             ThreadingHTTPServer(('127.0.0.1', 0), Handler) as http, sync_playwright() as pw:
            threading.Thread(target=http.serve_forever, daemon=True).start()
            browser = pw.chromium.launch()
            try:
                for mobile, theme in [(False, 'light'), (True, 'dark')]:
                    page = browser.new_page(viewport={'width':390 if mobile else 1360,
                                                      'height':844 if mobile else 900},
                                            has_touch=mobile, reduced_motion='reduce')
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(f'http://127.0.0.1:{http.server_port}')
                    page.wait_for_function('!!configData')
                    page.locator(f'[data-theme-picker=start] [data-pixel-theme-choice={theme}]').click()
                    page.evaluate('id => loadGame(id)', game.id)
                    page.locator('.hud-identity').click()
                    dialog = page.locator('#player-details-dialog')
                    assert page.locator('#profile-overview').is_visible()
                    assert not page.locator('#personal-traits').is_visible()
                    dialog.screenshot(path=output / f'overview-{theme}.png')
                    for key in ('combat', 'traits', 'practice'):
                        dialog.locator(f'[data-profile-page={key}]').click()
                        assert dialog.locator('.profile-page:visible').count() == 1
                        if key == 'combat':
                            summary = dialog.locator('#profile-attributes')
                            assert dialog.locator('#profile-damage-total').inner_text() == '114 点'
                            assert summary.locator('[data-attribute=wood] .damage').inner_text() == '79.8'
                            assert summary.locator('[data-attribute=metal] .damage').inner_text() == '34.2'
                            assert summary.locator('[data-attribute=water] .resist').inner_text() == '12%'
                            assert summary.locator('.attribute-track:visible').count() == 6
                            assert '其余 7 项' in dialog.locator('#profile-zero-attributes').inner_text()
                            assert not dialog.locator('#profile-attacks').is_visible()
                            dialog.locator('.attack-details summary').click()
                            assert '青竹飞剑' in dialog.locator('#profile-attacks').inner_text()
                            assert '伤害 +14%' in dialog.locator('#profile-attacks').inner_text()
                            dialog.locator('.attack-details summary').click()
                        if key == 'traits':
                            assert '鱼鳞之体' in dialog.locator('#personal-traits').inner_text()
                        dialog.screenshot(path=output / f'{key}-{theme}.png')
                        assert dialog.evaluate('n=>n.scrollWidth<=n.clientWidth+1')
                        if key == 'combat':
                            # A pure physical attack and the split sword strike are alternative sources.
                            page.evaluate("""() => {
                              const player = game.player;
                              const body = {kind:'body',name:'本体出手',elements:[
                                {element:'physical',share:1,bonus:.2,multiplier:1.2}]};
                              PersonPages.combat({...player,attack_preview:[body,...player.attack_preview]},damageNames,percent);
                            }""")
                            assert dialog.locator('#profile-damage-total').inner_text() == '114–120 点'
                            assert summary.locator('[data-attribute=physical] .damage').inner_text() == '0–120'
                            assert summary.locator('[data-attribute=wood] .damage').inner_text() == '0–79.8'
                            assert dialog.locator('.attribute-table').evaluate('n=>n.scrollWidth<=n.clientWidth+1')
                            page.evaluate('PersonPages.combat(game.player,damageNames,percent)')
                    dialog.locator('[data-close-dialog]').click()
                    # Journal prose has no portrait or directory action and supports touch activation.
                    name = page.locator('#history-list .npc-mention').filter(has_text='杜青蘅').last
                    name.scroll_into_view_if_needed()
                    if mobile:
                        name.tap()
                    else:
                        name.hover()
                    card = page.locator('#npc-name-card')
                    card.wait_for(state='visible')
                    assert '采药人' in card.inner_text() and 'preview-friend' not in card.inner_text()
                    for label in ('法宝', '贵重物品', '所修功法', '特质', '青锋灵剑', '器上特质', '锋上凝露', '守命魂灯', '3层', '主修'):
                        assert label in card.inner_text(), label
                    assert '尚未探明' not in card.locator('.npc-belongings').inner_text()
                    page.screenshot(path=output / f'npc-{theme}.png')
                    card.screenshot(path=output / f'engraving-{theme}.png')
                    card.locator('.npc-traits summary').click()
                    assert '青竹飞剑' in card.locator('.npc-trait-entry:visible').inner_text()
                    card.get_by_role('button', name='关闭').click()
                    unknown = page.locator('#history-list .npc-mention').filter(has_text='秦鹤汀').last
                    unknown.focus()
                    assert '青锋灵剑' in card.inner_text() and '守命魂灯' not in card.inner_text()
                    assert '锋上凝露' not in card.inner_text()
                    assert card.locator('.npc-belongings').inner_text().count('尚未探明') == 3
                    page.screenshot(path=output / f'partial-{theme}.png')
                    remote = page.locator('#history-list .npc-mention').filter(has_text='许泊舟').last
                    remote.focus()
                    assert '183' not in card.inner_text() and '灵界' not in card.inner_text()
                    assert card.locator('.npc-belongings').inner_text().count('尚未探明') == 4
                    page.keyboard.press('Escape')
                    assert not card.is_visible()
                    assert not errors, errors
                    page.close()
            finally:
                browser.close()
                http.shutdown()


if __name__ == '__main__':
    main()
