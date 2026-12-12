/* Shared pixel layout with live game content. */
(() => {
  'use strict';
  const $=s=>document.querySelector(s);
  const stage=$('.theme-play-area'), action=$('#action-card'), core=$('#cultivation-core');
  const hud=$('#player-hud'), identity=$('.hud-identity'), resources=$('.hud-resources');
  resources.addEventListener('click',e=>{if(e.target.closest('button')){e.stopPropagation();if(!$('#player-details-dialog').open)$('#player-details-dialog').showModal();}});
  const primary=$('.primary-actions'), folds=$('.action-folds'), history=$('.history-card');
  const orbit=$('.cultivation-orbit svg'), ns='http://www.w3.org/2000/svg';
  const ticks=document.createElementNS(ns,'g');ticks.setAttribute('class','orbit-ticks');
  for(let i=0;i<36;i++){const angle=i*Math.PI/18,r=i%3?148:154,line=document.createElementNS(ns,'line');for(const [key,value] of Object.entries({x1:150+143*Math.cos(angle),y1:150+143*Math.sin(angle),x2:150+r*Math.cos(angle),y2:150+r*Math.sin(angle)}))line.setAttribute(key,String(value));ticks.append(line);}orbit.prepend(ticks);
  let current=null, units=1, selected='daily', dispatch=null;
  const world=document.createElement('div');world.className='brand-world';
  world.innerHTML='<b></b><small></small><span class="journey-balance"></span>';$('.brand').append(world);
  const nav=document.createElement('div');nav.className='action-navigation';
  nav.innerHTML='<div class="action-tabs" role="tablist" aria-label="修行行动"><button type="button" role="tab" id="tab-daily" data-action-tab="daily" aria-controls="daily-actions" aria-selected="true">日常修行</button><button type="button" role="tab" id="tab-living" data-action-tab="living" aria-controls="living-actions" aria-selected="false" tabindex="-1">历练与生计</button><button type="button" role="tab" id="tab-combat" data-action-tab="combat" aria-controls="combat-actions" aria-selected="false" tabindex="-1">斗法与狩猎</button></div><label class="action-units">行动单位 <span><button type="button" data-unit-step="-1" aria-label="减少行动单位">−</button><input id="action-units" type="number" min="1" max="10" value="1" aria-label="行动单位数量"><button type="button" data-unit-step="1" aria-label="增加行动单位">+</button></span></label>';
  primary.before(nav);primary.id='daily-actions';primary.setAttribute('role','tabpanel');primary.setAttribute('aria-labelledby','tab-daily');
  [...folds.children].forEach((d,i)=>{d.id=i?'combat-actions':'living-actions';d.open=true;d.setAttribute('role','tabpanel');d.setAttribute('aria-labelledby',i?'tab-combat':'tab-living');});
  const extras=document.createElement('div');extras.className='special-actions actions';primary.after(extras);
  for(const id of ['sense-breakthrough-action','spirit-crossing-action','cross-world-action','cross-world-secondary-action'])extras.append($('#'+id));
  const rest=primary.querySelector('[data-action=rest]'), neighbors=primary.querySelector('[data-action=befriend_neighbors]');
  const historyArea=document.createElement('div');historyArea.className='journal-area';history.before(historyArea);historyArea.append(history);
  const letter=document.createElement('aside');letter.className='journal-letter';
  letter.innerHTML='<i class="letter-seal" aria-hidden="true">信</i><div class="letter-copy"><p class="letter-eyebrow">坊市见闻</p><h3></h3><p class="letter-summary"></p></div><button type="button">阅读已收录纪事 ›</button>';
  historyArea.append(letter);
  const letterDialog=document.createElement('dialog');letterDialog.className='appearance-dialog journal-dialog';
  letterDialog.setAttribute('aria-labelledby','journal-dialog-title');
  letterDialog.innerHTML='<div class="dialog-heading"><h2 id="journal-dialog-title"></h2><button type="button">返回</button></div><p class="journal-date"></p><p class="journal-text"></p>';
  document.body.append(letterDialog);letterDialog.querySelector('button').onclick=()=>letterDialog.close();
  letter.querySelector('button').onclick=()=>{if(dispatch){letterDialog.querySelector('h2').textContent=dispatch.title;letterDialog.querySelector('.journal-date').textContent=`${dispatch.age} 岁`;letterDialog.querySelector('.journal-text').textContent=dispatch.summary;letterDialog.showModal();}};
  const tools=document.createElement('div');tools.className='journal-controls';tools.innerHTML='<button type="button" data-journal="all" aria-pressed="true">全部</button><button type="button" data-journal="self" aria-pressed="false">仅自己</button><button type="button" data-journal="filter" aria-expanded="false" aria-controls="history-filters">筛选</button><button type="button" data-journal="expand" aria-expanded="false">展开纪事</button>';
  history.querySelector('.section-title').append(tools);
  tools.onclick=e=>{const b=e.target.closest('[data-journal]');if(!b)return;
    const mode=b.dataset.journal;
    if(mode==='filter'){const open=history.classList.toggle('filters-open');b.setAttribute('aria-expanded',String(open));}
    else if(mode==='expand'){const open=history.classList.toggle('history-expanded');b.setAttribute('aria-expanded',String(open));b.textContent=open?'收起纪事':'展开纪事';}
    else {history.querySelectorAll('#history-filters input').forEach(i=>{i.checked=mode==='all'||i.value==='self';i.dispatchEvent(new Event('change',{bubbles:true}));});tools.querySelectorAll('[aria-pressed]').forEach(n=>n.setAttribute('aria-pressed',String(n===b)));}
  };
  const footer=document.createElement('footer');footer.className='theme-signature';footer.innerHTML='<span></span><small></small>';stage.after(footer);
  const symbols = {
    '修': 'M12 20Q1 21 2 10q8 0 10 10Zm0 0q11 1 10-10-8 0-10 10ZM8 11q0-5 4-9 4 4 4 9',
    '体': 'M12 2 3 6q0 11 9 16 9-5 9-16L12 2Z M12 7v10m-3-6h6',
    '识': 'M1 12Q12-3 23 12 12 27 1 12Zm8 0a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
    '息': 'M3 9h15v3a7 7 0 0 1-7 7H9q-6 0-6-10Zm15 1q7 0 1 5h-2M3 22h15M8 6Q6 4 9 1m4 5q-2-2 1-4',
    '缘': 'M9 5a3 3 0 1 1-.01 0M2 20q1-6 7-6t7 6M16 5a3 3 0 1 1 0 6m0 3q5 0 6 6',
    treasure:'M2 19 8 7l5 10 4-8 5 10H2Zm9-14h5m-2-2v4',
    mail:'M2 5h20v14H2zM2 5l10 8L22 5',
    commission:'M6 4h12v16H6zM9 2h6v4H9zM9 11h6m-6 4h4',
    travel:'M12 2a10 10 0 1 0 .01 0M7 17l3-7 7-3-3 7Z',
    generated_explore:'M10 3a7 7 0 1 0 .01 0M15 15l6 6',
    hunt_beast:'M7 6A1 2 0 1 1 6 6Zm10 0a1 2 0 1 1-1 0M4 12a1 2 0 1 1-1 0m17 0a1 2 0 1 1-1 0M7 20q-3-2 5-9 8 7 5 9z',
    spar:'M3 3l4 1 13 16M21 3l-4 1L4 20M3 14l6 6m6 0 6-6',
    slay:'M4 20l6-6m-5-2 7 7m-5-5L17 4l4-1-1 4-10 10',
    capture:'M6 9a6 6 0 0 1 12 0M4 9h16v12H4zM12 13v4',
  };
  const icons=[[$('#cultivate-action'),'修'],[$('#body-train-action'),'体'],[$('#sense-train-action'),'识'],[rest,'息'],[neighbors,'缘']];
  for(const button of folds.querySelectorAll('.fold-actions button')) {
    const key=button.id==='mailbox-main-open'?'mail':button.dataset.action;
    if(symbols[key])icons.push([button,key]);
  }
  for(const [node,glyph] of icons){
    const emblem=document.createElement('i');emblem.className='action-emblem';emblem.setAttribute('aria-hidden','true');const icon=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
    icon.setAttribute('viewBox','0 0 24 24');path.setAttribute('d',symbols[glyph]);
    icon.append(path);emblem.append(icon);node.prepend(emblem);
    if(folds.contains(node))continue;
    const time=document.createElement('small');time.className='action-duration';node.append(time);
    const cta=document.createElement('em');cta.className='action-cta';node.append(cta);
  }
  function selectTab(tab){selected=tab;action.dataset.selectedCategory=tab;
    nav.querySelectorAll('[role=tab]').forEach(b=>{const on=b.dataset.actionTab===tab;b.setAttribute('aria-selected',String(on));b.tabIndex=on?0:-1;});
    primary.hidden=tab!=='daily';folds.hidden=tab==='daily';[...folds.children].forEach(d=>d.hidden=d.id!==tab+'-actions');
    arrange();
  }
  nav.querySelectorAll('[role=tab]').forEach(b=>b.onclick=()=>selectTab(b.dataset.actionTab));
  nav.querySelector('.action-tabs').onkeydown=e=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;e.preventDefault();const keys=['daily','living','combat'];let i=keys.indexOf(selected);i=e.key==='Home'?0:e.key==='End'?2:(i+(e.key==='ArrowRight'?1:2))%3;selectTab(keys[i]);nav.querySelector(`[data-action-tab=${keys[i]}]`).focus();};
  function updateTimes(){const years=Number(current?.player?.time_unit_years||1)*units;
    document.querySelectorAll('.action-duration').forEach(n=>n.textContent=`本次耗时 ${years} 年`);
    $('#action-units').value=units;nav.querySelector('[data-unit-step="-1"]').disabled=units<=1;nav.querySelector('[data-unit-step="1"]').disabled=units>=10;
    $('#action-units').title='1–10 个行动单位；重大事件会提前中断行动';
  }
  $('#action-units').onchange=e=>{units=Math.max(1,Math.min(10,Math.trunc(Number(e.target.value)||1)));updateTimes();};
  nav.querySelectorAll('[data-unit-step]').forEach(b=>b.onclick=()=>{units=Math.max(1,Math.min(10,units+Number(b.dataset.unitStep)));updateTimes();});
  function arrange(){
    hud.prepend(identity);hud.append(resources);resources.prepend($('#hud-opportunity'));
    primary.prepend(core);primary.append(rest,neighbors);
    action.insertBefore(nav,primary);action.insertBefore(resources,primary);hud.append(resources);
    action.prepend(hud);
    const landscape=$('#main-scenery');
    if(landscape&&!landscape.dataset.originalArt){landscape.dataset.originalArt='true';landscape.innerHTML='<img class="original-landscape" src="/themes/landscape.svg" alt=""><p class="landscape-eyebrow">山中无历日</p><div class="landscape-title-mask"><div class="landscape-title-track"><span>一程山水，一程修行。</span><span aria-hidden="true">一程山水，一程修行。</span></div></div><p class="landscape-place"></p><small class="landscape-date"></small>';}
    $('#cultivate-action .action-cta').textContent='入定修炼 →';
    for(const n of [$('#body-train-action'),$('#sense-train-action'),rest,neighbors])n.querySelector('.action-cta').textContent='›';
    footer.firstElementChild.textContent='松风笺';footer.lastElementChild.textContent='一程山水，一程修行。';
    if(current)updateWorld();
    updateTimes();
    window.PixelHome?.arrange();
  }
  function updateWorld(){const p=current.player;world.querySelector('b').textContent=`${p.world_name} / ${p.location_name}`;world.querySelector('small').textContent=`第 ${p.world_age??p.age} 年 · ${p.realm_name}`;
    const balance=world.querySelector('.journey-balance'),amount=current.personal_economy?.balance;
    balance.hidden=amount==null;
    balance.textContent=amount==null?'':'灵石 '+Number(amount).toLocaleString('zh-CN');
    const power=$('#hud-power'),base=power.textContent.split(' · ')[0];
    const upperResource=p.world==='asura'&&current.asura?.available?`精魂 ${Number(current.asura.souls||0).toLocaleString('zh-CN')}`:p.world==='celestial'?`仙痕 ${Number(p.immortal_traces||0).toLocaleString('zh-CN')}`:'';
    power.textContent=([base,p.spirit_root_display||p.spirit_root_name,p.path_name,upperResource]).filter(Boolean).join(' · ');
    $('#hud-age').textContent=`${p.age} 岁 · ${p.lifespan==null?'寿元无尽':`寿元 ${p.lifespan} 年`}`;
    const place=$('.landscape-place'),date=$('.landscape-date');if(place)place.textContent=`${p.location_name}外，远山依旧，万事徐来。`;if(date)date.textContent=world.querySelector('small').textContent;
  }
  function render(data){current=data;updateWorld();updateTimes();
    $('#hud-mp').classList.toggle('immortal-resource',data.player.resource_kind==='immortal');
    dispatch=(data.history||[]).find(r=>/商盟|委托|拍卖|交换|坊市/.test(r.title))||null;
    letter.hidden=!dispatch;
    letter.querySelector('h3').textContent=dispatch?.title||'此卷待续';letter.querySelector('.letter-summary').textContent=dispatch?.summary||'这一程的见闻，将随你的经历收录于此。';letter.querySelector('button').disabled=!dispatch;
    if(data.pending_event&&letterDialog.open)letterDialog.close();
  }
  window.ThemeComposition={arrange,render,get units(){return units;}};
  selectTab('daily');updateTimes();
})();
