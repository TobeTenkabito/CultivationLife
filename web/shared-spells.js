/* Shared four-stage spell artwork. The replay supplies the clock, caster and target. */
(() => {
  'use strict';
  const sheet = '/assets/pixel/duel-art/spells.png', cell = 96;
  // Row order matches the public spell gallery. Character art never enters this lookup.
  const names = ['碧落剑芒','金钟回响','焰心莲','墨鹭掠影','冰棱破空','青藤缚','紫电分岔','双鲤引潮','聚砂成塔','寒镜碎月',
    '山印落','桃花乱刃','幽灯渡魂','金乌日轮','竹雨穿云','玄甲护罡','赤丝锁','北斗引星','长风展卷','机枢连环'];
  const motifs = [/剑|刃/, /钟|铃/, /焰|火莲/, /墨|鹭/, /冰|霜|雪/, /藤|缚/,
    /雷|电/, /鲤|潮|水/, /砂|塔/, /镜|月/, /印|玺/, /桃|花雨/, /魂|幽灯/,
    /金乌|太阳/, /竹/, /龟|玄甲/, /丝|绳/, /星|斗宿/, /风|卷/, /机关|齿轮/];
  function rowFor(key) {
    const exact=names.indexOf(key);
    if(exact>=0)return exact;
    const match = motifs.findIndex(pattern => pattern.test(key));
    if (match >= 0) return match;
    let hash = 2166136261;
    for (const ch of key) hash = Math.imul(hash ^ ch.codePointAt(0), 16777619);
    return (hash >>> 0) % motifs.length;
  }
  function casts(round) {
    return !!round && !round.presentationOnly && (!!round.castKey || !['melee','quadruped','avian','insect'].includes(round.action));
  }
  function paint(c, image, key, age, x, y, dir, size) {
    if (!image || age < 0 || age >= 1) return;
    const frame = age < .21 ? 0 : age < .45 ? 1 : age < .78 ? 2 : 3;
    c.save();
    c.translate(Math.round(x), Math.round(y)); c.scale(dir, 1);
    c.globalAlpha *= Math.min(1, age * 12, (1-age) * 6);
    c.imageSmoothingEnabled = false;
    c.drawImage(image, frame*cell, rowFor(key)*cell, cell, cell, -size/2, -size/2, size, size);
    c.restore();
  }
  function draw(s,m,state,{context,projectClip,image}) {
    const r=state.round, texture=image(sheet);
    if (!texture || !casts(r) || !m.attacker) return;
    const c=context(s.projectile), actor=m.attacker;
    const key=r.castKey || r.action;
    for (const contact of r.contacts) {
      const age=(state.time-contact+.7)/1.04;
      if (age<0 || age>=1) continue;
      const travel=Math.min(1,age/.68),size=106*s.scale;
      const x=actor.hand[0]+(m.contact-actor.hand[0])*travel-actor.dir*size*.27*travel;
      const y=actor.hand[1]+(m.hitY-actor.hand[1])*travel;
      projectClip(c,m,s,()=>paint(c,texture,key,age,x,y,actor.dir,size));
    }
  }
  function domain(c,texture,e,target,local,scale) {
    paint(c,texture,e.name || e.kind,local/1.5,target.x,target.y-78*scale,target.dir,100*scale);
  }
  window.SharedSpells=Object.freeze({sheet, bytes:cell*cell*4*20*4, rowFor, casts, draw, domain});
})();
