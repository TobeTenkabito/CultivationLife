"""Real player trait controls, persistence and an obsolete wash submission."""
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from playwright.sync_api import sync_playwright
from cultivation_life import server
from cultivation_life.content_registry import ITEM_CATALOG
from cultivation_life.engine import GameEngine
from cultivation_life.traits import mastery
from cultivation_life.models import SectNpc, Technique
from cultivation_life.rules import add_item, learn_technique
from scripts.browser_navigation import navigation_locator, reveal_subpage


def main():
    with tempfile.TemporaryDirectory() as directory:
        engine = GameEngine(ROOT, Path(directory)/"saves")
        view = engine.create_game("试法", "supreme_water","dao",19)
        game = engine._load(view["id"])
        game.pending_event = None
        game.player.divine_sense_rank = 99
        game.player.trait_state = {}
        mastery(game.player,"light:kan")
        learn_technique(game.player, Technique(id="dungeon:test:1", name="渡江步谱", level=3))
        learn_technique(game.player, Technique(id="dungeon:test:0", name="开弓谱", level=2))
        add_item(game.player, "green_bamboo_sword")
        disciple = SectNpc("student", "林清", "", 2, 1, 30, 200, world=game.player.world,
                           location_id=game.player.location_id, combat_artifact_id="soul_lamp")
        sect = next(s for s in game.sects.values() if s.world == game.player.world and s.kind == "sect" and not s.extinct)
        game.player.faction_id = sect.id
        disciple.faction_id = sect.id
        sect.npcs.append(disciple)
        game.player.offspring = [dict(id=disciple.id, name=disciple.name, age=30,
                                     world=disciple.world, cultivation_started=True)]
        game.player.disciples = [game.link_relationship({"id": disciple.id})]
        engine.store.save(game)
        class Handler(server.Handler):
            def log_message(self,*args):
                pass
        with (patch.object(server,"ENGINE",engine), patch.object(ITEM_CATALOG["soul_lamp"], "name", "归魂灯·A"),
              ThreadingHTTPServer(("127.0.0.1",0),Handler) as http):
            threading.Thread(target=http.serve_forever,daemon=True).start()
            try:
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(args=["--disable-gpu"])
                    page=browser.new_page()
                    errors=[]
                    page.on("pageerror",lambda exc: errors.append(str(exc)))
                    page.on("dialog",lambda dialog: dialog.accept())
                    page.goto(f"http://127.0.0.1:{http.server_port}")
                    page.wait_for_function("!!configData")
                    page.evaluate("id=>loadGame(id)",game.id)
                    page.locator(".hud-identity").click()
                    page.locator('[data-profile-page="traits"]').click()
                    panel=page.locator("#personal-traits")
                    assert "鱼鳞之体" in panel.inner_text()
                    generated = panel.locator(".profile-trait").filter(has_text="疏影回身")
                    assert "失去先手" in generated.inner_text() and "渡江步谱" in generated.inner_text()
                    url = f"http://127.0.0.1:{http.server_port}/api/games/{game.id}/trait-config"
                    revision = page.evaluate("game.updated_at")
                    denied = page.request.post(url, data=dict(action="study", key="dungeon:test:0", expected_revision=revision))
                    assert denied.status == 400 and engine.store.load(game.id).updated_at == revision
                    generated.get_by_role("button", name="洗去").click()
                    panel.get_by_role("button", name="重炼 · 渡江步谱").click()
                    generated.wait_for()
                    saved = engine.store.load(game.id)
                    key = saved.player.trait_state["mastery"]["dungeon:test:1"]
                    stale_wash = page.request.post(url, data=dict(action="wash", key=key, expected_revision=revision))
                    assert stale_wash.status == 400 and "已过期" in stale_wash.text()
                    assert engine.store.load(game.id).player.trait_state == saved.player.trait_state
                    panel.locator(".profile-trait").filter(has_text="鱼鳞之体").get_by_role("button",name="洗去").click()
                    page.wait_for_function("!busy && !game.player.trait_state.owned.fish_scales")
                    code=page.evaluate("""async id=>(await fetch('/api/games/'+id+'/trait-config',
                        {method:'POST',headers:{'Content-Type':'application/json'},
                        body:JSON.stringify({action:'wash',key:'fish_scales'})})).status""",game.id)
                    assert code == 400
                    panel.get_by_role("button",name="重炼",exact=False).click()
                    page.wait_for_function("!busy && game.player.trait_state.owned.fish_scales")
                    assert engine.store.load(game.id).player.trait_state["owned"]["fish_scales"] == ["light:kan"]
                    stale = page.request.post(f"http://127.0.0.1:{http.server_port}/api/games/{game.id}/trait-config",
                        data=dict(action="study", key="artifact:green_bamboo_sword", expected_revision="obsolete"))
                    assert stale.status == 400 and "已过期" in stale.text()
                    assert "bamboo_edge" not in engine.store.load(game.id).player.trait_state["owned"]
                    panel.get_by_label("参悟来源").select_option("artifact:green_bamboo_sword")
                    panel.get_by_role("button",name="参悟特质").click()
                    page.wait_for_function("!busy && game.player.trait_state.owned.bamboo_edge")
                    assert "青篁剑骨" in panel.inner_text()
                    assert "青竹飞剑" in panel.locator("div").filter(has=page.get_by_text("紫 · 青篁剑骨",exact=False)).first.get_attribute("title")
                    page.keyboard.press("Escape")
                    navigation_locator(page, "[data-panel-target=npc-development]").click()
                    dialog = page.locator("#npc-development-dialog")
                    dialog.get_by_label("培养方向").select_option("traits")
                    dialog.get_by_label("参悟来源").select_option("artifact:soul_lamp")
                    dialog.get_by_role("button",name="参悟特质").click()
                    page.wait_for_function("!busy && document.querySelector('#npc-development-dialog')?.innerText.includes('洗去守魄灯心')")
                    saved = engine.store.load(game.id)
                    assert next(n for n in saved.sects[sect.id].npcs if n.id == disciple.id).trait_state["owned"]["moon_lamp"] == ["artifact:soul_lamp"]
                    assert "moon_lamp" not in saved.player.trait_state["owned"]
                    def verify_trait(host):
                        summary = host.locator('.npc-traits summary').filter(has_text="守魄灯心").first
                        reveal_subpage(page, summary).click()
                        entry = host.locator('.npc-trait-entry').filter(has_text="守魄灯心").first
                        assert "阴抗提高 12 个百分点" in entry.inner_text()
                        assert "来源 · " + lamp_name in entry.inner_text()

                    lamp_name = ITEM_CATALOG["soul_lamp"].name
                    verify_trait(dialog.locator(".npc-development-profile"))
                    page.keyboard.press("Escape")
                    for panel_id, selector in (("family", '[data-family-member="student"]'),
                                               ("faction", "#faction-roster-list .roster-row"),
                                               ("world-npc", "#world-npc-list .world-npc-row")):
                        navigation_locator(page, f"[data-panel-target={panel_id}]").click()
                        host = page.locator(selector).filter(has_text="林清").first
                        page.wait_for_selector(selector, state="attached", timeout=5000)
                        verify_trait(host)
                        if panel_id == "world-npc":
                            host.get_by_role("button", name="查看林清的人物卡").click()
                            verify_trait(page.locator("#npc-art-dialog"))
                            page.locator("#npc-art-dialog").get_by_role("button", name="关闭").click()
                        page.locator(f"#{panel_id}-toggle").click()
                    navigation_locator(page, "[data-panel-target=relationship]").click()
                    search = page.get_by_label("搜索重要人物")
                    reveal_subpage(page, search).fill("林清")
                    page.locator('.contact-person[data-npc-id="student"]').click()
                    verify_trait(page.locator("#npc-contacts .contact-detail"))
                    verify_trait(page.locator("#relationship-list .relationship-row").filter(has_text="林清"))
                    assert not errors, errors
                    browser.close()
            finally:
                http.shutdown()


if __name__ == "__main__":
    main()
