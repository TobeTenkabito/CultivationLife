(() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;',
  })[char]);
  const phaseNames = {closed:'沉寂', announced:'潮讯已现', open:'潮门开启'};
  const layerEdges = new Set(['outer:middle', 'middle:outer', 'middle:inner', 'inner:middle', 'inner:final', 'final:inner', 'inner:secret', 'secret:inner']);

  function button(label, action, payload = {}, disabled = false, kind = '') {
    const data = esc(JSON.stringify({action, ...payload}));
    return `<button type="button" data-guixu='${data}' class="${kind}" ${disabled ? 'disabled' : ''}>${esc(label)}</button>`;
  }

  function renderDungeon(row, act) {
    const requirements = row.entry_requirements || {};
    const condition = (passed, label, detail) => (
      `<li class="${passed ? 'pass' : 'fail'}"><b>${passed ? '✓' : '×'} ${esc(label)}</b><small>${esc(detail)}</small></li>`
    );
    const conditions = [
      condition(!!requirements.phase_open, '开放状态', requirements.phase_open ? `潮门已开启，可探索 ${row.window_days} 天` : `当前${phaseNames[row.phase] || row.phase}`),
      condition(!!requirements.location_matches, '入口地点', requirements.location_matches ? `已抵达${row.entry_location_name}` : `需前往${row.world_name || row.world}·${row.entry_location_name}`),
      condition(!!requirements.rank_matches, '修为上限', `当前${requirements.current_rank_name || '未知'}${requirements.suppression_active ? '（压制生效；入内解除并越界将被传出）' : ''}；最高${requirements.max_rank_name || '未知'}`),
      condition(!!requirements.not_entered, '进入次数', requirements.not_entered ? '本届尚未进入' : '本届已经进入过一次'),
      condition(!!requirements.player_available, '当前状态', requirements.player_available ? '可执行入场行动' : '需先处理事件或恢复可行动状态'),
    ].join('');
    const entries = (row.round_entries || []).map(entry => (
      `<li><b>${esc(entry.name)}</b><small>${esc(entry.category)} · ${esc(entry.layer_id || '层位未定')} · ${esc(entry.resolution)}</small></li>`
    )).join('');
    return `<section class="guixu-dungeon ${row.phase === 'open' ? 'open' : ''}">
      <header><div><small>${esc(row.world_name || row.world)} · ${esc(row.entry_location_name)}</small><h3>${esc(row.name)}</h3></div><strong>${esc(phaseNames[row.phase] || row.phase)}</strong></header>
      <p>第 ${esc(row.cycle_index)} 届 · 下次预告 ${esc(row.next_announce_age)} 岁 · 开启 ${esc(row.next_open_age)} 岁 · 主池余 ${esc(row.pool_remaining)}/60</p>
      <div class="guixu-entry-box"><h4>进入条件</h4><ul>${conditions}</ul></div>
      ${entries ? `<details><summary>本届六件宝物</summary><ul class="guixu-treasure-list">${entries}</ul></details>` : '<p class="muted">本届宝物尚未显潮。</p>'}
      ${button('踏入归墟', 'enter', {dungeon_id:row.id}, !row.can_enter, 'guixu-primary')}
    </section>`;
  }

  function renderSession(session) {
    const current = session.layer_id;
    const pendingThreat = session.pending_threat;
    const offer = session.pending_team_offer;
    const interactionLocked = !!pendingThreat || !!offer;
    const currentLayer = (session.layers || []).find(layer => layer.current) || {};
    const qiNames = {spirit:'灵气', demon:'魔气', monster:'妖气', yin:'阴气'};
    const qiLine = (values, marker) => Object.entries(values || {}).map(([source, value]) => (
      `<span><b>${esc(qiNames[source] || source)}</b>${esc(marker)}${Number(value).toFixed(2)}</span>`
    )).join('');
    const layers = (session.layers || []).map(layer => {
      const canMove = !layer.current && !layer.locked && layerEdges.has(`${current}:${layer.id}`);
      return button(layer.current ? `${layer.name}（当前）` : layer.name, 'move', {target_layer_id:layer.id}, !canMove || interactionLocked, layer.current ? 'active' : '');
    }).join('');
    const actors = (session.actors || []).map(actor => {
      const team = actor.team_name ? ` · ${actor.team_name}` : '';
      if (actor.status === 'recruited') return `<div class="guixu-actor"><div><b>${esc(actor.name)}</b><small>${esc(actor.realm_name)} · 与你临时同行 · 战力 ${esc(actor.power ?? '未明')}</small></div></div>`;
      return `<div class="guixu-actor"><div><b>${esc(actor.name)}</b><small>${esc(actor.protected ? '与你关系深厚 · ' : '')}${esc(actor.realm_name)}${esc(team)} · 战力 ${esc(actor.power ?? '未明')}</small></div><div>
        ${button('夺宝战', 'fight', {actor_id:actor.actor_id, protected:!!actor.protected, actor_name:actor.name}, interactionLocked, 'danger')}
        ${button('遁走', 'flee', {actor_id:actor.actor_id}, interactionLocked, 'guixu-flee')}
        ${button('邀为队友', 'recruit', {actor_id:actor.actor_id}, interactionLocked, 'guixu-recruit')}
      </div></div>`;
    }).join('') || '<p class="muted">此层眼下不见其他修士。</p>';
    const treasures = (session.treasures || []).map(entry => `<div class="guixu-treasure">
      <div><b>${esc(entry.name)}</b><small>${esc(entry.resolution === 'held' ? `${entry.holder_name || '某修士'}持有` : '尚未被发现')}</small></div>
      ${entry.resolution === 'held' ? button('报价交换', 'negotiate', {actor_id:entry.holder_id, pool_entry_id:entry.pool_entry_id, treasure_name:entry.name}, interactionLocked, 'guixu-trade') : ''}
    </div>`).join('') || '<p class="muted">这一层暂时没有显露的本届宝物。</p>';
    const threat = pendingThreat ? `<aside class="guixu-threat">
      <small>恃强索宝 · 必须回应</small>
      <h4>${esc(pendingThreat.actor_name)}拦住了你</h4>
      <p>对方只按你显露的“${esc(pendingThreat.player_visible_realm_name)}”判断强弱，自恃“${esc(pendingThreat.actor_realm_name)}”，逼你交出<strong>${esc(pendingThreat.treasure_name)}</strong>保命。</p>
      <div>${button(`交出${pendingThreat.treasure_name}`, 'threat_surrender', {}, false, 'guixu-return')}${button('拒绝，迎战', 'threat_resist', {}, false, 'danger')}</div>
    </aside>` : '';
    const incidents = (session.npc_incidents || []).slice().reverse().map(row => (
      `<li><b>${esc(row.killer_name)}击杀${esc(row.victim_name)}</b><small>${row.transferred?.length ? `夺得${esc(row.transferred.join('、'))}` : '未夺得宝物'}</small></li>`
    )).join('');
    return `<section class="guixu-session">
      <div class="guixu-session-head"><div><p class="eyebrow">${esc(session.trapped ? 'TRAPPED' : 'EXPEDITION')}</p><h3>${esc(session.dungeon_name)}</h3></div><strong>${session.trapped ? '已被困' : `余 ${esc(session.remaining_days)} 天`}</strong></div>
      ${threat}
      ${offer?`<aside class="guixu-threat"><h4>${esc(offer.name)}邀你临时同行</h4><p>对方修为高于你，愿结伴探宝。若你得宝后对方一直空手，两个行动间隔后将在第三个间隔背刺；可及时主动分宝。</p><div>${button('接受邀请','team_accept')}${button('独自探索','team_decline')}</div></aside>`:''}
      <div class="guixu-layers">${layers}</div>
      <div class="guixu-qi-profile"><div><small>当前层位气源</small><b>${esc(currentLayer.name || '')}</b></div><div class="guixu-qi-values">${qiLine(currentLayer.qi_concentrations, '浓度 ')}</div><div class="guixu-qi-values efficiency">${qiLine(currentLayer.qi_gain_efficiencies, '吸收 ×')}</div></div>
      <div class="guixu-actions">${button('调息（恢复气血与法力）', 'rest', {}, interactionLocked, 'guixu-rest')}${button('搜寻此层', 'search', {}, !!session.trapped || interactionLocked, 'guixu-primary')}${button(`返回入口（${session.return_days}天）`, 'return', {}, !!session.trapped || interactionLocked, 'guixu-return')}</div>
      ${session.trapped ? '<p class="muted">潮门闭合后，可回主界面使用修炼、炼体、神识训练及对应突破；外界行动仍被封锁。</p>' : ''}
      <section><h4>本层宝物</h4>${treasures}</section>
      <section><h4>本层修士</h4>${actors}</section>
      ${(session.companions || []).length?`<section><h4>同行分宝</h4>${session.companions.map(ally=>`<div class="guixu-actor"><div><b>${esc(ally.name)}</b><small>${ally.has_treasure?'已有收获，暂无分宝不满':`尚无宝物${session.player_ever_claimed?' · 得宝后已过 '+ally.empty_intervals+' 个行动间隔':''}`}</small></div><div>${(session.transferable_treasures || []).map(t=>button(`赠予${t.name}`,'gift_treasure',{actor_id:ally.actor_id,pool_entry_id:t.pool_entry_id},interactionLocked)).join('') || '<small>暂无可转移宝物；已习得功法不能转让。</small>'}</div></div>`).join('')}</section>`:''}
      ${incidents ? `<details class="guixu-incidents"><summary>副本内修士相残记录</summary><ul>${incidents}</ul></details>` : ''}
    </section>`;
  }

  function bind(root, act) {
    root.querySelectorAll('[data-guixu]').forEach(node => node.addEventListener('click', () => {
      const payload = JSON.parse(node.dataset.guixu);
      if (payload.action === 'fight' && payload.protected) {
        if (!window.confirm(`${payload.actor_name}与你关系深厚。确认发动致命夺宝战并永久断绝关系？`)) return;
        payload.confirm_betrayal = true;
      }
      if (payload.action === 'negotiate') {
        const value = window.prompt(`为“${payload.treasure_name}”报价多少下品灵石？`, '100');
        if (value === null) return;
        payload.offer_stones = Math.max(0, Number.parseInt(value, 10) || 0);
      }
      delete payload.protected;
      delete payload.actor_name;
      delete payload.treasure_name;
      act(payload);
    }));
  }

  function render(state, act) {
    const available = !!state?.available;
    document.querySelector('.guixu-dock-button')?.classList.toggle('hidden', !available);
    const panel = document.querySelector('#guixu-card');
    panel?.classList.toggle('hidden', !available);
    if (!available) {
      window.UtilityPanels?.close('guixu');
      return;
    }
    const root = document.querySelector('#guixu-content');
    const session = state.session;
    document.querySelector('#guixu-summary').textContent = session
      ? `${session.dungeon_name} · ${session.trapped ? '困守' : `余${session.remaining_days}天`}`
      : '每界一座大型周期副本';
    root.innerHTML = session
      ? renderSession(session)
      : `<div class="guixu-dungeon-grid">${(state.dungeons || []).map(row => renderDungeon(row, act)).join('')}</div>`;
    bind(root, act);
  }

  window.GuixuPanel = {render};
})();
