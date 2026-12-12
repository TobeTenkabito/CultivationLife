/* Names in prose resolve only against the current game's presented people. */
window.NpcMentions = (() => {
  const names = new Map(), byId = new Map();
  let scopes = new WeakMap(), pattern, anchor, timer, touchMark, pressedControl, pinned = false;
  const card = document.createElement('aside');
  card.id = 'npc-name-card'; card.setAttribute('popover','manual');
  card.setAttribute('role','dialog'); card.setAttribute('aria-labelledby','npc-name-title');
  const skip = 'script,style,textarea,input,select,svg,canvas,code,[contenteditable],#npc-name-card,#npc-art-dialog,.npc-mention,#debug-console,#start-screen';
  const observer = new MutationObserver(records => {

    if (anchor && !anchor.isConnected) close();
    for (const record of records) {
      for (const node of record.addedNodes) decorate(node);
      if (record.type === 'characterData') decorate(record.target);
    }
  });
  function scope(node, person) {
    if (!node || !person?.name || person.is_player || person.id==='player') return;
    node.setAttribute('data-person-context','');
    scopes.set(node, person);
  }
  function reset() {
    observer.disconnect(); close(); pattern = null; scopes = new WeakMap(); names.clear(); byId.clear();
    document.querySelectorAll('.npc-mention').forEach(node => node.replaceWith(node.textContent));
  }
  function update(data) {
    reset();
    const p = data.player, family = data.family, school = data.mentorship;
    const session = data.dungeons?.session;
    const court = data.heavenly_court, society = data.spatial?.scene?.society;
    const groups = [p.offspring,p.disciples,p.disciple_requests,p.prisoners,data.demonic_system?.prisoners,data.party,data.dao_friends,
      data.concubine_system?.concubines,family?.roster,family?.offspring,school?.peers,
      data.spirit_ranking?.entries,data.personal_relations?.high,data.personal_relations?.low,
      data.spatial?.scene?.npcs,data.upper_institution?.people,data.upper_institution?.court?.seats,
      school?.disciples,[school?.master?.teacher_portrait,data.mentorship_advanced?.avatar?.portrait],
      ...(data.intrigue_system?.sections || []).flatMap(s=>[s.members,s.guests,s.prison]),
      ...(data.sage_system?.doctrines || []).map(d=>d.members),
      ...(data.war_system?.wars || []).flatMap(w=>[w.roster?.attacker,w.roster?.defender]),
      ...[...(society?.sects || []),...(society?.families || [])].map(org=>org.members),
      (court?.offices || []).map(o=>o.holder),court?.bureaus?.staff,court?.bureaus?.candidates,
      data.faction?.roster,[p.master,data.dao_companion],data.world_npcs];
    for (const row of groups.flat().filter(Boolean)) {
      const id = row.npc_id || row.holder_id || row.prisoner_id || row.id;
      if (id && id !== 'player' && !row.is_player && row.identity_known!==false && row.name) byId.set(id,row);
    }
    for (const row of session?.people || []) byId.set(row.id,{...row,realm_name:row.realm,sect_name:row.sect});
    for (const row of byId.values()) {
      if (row.name.length < 2 || row.name === p.name) continue;
      names.set(row.name, names.has(row.name) ? null : row);
    }

    for(const row of byId.values()){
      const name=row.social_hint?.companion_name;
      if(name && name!==p.name && !names.has(name))names.set(name,{name});
    }
    const words = Array.from(names.keys()).sort((a,b)=>b.length-a.length);
    pattern = words.length ? new RegExp(words.map(escapeName).join('|'),'gu') : null;
    for (const node of document.querySelectorAll('#game-screen,dialog[open]')) decorate(node);
    observer.observe(document.body,{subtree:true,childList:true,characterData:true});
  }
  const escapeName = word => word.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  function personFor(parent,name) {
    const context = parent.closest('[data-person-context]');
    const person = scopes.get(context);
    if (context && !person) return null;
    if (person?.name === name) return person;
    const row = parent.closest('[data-npc-id],[data-person-id],[data-family-member]');
    const identified = row && byId.get(row.dataset.npcId || row.dataset.personId || row.dataset.familyMember);
    return identified?.name === name ? identified : names.get(name);
  }
  function decorate(node) {
    if (!node.isConnected || node.nodeType!==1 && node.nodeType!==3) return;
    const parent = node.nodeType===3 ? node.parentElement : node;
    if (!parent || parent.closest(skip)) return;
    if (node.nodeType===1) {
      const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);
      const texts=[];
      while(walker.nextNode()) texts.push(walker.currentNode);
      for(const text of texts) decorate(text);
      return;
    }
    const original = node.data;
    if (!original.trim()) return;
    let end=0, fragment;
    const local = scopes.get(parent.closest('[data-person-context]'))?.name;
    const matcher = local && !names.has(local) ? new RegExp(escapeName(local)+(pattern?'|'+pattern.source:''),'gu') : pattern;
    if (!matcher) return;
    for (const match of original.matchAll(matcher)) {
      const person = personFor(parent,match[0]);
      if (!person) continue;
      fragment ||= document.createDocumentFragment();
      const mark = document.createElement('span'); mark.className='npc-mention';
      mark.textContent = match[0];
      if (!parent.closest('a,button,summary,label')) {
        mark.tabIndex=0; mark.setAttribute('role','button'); mark.setAttribute('aria-haspopup','dialog');
      }
      if (match.index>end) fragment.append(original.slice(end,match.index));
      fragment.append(mark);
      end=match.index+match[0].length;
    }
    if(fragment){if(end<original.length)fragment.append(original.slice(end));node.replaceWith(fragment);}
  }
  function close() {
    clearTimeout(timer);
    if(card.isConnected) card.hidePopover?.();
    card.remove(); anchor=null; pinned=false;
  }
  function position() {
    if(!anchor) return;
    const r=anchor.getBoundingClientRect(), w=card.offsetWidth, h=card.offsetHeight;
    if(!r.height || r.bottom<0 || r.top>innerHeight){close();return;}
    card.style.left=Math.max(8,Math.min(r.left,innerWidth-w-8))+'px';
    const below=r.bottom+6, above=r.top-h-6;
    card.style.top=Math.max(8,Math.min(below+h<=innerHeight-8 || above<8 ? below : above,innerHeight-h-8))+'px';
  }
  function show(mark) {
    clearTimeout(timer);
    if(anchor===mark) return;
    close();
    const person=personFor(mark.parentElement,mark.textContent);
    if(!person) return;
    anchor=mark;
    const title=GameUi.element('h3',person.name); title.id='npc-name-title';
    const dismiss=GameUi.element('button','关闭');dismiss.type='button';dismiss.onclick=close;
    const header=GameUi.element('header'); header.append(title,dismiss);
    const facts=GameUi.element('div'); NpcArt.profileFacts(facts,person);
    card.replaceChildren(header,facts);
    (mark.closest('dialog[open]') || document.body).append(card);
    card.showPopover?.();position();
  }
  const mention = node => node?.closest?.('.npc-mention');
  const later = () => {clearTimeout(timer); if(!pinned) timer=setTimeout(close,180);};
  document.addEventListener('pointerdown',e=>{
    pressedControl=e.target.closest('button,summary');
    touchMark=e.pointerType==='touch'?mention(e.target):null;
  },true);
  document.addEventListener('pointerup',()=>{pressedControl=null;},true);
  document.addEventListener('pointercancel',()=>{pressedControl=touchMark=null;},true);
  document.addEventListener('pointerover',e=>{
    if(e.pointerType==='touch') return;
    const mark=mention(e.target);
    if(mark) show(mark); else if(card.contains(e.target)) clearTimeout(timer);
  });
  document.addEventListener('pointerout',e=>{
    if(mention(e.target) || card.contains(e.target)) {
      if(!card.contains(e.relatedTarget) && mention(e.relatedTarget)!==anchor) later();
    }
  });
  document.addEventListener('focusin',e=>{
    const mark=mention(e.target) || (e.target.matches('button,summary') && e.target.querySelector('.npc-mention'));
    // Opening a nested name card on pointer focus can intercept the release.
    if(mark && (mark===touchMark || e.target===pressedControl))return;
    if(mark) show(mark); else if(!card.contains(e.target)) close();
  });
  document.addEventListener('click',e=>{
    const mark=mention(e.target);
    touchMark=null;
    if(mark && !mark.closest('button,a,label,summary')){show(mark);pinned=true;}
    else if(!card.contains(e.target)) close();
  });
  document.addEventListener('keydown',e=>{
    const mark=mention(e.target);
    if(e.key==='Escape' && anchor){e.preventDefault();e.stopImmediatePropagation();close();}
    else if(mark && ['Enter',' '].includes(e.key)){
      e.preventDefault();show(mark);pinned=true;card.querySelector('button').focus();
    }
  },true);
  document.addEventListener('scroll',e=>{if(!card.contains(e.target))position();},true);
  document.addEventListener('close',e=>{if(anchor && e.target.contains(anchor))close();},true);
  window.addEventListener('resize',position);
  return {update,reset,scope};
})();
