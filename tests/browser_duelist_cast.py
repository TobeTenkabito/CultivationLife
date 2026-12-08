"""Exercise the public spell atlas from both teams and hold each painted defeat."""
import json
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(ROOT/'web')))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(reduced_motion='reduce')
            from cultivation_life.visual_assets import public_catalog, extension_asset
            packages=[dict(id=json.loads(p.read_bytes())['id'],status='loaded') for p in (ROOT/'dlc').glob('*/manifest.json')]
            registry=public_catalog(ROOT,packages)
            page.route('**/api/visual-assets', lambda route: route.fulfill(json=registry))
            from urllib.parse import urlsplit
            page.route('**/extension-assets/**',lambda route:route.fulfill(path=extension_asset(
                ROOT,ROOT,packages,urlsplit(route.request.url).path)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('!!window.CombatReplay && !!window.SharedSpells')
            result = page.evaluate('''async () => {
              const base=await (await fetch('/assets/pixel/combat/manifest.json')).json();
              const extra=await (await fetch('/assets/pixel/duel-art/manifest.json')).json();
              Object.assign(base.actors,extra.actors);
              const image=await createImageBitmap(await (await fetch(SharedSpells.sheet)).blob());
              const canvas=document.createElement('canvas');canvas.width=500;canvas.height=220;
              const c=canvas.getContext('2d',{willReadFrequently:true});
              const member=(id,asset)=>({id,asset,name:id,weight:1});
              const roster=[member('player','dao-male'),member('ally','companion-male'),
                member('caster','duelist-silk-fan'),member('foe','dao-1-m')];
              const events=roster.flatMap(({id})=>[0,1].map(round=>({round,owner:id,event:'paid',technique:'test-lightning',
                name:round?'紫电分岔':'冰棱破空',amount:1})));
              const report={outcome:'victory',visual:{schema_version:2,hero:'dao-male',enemy:'duelist-silk-fan',
                teams:{hero:roster.slice(0,2),npc:roster.slice(2)}},player_combat_state_max:100,enemy_combat_state_max:100,
                player_combat_state:80,enemy_combat_state:80,rounds:[{round:1,initiative:'enemy',player_combat_state:80,
                enemy_combat_state:80,ordinary_exchange:{opening:[100,100],before:[100,100],after:[80,80]},
                voisinage:{technique_effects:{events}}}]};
              const plan=CombatReplay.build(report,base),hashes=[];
              for (const round of plan.rounds) {
                if(round.castKey!=='紫电分岔')throw Error('Receipt lost for '+round.side+round.actorIndex);
                const dir=round.side==='hero'?1:-1, x=dir===1?90:410;
                c.clearRect(0,0,500,220);
                const time=round.contacts[0]-.16;
                SharedSpells.draw({scale:1,projectile:canvas},{attacker:{hand:[x,110],dir},contact:250,hitY:110},
                  {time,round},{context:()=>c,projectClip:(ctx,m,s,fn)=>fn(),image:()=>image});
                const pixels=c.getImageData(0,0,500,220).data;
                const sum=pixels.reduce((n,v,i)=>n+(i%4===3?v:0),0);
                if(!sum)throw Error('Missing spell for '+round.side+round.actorIndex);
                hashes.push(sum);
              }
              if(hashes.length!==4||new Set(hashes).size!==1)throw Error('Inconsistent casting by participant');
              document.documentElement.dataset.visual='pixel';
              if(!CombatReplay.sync(report,true))throw Error('Replay mount failed');
              const ready=document.querySelector('[data-combat-replay]');
              for(let i=0;i<300&&ready.disabled;i++)await new Promise(resolve=>setTimeout(resolve,40));
              if(ready.disabled)throw Error('Failed to load roster and shared atlas');
              const proto=CanvasRenderingContext2D.prototype,original=proto.drawImage;
              let paint=[];
              proto.drawImage=function(source,...args){
                if(source instanceof ImageBitmap && source.width===384 && source.height===1920)paint.push(args[1]);
                return original.call(this,source,...args);
              };
              try{
                for(const round of plan.rounds){
                  paint=[];CombatReplay.seek(round.contacts[0]-.16);
                  if(!paint.includes(6*96))throw Error('Missing shared atlas in battle playback for '+round.side+round.actorIndex);
                }
              }finally{proto.drawImage=original;CombatReplay.close()}
              const approved=Object.values((await PixelLibrary.ensure()).assets).filter(r=>r.hero_actor);
              if(approved.length!==180)throw Error('Incomplete hero wardrobe');
              for(const art of approved){
                const v={...report.visual,hero:art.hero_actor,hero_form:art.hero_form};
                const {A}=await CombatReplay.loadCatalog(v);
                const clips=A.actors[v.hero].animations;
                if(Object.values(clips).some(g=>g.sheet!==art.file)||clips.defeat.rects.slice(-1)[0]!==art.rects[5])
                  throw Error('Incorrect costume or defeat: '+art.hero_form);
              }
              const lost={...report,outcome:'defeat'};
              const end=CombatReplay.build(lost,base);
              CombatReplay.sync(lost,true);
              for(let i=0;i<300&&ready.disabled;i++)await new Promise(resolve=>setTimeout(resolve,40));
              const keyframes=[];
              proto.drawImage=function(source,...args){
                if(source instanceof ImageBitmap&&source.width===1728)keyframes.push(Math.floor(args[0]/288));
                return original.call(this,source,...args);
              };
              try{
                for(const part of [0,.32,.99])CombatReplay.seek(end.defeat.start+end.defeat.duration*part);
                if(![3,4,5].every(k=>keyframes.includes(k)))throw Error('Missing painted hero fall: '+keyframes);
              }finally{proto.drawImage=original;CombatReplay.close()}
              for (const [id,actor] of Object.entries(extra.actors)) {
                const member=report.visual.teams.npc[0];member.asset=report.visual.enemy=id;
                const p=CombatReplay.build(report,base);
                if(CombatReplay.sample(p,p.duration).teams.npc[0].mode!=='defeat')throw Error(id);
                const clip=actor.animations.defeat;
                const sheet=await createImageBitmap(await (await fetch(clip.sheet)).blob());
                const seen=new Set();
                for(const i of [0,5,10,23,24]){
                  const r=clip.rects[i];c.clearRect(0,0,500,220);c.drawImage(sheet,...r.slice(0,4),0,0,r[2],r[3]);
                  seen.add(c.getImageData(0,0,500,220).data.reduce((n,v,i)=>n+(i%4===3?v:0),0));
                }
                sheet.close();
                if(seen.size!==4||JSON.stringify(clip.rects[23])!==JSON.stringify(clip.rects[24]))throw Error(id);
              }
              const sheets=new Set(Object.values(extra.actors).map(a=>a.animations.defeat.sheet));
              if(sheets.size!==20)throw Error('Expected 20 independently painted defeats');
              image.close();return {participants:hashes.length,defeats:sheets.size};
            }''')
            print(result)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()
