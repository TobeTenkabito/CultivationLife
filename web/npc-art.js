/* Read-only social illustration of already-public people. No save fields or gameplay ports. */
window.NpcArt = (() => {
  'use strict';
  const pack=window.NpcArtCatalog, reserved=new Set(pack.reserved_fixed_ids);
  const own=(object,key)=>Object.prototype.hasOwnProperty.call(object,key);
  const active=()=>document.documentElement.dataset.visual==='pixel';
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  let data=null,people=new Map(),dialog=null,selectedEvent='',eventKey='';
  function validForm(n){
    return n && n.id && n.name && n.identity_known!==false && !n.ghost_host_body && !n.ghost_attachment &&
      !n.host_body && !n.possession && !n.transformed &&
      !(n.lineage_race&&n.lineage_race!==n.race) &&
      !n.transformation_loadouts?.[n.transformation_technique?.id]?.active?.length;
  }
  function select(n){
    if(n?.id&&n.name&&n.asset_kind){
      const key=n.asset_kind==='mechanical'?`mechanical-${n.form||'humanoid'}`:n.asset_kind==='corpse'?`corpse-${n.gender}`:null;
      if(key&&window.ControlledArtCatalog?.[key])return 'controlled.'+key;
    }
    if(!validForm(n))return null;
    if(own(pack.fixed,n.id)){
      const key=pack.fixed[n.id],a=pack.actors[key];
      return n.race===a.race&&n.path===a.path&&n.gender===a.gender?key:null;
    }
    // A pending named redesign must never silently acquire a generic face.
    if(reserved.has(n.id)||!['male','female'].includes(n.gender)||!(n.age>=16))return null;
    if(n.race!=='human'){
      const key=`${n.race}.${n.gender}`,art=window.NpcRaceCatalog?.[key];
      return art&&n.age>=art.min_age&&art.paths.includes(n.path)?'race.'+key:null;
    }
    const extras=Object.values(window.NpcExpansionCatalog||{}).map(row=>row.form);
    const forms=[...extras,...Object.values(window.PixelLibrary?.catalog?.assets||{}).flatMap(row=>[...(row.character_forms||[]),...(row.npc_forms||[])])];
    const pool=forms.filter(form=>form.role==='npc'&&form.race===n.race&&form.gender===n.gender&&
      (n.age<18?form.path==='novice':form.path===n.path)&&n.age>=(form.min_age??18)&&
      (form.max_age==null||n.age<=form.max_age)&&n.realm_index>=(form.min_realm_index??0)).map(form=>form.static);
    if(n.age>=18)pool.push(...(pack.pools[`human.${n.path}.${n.gender}`]||[]));
    if(!pool.length)return null;
    // Stable identity hash, independent of ordering, world, page and game RNG.
    let hash=2166136261;for(const c of String(n.id)){hash=Math.imul(hash^c.codePointAt(0),16777619)>>>0;}
    return pool[hash%pool.length];
  }
  function traits(host,person){
    if(!person || person.is_player || person.asset_kind || person.visual_variant==='clone' || host.querySelector(':scope > .npc-traits'))return;
    window.NpcMentions?.scope(host,person);
    const rows=person.traits;
    if(!rows?.length){
      host.append(el('small',Array.isArray(rows)?'特质 · 暂无':'特质 · 尚未探明','npc-traits muted'));
      return;
    }
    const box=el('details',undefined,'npc-traits'),head=el('summary','特质 · ');
    const colors={'绿':'green','蓝':'blue','紫':'purple','橙':'orange'};
    for(const [index,t] of rows.entries()){
      if(index)head.append('、');
      head.append(el('span',t.name,'trait-grade-'+colors[t.rarity]));
      const line=el('div',undefined,'npc-trait-entry');
      line.append(el('b',t.rarity+' · '+t.name+' · '+t.family+' '+t.level+'级'),el('span',t.effect));
      const sources=(t.source_names || []).filter(name=>!/[a-z_]/i.test(name));
      if(sources.length)line.append(el('small','来源 · '+sources.join('、')));
      box.append(line);
    }
    box.prepend(head);host.append(box);
  }
  function resolve(n){
    const cached=n&&people.get(n.id);
    if(!cached || n.identity_known===false)return n;
    return {...cached,traits:n.traits};
  }
  function frame(img,n,portrait=false){
    if(!img||!window.DivineLightVisuals?.ids(n.visual_lights).length)return img;
    const wrap=el('span',undefined,portrait?'npc-light-portrait':'npc-light-figure');
    img.addEventListener('error',()=>wrap.remove(),{once:true});
    wrap.append(img);window.DivineLightVisuals.mount(wrap,n.visual_lights);return wrap;
  }
  function image(n,kind,onFailure,roster=false){
    const key=active()||roster?select(n):null;if(!key)return null;
    const img=el('img',undefined,`npc-art-${kind}`);img.alt=`${n.name}${kind==='portrait'?'头像':'立绘'}`;
    const extension=key.startsWith('actor.path.');
    const local=key.startsWith('race.')?window.NpcRaceCatalog?.[key.slice(5)]:key.startsWith('controlled.')?window.ControlledArtCatalog?.[key.slice(11)]:window.NpcExpansionCatalog?.[key];
    const asset=local?.[kind]||(extension?window.PixelLibrary?.catalog?.assets[key+'.'+kind]:pack.actors[key]?.[kind]);
    if(!asset)return null;
    [img.width,img.height]=asset.size;
    img.dataset.art=key;img.loading='lazy';img.decoding='async';img.style.visibility='hidden';
    if(n.restraint){img.classList.add('npc-art-restrained');img.title='禁制缠身';}
    if(n.visual_variant==='clone'){img.classList.add('npc-art-clone');img.title='分身 · 半透明灵影';}
    img.onload=()=>{img.style.visibility='visible';};
    img.onerror=()=>{img.hidden=true;img.removeAttribute('src');onFailure?.();};
    img.src=extension||local?asset.file:pack.base+asset.file;return img;
  }
  function context(value){
    data=value;people=new Map();if(dialog?.open)dialog.close();
    const p=value.player||{};
    const rows=[p.master,...(p.disciples||[]),...(p.disciple_requests||[]),value.dao_companion,
      ...(value.dao_friends||[]),...(value.concubine_system?.concubines||[]),
      ...(value.faction?.roster||[]).filter(n=>!n.is_player),...(value.world_npcs||[])];
    for(const row of rows)if(row?.id&&row.name)people.set(row.id,row);
  }
  function unavailable(n){
    return n.identity_known===false || n.world===null || n.perceived_alive===false ||
      n.present===false || n.same_world===false || n.alive===false ||
      (n.world && data?.player && n.world!==data.player.world);
  }
  function profileFacts(host,n){
    const line=(text)=>{if(typeof text==='string' && text.trim())host.append(el('p',text));};
    const masked=unavailable(n), known=masked ? {} : (n.known_profile || {});
    const belongings=el('section',undefined,'npc-belongings');
    const equipment=el('dl',undefined,'npc-known-facts');
    function section(label,rows,format){
      const value=rows==null?'尚未探明':rows.length?rows.map(format).join('、'):'暂无';
      equipment.append(el('dt',label),el('dd',value));
    }
    section('法宝',known.artifacts,value=>value);
    if(known.engraving)section('器上特质',[known.engraving],value=>value);
    section('贵重物品',known.valuables,value=>value);
    section('所修功法',known.techniques,t=>t.name+' · '+t.level+'层'+(t.main?'（主修）':''));
    belongings.append(equipment);
    traits(belongings,{...n,traits:masked?null:(known.traits ?? n.traits)});
    if(masked){
      line(n.identity_known===false?'身份未明':n.status || '近况未明');
      if(n.identity_known!==false)line(n.contact_whereabouts);
      host.append(belongings);return;
    }
    line(n.title);
    line([n.realm_name,n.path_name,n.race_name,n.gender_name].filter(Boolean).join(' · '));
    host.append(belongings);
    const facts=el('dl',undefined,'npc-known-facts');
    function fact(key,value){
      if(value!=null && value!=='')facts.append(el('dt',key),el('dd',String(value)));
    }
    fact('师门',n.sect_name);fact('机构',n.institution_name);
    fact('关系',typeof n.relationship==='string' && !/[a-z_]/i.test(n.relationship) ? n.relationship : n.relations?.join('、'));
    fact('行踪',n.contact_whereabouts);fact('近况',n.status);
    if(n.age!=null)fact('年岁',n.age+' 岁'+(n.lifespan!=null?' / 寿元 '+n.lifespan:''));
    fact('灵根',n.spirit_root_name);fact('炼体',n.cultivation_ranks?.body?.name);
    fact('神识',n.cultivation_ranks?.sense?.name);
    if(n.combat_power!=null)fact('战力',Number(n.combat_power).toLocaleString('zh-CN',{maximumFractionDigits:0}));
    if(n.wounds)fact('伤势',n.wounds+' 级');
    fact('交情',[n.attitude,n.affinity!=null?'好感 '+Math.round(n.affinity):''].filter(Boolean).join(' · '));
    if(Object.hasOwn(n,'breakthrough_chance'))fact('宗门贡献',n.contribution);
    if(n.breakthrough_chance!=null)fact('突破把握',Math.round(n.breakthrough_chance*100)+'%');
    if(n.spirit_state?.mode)fact('身魂',n.spirit_state.mode==='wandering'?'神游':'在身');
    fact('道侣',n.social_hint?.companion_name);
    if(n.social_hint?.concubine_count)fact('侍妾',n.social_hint.concubine_count+' 人');
    if(n.formation)fact('阵法',n.formation.name+' · 完整度 '+Math.round(n.formation.durability)+'% · 战力加成 '+Number(n.formation.bonus).toFixed(1)+'%');
    if(facts.childElementCount)host.append(facts);
    line(n.story);
    if(n.clues)for(const clue of n.clues)line(clue.text);
  }
  function open(person,roster=false){
    const n=person;if(!n?.name)return;
    if(!dialog){
      dialog=el('dialog',undefined,'npc-art-dialog');dialog.id='npc-art-dialog';dialog.setAttribute('aria-labelledby','npc-art-title');
      dialog.addEventListener('keydown',event=>{if(event.key==='Escape')event.stopPropagation();});
      dialog.addEventListener('close',()=>dialog.replaceChildren());document.body.append(dialog);
    }
    dialog.replaceChildren();
    const head=el('header',undefined,'npc-art-heading'),title=el('h2',n.name);title.id='npc-art-title';
    const close=el('button','关闭');close.type='button';close.onclick=()=>dialog.close();head.append(title,close);
    const body=el('div',undefined,'npc-art-profile'),figure=!unavailable(n) && image(roster?n:resolve(n),'figure',null,roster),facts=el('div');
    if(figure)body.append(frame(figure,n));else body.classList.add('facts-only');
    profileFacts(facts,n);
    body.append(facts);dialog.append(head,body);dialog.showModal();
  }
  function avatar(row,person,roster=false){
    const n=roster?person:resolve(person);
    traits(row,person);
    if(!active()&&!roster)return;
    if(!window.PixelLibrary?.catalog&&!select(n)){
      window.PixelLibrary?.ensure(true).then(catalog=>{if(catalog&&row.isConnected&&!row.querySelector('.npc-art-avatar'))avatar(row,person,roster);});
      return;
    }
    if(!select(n))return;
    const b=el('button',undefined,'npc-art-avatar');b.type='button';b.setAttribute('aria-label',`查看${n.name}的人物卡`);
    const img=image(n,'portrait',()=>b.remove(),roster);if(!img)return;
    b.append(img);window.DivineLightVisuals?.mount(b,n.visual_lights);b.onclick=()=>open(person,roster);row.prepend(b);
  }
  function selfAvatar(row,player,openDetails){
    const key=active()?window.VisualAssets?.actor(player):null;if(!key)return;
    const b=el('button',undefined,'npc-art-avatar');b.type='button';
    b.setAttribute('aria-label','查看自己的人物详情');b.setAttribute('aria-haspopup','dialog');
    b.setAttribute('aria-controls','player-details-dialog');b.onclick=openDetails;row.prepend(b);
    window.VisualAssets.load(key+'.portrait').then(bitmap=>{
      if(!b.isConnected)return;
      if(!bitmap||!active()){b.remove();return;}
      const img=el('img',undefined,'npc-art-portrait');img.alt=`${player.name}头像`;
      img.width=img.height=48;img.dataset.art=key;img.onerror=()=>b.remove();img.src=bitmap.src;b.append(img);
      window.DivineLightVisuals?.mount(b,player.visual_lights);
    });
  }
  function contactPortrait(button,n){
    const img=image(n,'portrait',()=>button.classList.remove('npc-art-person'));
    if(img){button.classList.add('npc-art-person');button.prepend(frame(img,n,true));}
  }
  function contactFigure(header,n){
    if(!active()||!select(n))return;
    const seal=header.querySelector('.contact-seal'),b=el('button',undefined,'npc-art-contact-figure');
    b.type='button';b.setAttribute('aria-label',`查看${n.name}的人物卡`);
    const img=image(n,'figure',()=>{b.remove();if(seal)seal.hidden=false;});
    if(seal)seal.hidden=true;b.append(img);window.DivineLightVisuals?.mount(b,n.visual_lights);b.onclick=()=>open(n);header.prepend(b);
  }
  function event(value){
    const body=document.querySelector('#event-body');if(!body)return;
    let layout=document.querySelector('#npc-event-layout'),stage=document.querySelector('#npc-event-art');
    if(!layout){layout=el('div');layout.id='npc-event-layout';stage=el('aside');stage.id='npc-event-art';body.before(layout);layout.append(stage,body);}
    stage.replaceChildren();stage.hidden=true;layout.classList.remove('has-npc-art');
    if(!active()||!value||value.id==='SYS_POST_BATTLE_POSSESSION')return;
    const runtime=value.runtime||{},ids=[runtime.npc_id,...(runtime.members||[]).map(n=>n.npc_id),...(pack.event_participants[value.id]||[])];
    const participants=[...new Set(ids.filter(Boolean))].map(id=>people.get(id)).filter(n=>n&&select(n));
    if(!participants.length)return;
    const key=`${data?.id}:${value.id}:${participants.map(n=>n.id).join(',')}`;
    if(key!==eventKey){eventKey=key;selectedEvent=participants[0].id;}
    const n=participants.find(n=>n.id===selectedEvent)||participants[0];
    const b=el('button',undefined,'npc-event-person');b.type='button';b.setAttribute('aria-label',`查看${n.name}的人物卡`);
    const figure=image(n,'figure',()=>{if(stage.contains(figure)){stage.hidden=true;layout.classList.remove('has-npc-art');}});
    b.append(frame(figure,n),el('span',n.name));b.onclick=()=>open(n);stage.append(b);
    if(participants.length>1){
      const nav=el('nav',undefined,'npc-event-participants');nav.setAttribute('aria-label','在场人物');
      for(const p of participants){const pick=el('button');pick.type='button';pick.title=p.name;pick.setAttribute('aria-label',p.name);pick.setAttribute('aria-pressed',String(p.id===n.id));pick.append(image(p,'portrait'));window.DivineLightVisuals?.mount(pick,p.visual_lights);pick.onclick=()=>{selectedEvent=p.id;event(value);};nav.append(pick);}stage.append(nav);
    }
    stage.hidden=false;layout.classList.add('has-npc-art');
  }
  function close(){if(dialog?.open)dialog.close();}
  window.addEventListener('pagehide',()=>{close();people.clear();data=null;});
  return Object.freeze({context,select,image,traits,profileFacts,avatar,selfAvatar,contactPortrait,contactFigure,event,open,close});
})();
