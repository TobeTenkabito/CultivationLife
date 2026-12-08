"""Run the built launcher in isolated folders, with and without optional DLC."""
import json
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.release_evidence import file_digest, inputs_digest, require
VERSION = runpy.run_path(str(ROOT / "cultivation_life/version.py"))["BASE_GAME_VERSION"]


def verify(with_dlc):
    with tempfile.TemporaryDirectory(prefix=f"exe-{VERSION}-", dir=ROOT / "build") as directory:
        folder = Path(directory).resolve()
        assert folder.is_relative_to((ROOT / "build").resolve())
        shutil.copy2(ROOT / "dist/launcher.exe", folder / "launcher.exe")
        verified_digest = file_digest(folder / 'launcher.exe')
        if with_dlc:
            shutil.copytree(ROOT / "dlc", folder / "dlc")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([str(folder / "launcher.exe"), "--port", str(port), "--no-browser"],
                                   cwd=folder, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(100):
                try:
                    with urllib.request.urlopen(base + "/api/config", timeout=1) as response:
                        config = json.load(response)
                    break
                except (OSError, TimeoutError):
                    time.sleep(.2)
            else:
                raise AssertionError("Packaged server did not start")
            assert config["base_game"]["version"] == VERSION
            if '--society' in sys.argv or '--traits' in sys.argv:
                assert bool(config['extensions']) == with_dlc and all(e['status']=='loaded' for e in config['extensions'])
                def submit(endpoint, **payload):
                    req = urllib.request.Request(base+'/api/games'+endpoint, data=json.dumps(payload).encode(),
                                                 headers={'Content-Type':'application/json'})
                    with urllib.request.urlopen(req, timeout=90) as reply:
                        return json.load(reply)
                player = submit('', name='故人回书', spirit_root='heavenly', path='dao', preset_id='core', seed=342)
                trait_verified = '--traits' in sys.argv
                if trait_verified:
                    repeat = submit('', name='同种再修', spirit_root='heavenly', path='dao', preset_id='core', seed=342)
                    assert isinstance(player['player']['traits'], list)
                    assert player['player']['traits'] == repeat['player']['traits']
                    assert 'traits' in player['player']['attribute_setup']
                    assert all('multiplier' in part for source in player['player']['attack_preview'] for part in source['elements'])
                    assert any({'traits', 'artifacts', 'techniques', 'valuables'} <= set(n.get('known_profile', {}))
                               for n in player['world_npcs'])
                    assets=json.load(urllib.request.urlopen(base+'/api/visual-assets'))['assets']
                    outfits=[row for row in assets.values() if 'hero_actor' in row]
                    assert len(outfits)==(180 if with_dlc else 29)
                    from hashlib import sha256
                    for row in outfits:
                        with urllib.request.urlopen(base+row['file'],timeout=15) as response:
                            assert sha256(response.read()).hexdigest()==row['sha256']
                    for asset in ('person-pages.js', 'person-pages.css', 'npc-mentions.js'):
                        with urllib.request.urlopen(base+'/'+asset, timeout=10) as response:
                            assert response.read() == (ROOT/'web'/asset).read_bytes()
                sent = submit('/'+player['id']+'/dungeon-action', action='ask_location', actor_id='xiang_zhili',
                              world='human', expected_age=player['player']['age'])
                letter = sent['dungeons']['mail'][-1]
                assert letter['unread'] and letter['location_id']=='border_void_watch'
                read = submit('/'+player['id']+'/dungeon-action', action='read_mail', mail_id=letter['id'])
                assert not read['dungeons']['unread']
                upper = submit('', name='诸宗会商', spirit_root='supreme_metal', path='dao', seed=442,
                               custom_start=dict(world='spirit', realm_index=8, layer=1))
                race = upper['race_system']
                assert any(not s['active'] for s in race['races']['woodborn']['supported_factions'])
                seq = race['council_seq']
                meeting = submit('/'+upper['id']+'/race-council', motion='rotate', target='', offer=None,
                                 race=race['player_race'], world='spirit', expected_revision=upper['updated_at'],
                                 sect_vote=None, command_seq=seq, command_id='council-'+str(seq))
                assert meeting['race_system']['races'][race['player_race']]['council']['recent'][-1]['ballots']
                print(f'EXE society checks passed: DLC={with_dlc}',flush=True)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,society_verified=True,trait_verified=trait_verified)
            if '--dungeon-art' in sys.argv:
                from scripts.verify_dungeon_exe import verify_dungeons
                from scripts.verify_update301_exe import verify_update301
                verify_dungeons(base,with_dlc,folder)
                verify_update301(base,with_dlc)
                combat=json.load(urllib.request.urlopen(base+'/assets/pixel/combat/manifest.json'))
                for faction in ('dao','demonic'):
                    for sex in ('male','female'):
                        for clip in combat['actors'][f'{faction}-{sex}']['animations'].values():
                            from hashlib import sha256
                            with urllib.request.urlopen(base+clip['sheet']) as response:
                                assert sha256(response.read()).hexdigest()==clip['sha256']
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,dungeon_art_verified=True)
            if '--techniques' in sys.argv:
                extensions=config.get('extensions', [])
                assert all(row['status']=='loaded' for row in extensions), extensions
                assert bool(extensions)==with_dlc, extensions
                from scripts.verify_technique_exe import verify_techniques
                verify_techniques(base,with_dlc,folder)
                from scripts.verify_dungeon_exe import verify_dungeons
                verify_dungeons(base,with_dlc,folder)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,techniques_verified=True,dungeons_verified=True)
            if '--asura-governance' in sys.argv:
                from scripts.verify_asura_exe import verify_asura
                verify_asura(base,with_dlc,folder)
                from scripts.verify_westward_exe import verify_westward
                verify_westward(base,with_dlc,folder)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,asura_governance_verified=True,westward_verified=True)
            if '--westward' in sys.argv:
                from scripts.verify_westward_exe import verify_westward
                verify_westward(base,with_dlc,folder)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,westward_verified=True)
            if '--body-ui' in sys.argv:
                from scripts.verify_body_ui_exe import verify_body_ui
                verify_body_ui(base,with_dlc,folder)
                from scripts.verify_upper_social_exe import verify_upper_social
                verify_upper_social(base,with_dlc,folder)
                from scripts.verify_npc_development_exe import verify_npc_development
                verify_npc_development(base,with_dlc,folder)
                from scripts.verify_mentorship_exe import verify_mentorship
                verify_mentorship(base,with_dlc,folder)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,body_ui_verified=True,upper_social_verified=True,npc_development_verified=True,mentorship_verified=True)
            if '--immortal' in sys.argv:
                from scripts.verify_immortal_exe import verify_immortal
                verify_immortal(base,with_dlc,folder)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,immortal_verified=True)
            if '--tutorial' in sys.argv:
                from scripts.verify_tutorial_exe import verify_tutorial
                verify_tutorial(base,with_dlc,folder)
                if '--performance' in sys.argv:
                    from scripts.verify_authored_exe import verify_authored
                    verify_authored(base,with_dlc)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,tutorial_verified=True,handbook_verified=True,authored_verified='--performance' in sys.argv)
            if '--heavens' in sys.argv:
                from scripts.verify_heavens_exe import verify_heavens
                verify_heavens(base, with_dlc, folder)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,heavens_verified=True)
            if '--soul-lifecycle' in sys.argv:
                from scripts.verify_soul_exe import verify_soul
                verify_soul(base, with_dlc, folder)
                from scripts.verify_holiday_exe import verify_holiday
                verify_holiday(base)
                from scripts.verify_frontier_exe import verify_frontier
                verify_frontier(base)
                from scripts.verify_tide_exe import verify_tide
                verify_tide(base,folder)
                from scripts.verify_hunt_exe import verify_hunt
                verify_hunt(base)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,soul_verified=True,holiday_verified=True,frontier_verified=True,tide_verified=True,hunt_verified=True)
            if '--authored' in sys.argv:
                from scripts.verify_authored_exe import verify_authored
                verify_authored(base, with_dlc)
                return dict(with_dlc=with_dlc,exe_sha256=verified_digest,base_version=VERSION,authored_verified=True)
            if '--update301' in sys.argv:
                from scripts.verify_update301_exe import verify_update301
                verify_update301(base, with_dlc)
                return dict(with_dlc=with_dlc, exe_sha256=verified_digest, base_version=VERSION, update301_verified=True)
            world_doc = json.loads((ROOT / 'content/world.json').read_text(encoding='utf-8'))
            assert config["worlds"] == world_doc['systems']['world_names']
            assert all(x["status"] == "loaded" for x in config["extensions"])
            assert len(config["extensions"]) == (len(list((ROOT/'dlc').glob('*/manifest.json'))) if with_dlc else 0)
            with urllib.request.urlopen(base + '/api/achievements', timeout=5) as response:
                catalog = {row['id']: row for row in json.load(response)['achievements']}
            assert {'cultivation_upper_immortal', 'cultivation_upper_daluo', 'cultivation_voisinage_perfected',
                    'cultivation_asura_king', 'cultivation_nether_delegate', 'cultivation_reincarnation_envoy'} <= catalog.keys()
            for key, source in {'monster_true_form_confirmed': 'official.monster-bloodlines',
                                'ghost_soul_form_confirmed': 'official.ghost-reincarnation',
                                'asura_natal_manifestation': 'official.asura-manifestation'}.items():
                assert (key in catalog) == with_dlc
                if with_dlc:
                    assert catalog[key]['source']['id'] == source
            for asset in ('map-artwork-data.js', 'map-artwork.js', 'map-camera.js', 'map-input.js', *[f'assets/maps/{w}.svg' for w in ('human','demon','spirit','true_demon','monster_realm','phantom_underworld','hell','celestial','asura','nether','reincarnation')], 'map-scene.js', 'map-atlas.js', 'map-atlas.css', 'map-layouts.js', 'trial-site-panel.js', 'trial-site-panel.css', 'local-economy.js', 'local-economy.css', 'local-market-search-worker.js', 'monster-civilizations.js', 'monster-civilizations.css', 'organization-finance.js', 'organization-heritage.js', 'navigation.js', 'custom-start.js', 'custom-start.css', 'caravan-map.js', 'organization-depot.js', 'war-logistics.js', 'war-logistics.css', 'heavens-atlas.js', 'debug-heavens.js', 'heavens-incidents.js', 'heavens-panel.js', 'heavens-panel.css', 'heavens-campaign.js', 'asura-court-panel.js', 'asura-court-panel.css', 'asura-panel.js', 'asura-meridians.js', 'asura-panel.css', 'upper-energy.js', 'upper-energy.css', 'puppet-workshop.js', 'meridian-atlas.js', 'meridian-atlas.css', 'assets/asura-anatomy.png', 'assets/immortal-anatomy.png'):
                with urllib.request.urlopen(base + '/' + asset, timeout=5) as response:
                    assert response.read() == (ROOT/'web'/asset).read_bytes()
            for theme in 'abdf':
                with urllib.request.urlopen(base + f'/themes/{theme}.css', timeout=5) as response:
                    assert f'data-theme={theme}'.encode() in response.read()
            for asset in ('strategic-war-panel.js','strategic-war-panel.css'):
                with urllib.request.urlopen(base+'/'+asset,timeout=5) as response:
                    assert response.read()==(ROOT/'web'/asset).read_bytes()
            with urllib.request.urlopen(base + '/theme-manager.js', timeout=5) as response:
                assert b'window.GameThemes' in response.read()
            for asset in ['upper-institution-panel.js', 'upper-voisinage-panel.js', 'immortal-economy-panel.js', 'handbook-content.js', 'tutorial-steps.js', 'tutorial.js', 'tutorial-content.js', 'tutorial.css', 'combat-plan-panel.js', 'doctrine-panel.js', 'doctrine-panel.css', 'theme-manager.js', 'index.html', 'ui-panels.js', 'save-transfer.js', 'save-transfer.css', 'theme-composition.js', 'themes/composition.css', 'themes/landscape.svg', 'family-panel.js', 'guixu-panel.js', 'app.js', 'map-directory.js', 'panels.css', 'buddhist-panel.js', 'buddhist-panel.css', 'buddhist-wish.js']:
                with urllib.request.urlopen(base + '/' + asset, timeout=5) as response:
                    assert response.read() == (ROOT / 'web' / asset).read_bytes()
            request = urllib.request.Request(base + '/api/ui-preferences', method='POST',
                data=b'{"theme":"f","reduced_motion":true}', headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=5) as response:
                assert json.load(response) == {'theme':'f','reduced_motion':True,'pixel_art':False}
            assert json.loads((folder / 'data/ui_preferences.json').read_text())['theme'] == 'f'
            with urllib.request.urlopen(base + '/api/ui-preferences', timeout=5) as response:
                assert json.load(response)['reduced_motion'] is True
            request = urllib.request.Request(base + "/api/games", method="POST",
                data=json.dumps({"name": "打包验收", "spirit_root": "heavenly", "path": "dao", "seed": 134,
                                 "preset_id": "core"}).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=20) as response:
                game = json.load(response)
            assert game['trial_site']['enabled'] == with_dlc
            assert game['trial_site']['available'] == with_dlc
            if with_dlc:
                assert game['trial_site']['total'] == 7
            assert len(game['heavens']['incidents']) == 2
            assert len(game['heavens']['anomalies']) == len(game['heavens']['conflicts']) == 2
            assert game['heavens']['sites'] == []
            assert {r['world'] for r in game['heavens']['incidents']} == {'human','demon'}
            assert "exchange_system" in game and game["natal_artifact"]["visible"]
            from scripts.verify_world_life import verify_world_life
            verify_world_life(base, folder)
            from scripts.verify_true_forms import verify_true_forms
            verify_true_forms(base, folder, with_dlc)
            def transfer(operation, payload):
                request = urllib.request.Request(base + '/api/save-transfer/' + operation, method='POST',
                    data=json.dumps(payload).encode(), headers={'Content-Type':'application/json'})
                with urllib.request.urlopen(request, timeout=30) as response:
                    return json.load(response)
            snapshot_file = folder/'data/saves'/f"{game['id']}.json"
            original = json.loads(snapshot_file.read_bytes())
            exported = transfer('export', {'id':game['id']})
            preview = transfer('preview', {'payload':exported['payload']})
            assert preview['existing_hash']
            transfer('import', {'payload':exported['payload'], 'existing_hash':preview['existing_hash']})
            assert json.loads(snapshot_file.read_bytes()) == original
            assert next(i for i in game['player']['inventory'] if i['id']=='qilin_blessing_elixir')['quantity']==1
            assert game['family']['intrigue_enabled']==with_dlc
            assert game["tianji_artifacts"]["available"] == with_dlc
            assert len(game["merchant_system"]["alliances"]) == 3
            assert all(row['id'] != 'xuanji' for row in game['merchant_system']['alliances'])
            local = next(row for row in game["merchant_system"]["alliances"] if row["local_site"])
            request = urllib.request.Request(base + f"/api/games/{game['id']}/merchant-action", method="POST",
                data=json.dumps({"action": "join", "alliance_id": local["id"]}).encode(),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=20) as response:
                joined = json.load(response)
            assert joined["merchant_system"]["membership"]["alliance_id"] == local["id"]
            owned = next(row for row in joined['merchant_system']['alliances'] if row['member'])
            assert [row['world'] for row in owned['catalog'] if not row.get('intel_only')] == ['human']
            assert 'guixu_canghai_equipment_01' not in {row['id'] for row in owned['catalog'][0]['items']}
            assert 'qilin_blessing_elixir' not in {row['id'] for row in owned['catalog'][0]['items']}
            assert owned['catalog'][0]['weapon_tiers'] == [1,2,3,4,5]
            def post(operation, payload):
                request = urllib.request.Request(base + f"/api/games/{game['id']}/{operation}", method="POST",
                    data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=30) as response:
                    return json.load(response)
            economy = joined['map']['economy']
            item = next(row for row in economy['rows'] if row['stock'] >= 1
                        and row['quotes']['1']['buy']['total'] <= joined['market']['spirit_stones'])
            traded = post('local-market-trade', dict(market_id=economy['market_id'], revision=economy['revision'],
                item_id=item['id'], side='buy', quantity=1, total=item['quotes']['1']['buy']['total']))
            bought = next(row for row in traded['map']['economy']['rows'] if row['id'] == item['id'])
            assert bought['held'] == item['held'] + 1 and bought['stock'] == item['stock'] - 1
            sold = post('local-market-trade', dict(market_id=economy['market_id'], revision=traded['map']['economy']['revision'],
                item_id=item['id'], side='sell', quantity=1, total=bought['quotes']['1']['sell']['total']))
            assert next(row for row in sold['map']['economy']['rows'] if row['id'] == item['id'])['held'] == item['held']
            assert any(row['caravans'] for row in sold['merchant_system']['alliances'])
            freight_raw = json.loads(snapshot_file.read_bytes())
            freight_raw['pending_event'] = None
            freight_raw['settings']['silent_events'] = True
            snapshot_file.write_text(json.dumps(freight_raw,ensure_ascii=False),encoding='utf-8')
            advanced_freight = post('advance', {'action':'rest','years':1})
            freight_raw = json.loads(snapshot_file.read_bytes())
            transport = freight_raw['economy_v2']['transport']['worlds']['human']
            assert transport['last_year'] == freight_raw['player']['age']
            assert any(row['investment'] > 0 for row in transport['fleets'].values())
            assert all(row['world'] == 'human' for row in transport['fleets'].values())
            organizations = freight_raw['economy_v2']['organizations']
            assert organizations and any(row['produced'] > 0 for row in organizations.values())
            # Content-declared autonomous small sects may aggregate five years;
            # every other organization, player authority and war stays annual.
            definitions = {r['id']:r for r in json.loads((ROOT/'content/factions.json').read_text(encoding='utf-8'))['factions']}
            if with_dlc:
                for path in (ROOT/'dlc').glob('*/content/factions.json'):
                    definitions.update({r['id']:r for r in json.loads(path.read_text(encoding='utf-8')).get('factions',[])})
            for row in organizations.values():
                identity = row['identity']
                interval = definitions.get(identity,{}).get('npc_economy',{}).get('settlement_years',1) if row['kind']=='sect' else 1
                entity = freight_raw.get('sects',{}).get(identity,{})
                controlled = freight_raw['intrigue_state'].get('factions',{}).get(f"sect:{identity}",{}).get('controller_id')=='player'
                fighting = any(w.get('kind')=='sect' and w.get('world')==row['world'] and w.get('status') in {'active','peace_ready'}
                    and identity in {w.get('attacker_id'),w.get('defender_id'),*(r['id'] for side in ('attacker','defender') for r in w.get('coalitions',{}).get(side,[]))}
                    for w in freight_raw.get('wars',[]))
                if freight_raw['player'].get('faction_id')==identity or entity.get('founded_by_player') or controlled or fighting:
                    interval=1
                assert 0 <= freight_raw['player']['age']-row['last_year'] < min(5,interval), row
            assert not any(key.startswith('organization:') for key in freight_raw['economy_v2']['accounts'])
            with urllib.request.urlopen(base + '/organization-finance.js', timeout=5) as response:
                assert b'renderOrganizationFinance' in response.read()
            with urllib.request.urlopen(base + '/fleet-network-panel.js', timeout=5) as response:
                assert b'FleetNetworkPanel' in response.read()
            assert advanced_freight['personal_economy']['balance'] == advanced_freight['market']['spirit_stones']
            assert any(f['owner_kind'] == 'independent' for f in transport['fleets'].values())
            assert all(a['capacity'] >= 3 for a in advanced_freight['fleet_network']['alliances'])
            from scripts.verify_economy_expansion import verify_economy_expansion
            verify_economy_expansion(base, folder)
            from scripts.verify_economy_enterprises import verify_economy_enterprises
            verify_economy_enterprises(base, folder)
            from scripts.verify_economy_governance import verify_economy_governance
            verify_economy_governance(base, folder)
            from scripts.verify_economy_trust import verify_economy_trust
            verify_economy_trust(base, folder)
            from scripts.verify_bugfix_2135 import verify_bugfix
            verify_bugfix(base, folder)
            from scripts.verify_followup_2136 import verify_followup
            verify_followup(base, folder, with_dlc)
            from scripts.verify_war_logistics import verify_war_logistics
            verify_war_logistics(base, folder)
            from scripts.verify_custom_start import verify_custom_start
            verify_custom_start(base, with_dlc)
            consumed = post('use-item', {'item_id':'qilin_blessing_elixir'})
            assert consumed['player']['guaranteed_progeny']
            assert not any(i['id']=='qilin_blessing_elixir' for i in consumed['player']['inventory'])
            quote = post("merchant-preview", {"alliance_id": local["id"], "kind": "weapon", "material_tier": 1, "mold_id": "mirror"})
            assert quote["spec"]["mold"]["id"] == "mirror" and quote["commission_version"] == 3
            quote = post("merchant-preview", {"alliance_id": local["id"], "kind": "formation", "material_tier": 1})
            assert len(quote["spec"]["profile"]["metrics"]) == 6
            quote = post('merchant-preview', {'alliance_id':local['id'], 'kind':'formation', 'stars':5,
                                              'material_tier':2, 'metric_maxima':{'kill':0}})
            assert quote['spec']['profile']['metrics']['kill'] == 0 and quote['spec']['spare_material_count'] == 4
            quote = post('merchant-preview', {'alliance_id':local['id'], 'kind':'weapon', 'stars':5, 'material_tier':2})
            assert quote['spec']['quality'] == 'legendary'
            try:
                post('merchant-preview', {'alliance_id':local['id'], 'kind':'weapon', 'source_world':'spirit'})
                raise AssertionError('Unlinked world must be rejected')
            except urllib.error.HTTPError as error:
                assert error.code == 400
            try:
                post("merchant-debug-hq", {"alliance_id": local["id"]})
                raise AssertionError("Debug endpoint must be disabled by default")
            except urllib.error.HTTPError as error:
                assert error.code == 404
            (folder / "game_config.txt").write_text("Debug=True\n", encoding="utf-8")
            from cultivation_life.debug.client import DebugClient
            client = DebugClient(base)
            source_before = snapshot_file.read_bytes()
            session = client.call('debug start', game_id=game['id'])['data']['session_id']
            result = client.call('merchant debug hq', {'alliance_id': local['id']},
                session_id=session, expected_revision=0, request_key='release-hq')
            assert client.call('state get', {'pointer': '/merchant_state/membership/rank'}, session_id=session)['data'] == 2
            tools = {row['name']: row for row in client.tools()}
            from cultivation_life.debug.commands import build_registry
            expected_tools = {'cultivation_' + row['name'].replace(' ', '_') for row in build_registry().catalog()}
            assert set(tools) == expected_tools and 'cultivation_custom_lineage_prepare' in tools
            assert 'cultivation_spatial_action' in tools and 'cultivation_talisman_action' in tools
            if with_dlc:
                client.call('tianji reveal all', session_id=session,
                    expected_revision=result['revision'], request_key='release-tianji')
                knowledge = client.call('state get', {'pointer': '/tianji_state/knowledge'}, session_id=session)['data']
                assert knowledge and all(value == 5 for value in knowledge.values())
            heavens = client.call('heavens inspect', session_id=session)
            assert len(heavens['data']['view']['incidents']) == 2
            heavens_args = {'action': 'configure', 'options': {'watch': False}}
            checked = client.call('heavens act', heavens_args, session_id=session,
                                  expected_revision=heavens['revision'], request_key='release-heavens')
            assert checked['data']['heavens']['watch'] is False
            assert client.call('heavens act', heavens_args, session_id=session,
                               expected_revision=heavens['revision'], request_key='release-heavens')['replayed']
            assert snapshot_file.read_bytes() == source_before
            (folder / 'game_config.txt').write_text('Debug=False\n', encoding='utf-8')
            with urllib.request.urlopen(base + "/merchant-commission-panel.js", timeout=5) as response:
                assert b"MerchantCommissionForm" in response.read()
            with urllib.request.urlopen(base + "/merchant-panel.js", timeout=5) as response:
                assert b"merchant-progress-log" in response.read()
            with urllib.request.urlopen(base + '/style.css', timeout=5) as response:
                assert b'button, input[type="button"], input[type="submit"]' in response.read()
            with urllib.request.urlopen(base + "/app.js", timeout=5) as response:
                assert b"function renderExchange" in response.read()
            with urllib.request.urlopen(base + '/map-directory.js', timeout=5) as response:
                assert b'window.MapDirectory' in response.read()
            assert all('境界序号' not in row.get('warning', '') for row in game['map']['locations'])
            assert any(row.get('factions') for row in game['map']['locations'])
            assert 'routes' in game['world_travel']
            request = urllib.request.Request(base + '/api/games', method='POST',
                data=json.dumps({'name':'剑诀验收','preset_id':'nascent','seed':1410}).encode(),
                headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=20) as response:
                nascent = json.load(response)
            sword = next(row for row in nascent['player']['known_techniques'] if row['id']=='TECH_COMMON_GUI')
            assert sword['base_combat_bonus']==5000 and sword['growth_name']=='战斗'
            assert sword['next_level_gains']['combat_bonus']>0
            request = urllib.request.Request(base + '/api/games', method='POST',
                data=json.dumps({'name':'照尘验收','spirit_root':'supreme_wood','path':'buddhist','seed':1420}).encode(),
                headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=20) as response:
                buddhist = json.load(response)
            assert buddhist['buddhist_system']['available'] == with_dlc
            if with_dlc:
                assert len(buddhist['buddhist_system']['blessings']) == 6
            # Verify a base-game upper-world entry and content against the executable's own API.
            save_path = folder / 'data/saves' / f"{buddhist['id']}.json"
            saved = json.loads(save_path.read_text(encoding='utf-8'))
            map_worlds = json.loads((ROOT/'content/maps.json').read_text(encoding='utf-8'))['worlds']
            saved['player'].update(world='hell', location_id=map_worlds['hell']['default'], realm_index=8, layer=9,
                                   opportunity=1e12, hp=1e12, mp=1e12)
            saved['pending_event'] = None
            save_path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
            request = urllib.request.Request(base + f"/api/games/{buddhist['id']}/celestial-ascension", method='POST',
                                             data=b'{}', headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=20) as response:
                json.load(response)
            trial_saved = json.loads(save_path.read_text(encoding='utf-8'))
            assert trial_saved['active_trial']['destination'] == 'reincarnation'
            assert trial_saved['active_trial']['event_ids'][0].startswith('EVT_BUDDHIST_' if with_dlc else 'EVT_REINCARNATION_')
            trial_saved['active_trial'] = None; trial_saved['pending_event'] = None
            trial_saved['player'].update(world='reincarnation', location_id='reincarnation_well', realm_index=9, layer=1)
            save_path.write_text(json.dumps(trial_saved, ensure_ascii=False), encoding='utf-8')
            with urllib.request.urlopen(base + f"/api/games/{buddhist['id']}", timeout=20) as response:
                upper = json.load(response)
            assert len(upper['map']['locations']) == 28
            assert any(row.get('factions') for row in upper['map']['locations'])
            assert upper['buddhist_system']['available'] == with_dlc
            for world, path in [('asura','demonic'), ('nether','monster'), ('reincarnation','ghost')]:
                saved = json.loads(save_path.read_text(encoding='utf-8'))
                saved['active_trial'] = None
                saved['pending_event'] = None
                saved['player'].update(world=world, path=path, location_id=map_worlds[world]['default'],
                                       realm_index=9, layer=1, opportunity=1e12)
                saved['player']['inventory'].append({'id':'spirit_stone','name':'灵石','quantity':1000000})
                save_path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
                with urllib.request.urlopen(base + f"/api/games/{buddhist['id']}", timeout=20) as response:
                    upper = json.load(response)
                if world == 'asura' and with_dlc:
                    assert upper['player']['opportunity_unbounded']
                    assert upper['player']['opportunity'] == 1e12
                else:
                    assert not upper['player']['opportunity_unbounded']
                    assert upper['player']['opportunity'] == upper['player']['opportunity_required']
                assert upper['market']['realm_index'] == 9
                if not (world == 'asura' and with_dlc):
                    assert upper['breakthrough']['kind'] == ('major' if path=='monster' and with_dlc else 'minor')
                if path=='ghost':
                    assert upper['ghost_system']['available'] == with_dlc
                if path=='monster':
                    assert ('血脉' in upper['breakthrough']['action_label']) == with_dlc
                if world == 'asura' and with_dlc:
                    assert upper['asura']['available'] and not upper['upper_voisinages']['available']
                else:
                    assert upper['upper_voisinages']['available']
                    field = upper['upper_voisinages']['rows'][0]
                    request = urllib.request.Request(base + f"/api/games/{buddhist['id']}/upper-voisinage", method='POST',
                        data=json.dumps({'action':'train','voisinage_id':field['id']}).encode(),
                        headers={'Content-Type':'application/json'})
                    with urllib.request.urlopen(request, timeout=20) as response:
                        trained = json.load(response)
                    assert trained['upper_voisinages']['rows'][0]['level'] == 1
                    assert trained['upper_voisinages']['rows'][0]['active']
                request = urllib.request.Request(base + '/api/games', method='POST',
                    data=json.dumps({'name':'三界本体开局','preset_id':world+'_upper','seed':1530,'monster_species_id':'serpent'}).encode(),
                    headers={'Content-Type':'application/json'})
                with urllib.request.urlopen(request,timeout=20) as response:
                    native=json.load(response)
                assert native['player']['world']==world and native['player']['path']==path
                assert native['upper_institution']['local'] and not native['upper_institution']['joined']
                if world == 'asura' and with_dlc:
                    assert native['asura']['available'] and native['asura'].get('conversion', 0) == 0
                else:
                    assert native['upper_voisinages']['rows'][0]['active'] and native['aperture']['current']==600
                if world=='nether':
                    assert native['monster_bloodline']['available']==with_dlc
                    if with_dlc:
                        assert len(native['monster_bloodline']['history'])>=10
                request = urllib.request.Request(base + f"/api/games/{native['id']}/upper-institution",method='POST',
                    data=b'{"action":"join"}',headers={'Content-Type':'application/json'})
                with urllib.request.urlopen(request,timeout=20) as response:
                    joined=json.load(response)
                assert joined['upper_institution']['joined'] and joined['upper_institution']['discount']>0
                if world == 'asura':
                    assert len(joined['upper_institution']['court']['seats']) == 5
                    native_path = folder/'data/saves'/f"{native['id']}.json"
                    raw = json.loads(native_path.read_bytes())
                    raw['player']['realm_index'] = 12
                    raw['upper_institutions']['asura'].update(earned=10000, merit=10000, regard=100)
                    native_path.write_text(json.dumps(raw,ensure_ascii=False),encoding='utf-8')
                    for _ in range(5):
                        request = urllib.request.Request(base+f"/api/games/{native['id']}/upper-institution", method='POST',
                            data=b'{"action":"promote"}', headers={'Content-Type':'application/json'})
                        with urllib.request.urlopen(request,timeout=20) as response:
                            crowned = json.load(response)
                    assert crowned['upper_institution']['court']['king']
                    request = urllib.request.Request(base+f"/api/games/{native['id']}/upper-institution", method='POST',
                        data=b'{"action":"appoint","target_id":"treasury:asura_royal_court_1"}', headers={'Content-Type':'application/json'})
                    with urllib.request.urlopen(request,timeout=20) as response:
                        appointed = json.load(response)
                    assert appointed['upper_institution']['court']['offices']['treasury'] == 'asura_royal_court_1'
            request = urllib.request.Request(base + '/api/games', method='POST',
                data=json.dumps({'name':'仙躯打包验收','preset_id':'true_immortal','seed':1460}).encode(),
                headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=20) as response:
                immortal = json.load(response)
            assert immortal['player']['time_unit_years'] == 100
            assert immortal['aperture']['current'] == 300
            assert immortal['player']['body_training'] == 100
            assert immortal['map']['teleport']['arrays']
            assert len(immortal['doctrines']['veins']['names']) == 27
            assert immortal['player']['opportunity_unbounded']
            assert 'immortal_traces' in immortal['player']
            assert set(immortal['player']['intrinsic_resources']) == {'hp','mp'}
            assert immortal['doctrines']['veins']['total'] == 27
            assert immortal['doctrines']['veins']['trace_chance'] == .15
            assert immortal['doctrines']['immortal_body']['required_training'] == 100
            assert immortal['doctrines']['immortal_body']['golden_light_level'] == 20
            assert len(immortal['doctrines']['immortal_body']['manuals']) >= 1
            # Verify the new base crafting path even when all optional DLC are absent.
            forge_path = folder/'data/saves'/f"{immortal['id']}.json"
            raw = json.loads(forge_path.read_bytes())
            parts = ['puppet_celestial_9_core_array','puppet_celestial_9_shell_bird','puppet_celestial_9_energy_crystal']
            raw['player']['inventory'].extend(dict(id=id_,name=id_,quantity=1) for id_ in parts)
            raw['player']['opportunity']=1e12
            raw['player']['divine_sense_rank']=180
            raw['pending_event']=None
            forge_path.write_text(json.dumps(raw,ensure_ascii=False),encoding='utf-8')
            def post_forge(operation,payload):
                if operation=='owned-training':
                    with urllib.request.urlopen(base+f"/api/games/{immortal['id']}",timeout=30) as response:
                        payload={**payload,'expected_revision':json.load(response)['updated_at']}
                req=urllib.request.Request(base+f"/api/games/{immortal['id']}/"+operation,method='POST',
                    data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
                try:
                    with urllib.request.urlopen(req,timeout=30) as response:return json.load(response)
                except urllib.error.HTTPError as error:
                    raise RuntimeError(f'{operation}: HTTP {error.code}: {error.read().decode()}') from error
            payload=dict(form='bird',core=parts[0],shell=parts[1],energy=parts[2])
            predicted=post_forge('puppet-preview',payload)
            forged=post_forge('craft-puppet',payload)
            puppet=forged['demonic_system']['puppets'][-1]
            assert puppet['combat_power']==predicted['combat_power'] and puppet['form']=='bird'
            trained=post_forge('owned-training',dict(target_id=puppet['id'],kind='puppet',axis='sense',batches=1))
            assert trained['demonic_system']['puppets'][-1]['divine_sense_rank']>puppet['divine_sense_rank']
            quiet=post_forge('settings',dict(setting='silent_events',enabled=True))
            assert quiet['settings']['silent_events']
            assert len(quiet['market']['puppet_material_offers'])==12
            from scripts.verify_organizations import verify_organizations
            verify_organizations(base,folder)
            from scripts.verify_strategic_war import verify_strategic_war
            verify_strategic_war(base,folder,with_dlc)
            from scripts.verify_natal_materials import verify_natal_materials
            verify_natal_materials(base,folder)
            from scripts.verify_upper_teachings import verify_upper_teachings
            verify_upper_teachings(base,folder,with_dlc)
            from scripts.verify_common_techniques import verify_common_techniques
            verify_common_techniques(base,folder)
            from scripts.verify_secret_arts import verify_secret_arts
            verify_secret_arts(base,folder)
            from scripts.verify_common_goods import verify_common_goods
            verify_common_goods(base,folder)
            from scripts.verify_regional_calendar import verify_regional_calendar
            verify_regional_calendar(base,folder,with_dlc)
            from scripts.verify_buildings_exe import verify as verify_buildings
            buildings_verified=verify_buildings(base,folder)
            from scripts.verify_building_visits_exe import verify as verify_visits
            visits_verified=verify_visits(base,folder,with_dlc)
            from scripts.verify_building_visits_exe import verify_management
            management_verified=verify_management(base,folder)
            print(f"EXE verified: DLC={with_dlc}, version={config['base_game']['version']}, worlds={len(config['worlds'])}, buildings={buildings_verified}")
            return {'with_dlc': with_dlc, 'exe_sha256': verified_digest, 'buildings_verified':buildings_verified,'building_visits_verified':visits_verified,'city_management_verified':management_verified,
                    'base_version': config['base_game']['version']}
        finally:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
            process.wait(timeout=10)
            time.sleep(.3)


def main():
    require(__debug__, 'EXE verification must run without Python -O')
    receipt = ROOT / f'build/exe-{VERSION.replace(".", "")}-verification.json'
    receipt.unlink(missing_ok=True)
    inputs_before = inputs_digest(ROOT)
    cases = [verify(False), verify(True)]
    digest = file_digest(ROOT / 'dist/launcher.exe')
    require(all(case['exe_sha256'] == digest for case in cases), 'Executable changed during verification')
    require(inputs_digest(ROOT) == inputs_before, 'Release inputs changed during verification')
    document = {'schema_version': 1, 'base_version': VERSION, 'exe_sha256': digest,
                'inputs_sha256': inputs_before, 'cases': cases}
    temporary = receipt.with_suffix('.tmp')
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(receipt)


if __name__ == "__main__":
    main()
