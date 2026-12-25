const $ = (selector) => document.querySelector(selector);
// Template markup is static; every interpolated value is displayed as text.
function htmlText(parts, ...values) {
  const entities = {'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'};
  return parts.reduce((html, part, index) => html + part + (index < values.length
    ? String(values[index] ?? '').replace(/[&<>"']/g, character => entities[character]) : ''), '');
}
let game = null;
let busy = false;
let configData = null;
let battlePlaybackKey = null;
let battlePlaybackTimer = null;
let battleReportOpen = false;
let achievementCatalog = null;
let achievementToastTimer = null;
let gameConfirmAction = null;
let formationDraftProfile = null;
let formationPreviewTimer = null;
let formationPreviewSequence = 0;
const achievementToastQueue = [];
const historyFilters = new Set(['self', 'companion', 'friend', 'mentor', 'faction', 'race', 'other']);

const worldClock = () => game?.player?.world_age ?? game?.player?.age ?? 0;
const timelineText = value => (
  game?.player?.world_age != null && game.player.world_age !== game.player.age
    ? `纪年 ${value}` : `${value} 岁`
);

async function api(path, options = {}) {
  if ((!options.method || options.method === 'GET') && /^\/api\/games\/[^/?]+$/.test(path)) {
    path += '?fleet_goods=deferred';
  }
  const response = await fetch(path, {...options, headers: {'Content-Type': 'application/json',
    ...options.headers, ...window.DebugConsole?.headers(path)}});
  const data = await response.json();
  if (!response.ok) {const error=new Error(data.error || '天机紊乱，请稍后再试');error.status=response.status;throw error;}
  return data;
}

function toast(message) {
  const node = $('#toast'); node.textContent = message; node.classList.add('show');
  setTimeout(() => node.classList.remove('show'), 2600);
}

function closeGameConfirm() {
  gameConfirmAction = null;
  $('#game-confirm-backdrop').classList.add('hidden');
}

function openGameConfirm({title, body, confirmText = '确认', onConfirm}) {
  gameConfirmAction = onConfirm;
  $('#game-confirm-title').textContent = title;
  $('#game-confirm-body').textContent = body;
  $('#game-confirm-accept').textContent = confirmText;
  $('#game-confirm-backdrop').classList.remove('hidden');
  $('#game-confirm-cancel').focus();
}

$('#game-confirm-cancel').onclick = closeGameConfirm;
$('#game-confirm-accept').onclick = () => {
  const action = gameConfirmAction;
  closeGameConfirm();
  if (action) action();
};
$('#game-confirm-backdrop').addEventListener('click', event => {
  if (event.target === event.currentTarget) closeGameConfirm();
});

async function boot() {
  // A stale debug token must not prevent access to the explicit disconnect UI.
  const activeDebug = window.DebugConsole?.active();
  const initial = activeDebug ? [await api('/api/config')] :
    await Promise.all([api('/api/config'), api('/api/games'), api('/api/achievements')]);
  const config = initial[0];
  configData = config;
  window.DebugConsole?.configure(config, {
    gameId: () => game?.id, busy: () => busy,
    lock: value => { busy = value; document.body.classList.toggle('busy', value); renderButtons(); },
    refresh: async id => render(await api(`/api/games/${id}`)), reset: showStart,
    leave: () => location.reload(),
  });
  const [saves, achievements] = activeDebug ?
    await Promise.all([api('/api/games'), api('/api/achievements')]) : initial.slice(1);
  window.TutorialGuide?.configure(config);
  const baseGame = config.base_game || {};
  const versionLabel = baseGame.version_label || `本体 v${baseGame.version || '?'}`;
  $('#base-game-version').textContent = versionLabel;
  $('#settings-base-version').textContent = `${baseGame.name || '浮生问道'} · ${versionLabel}`;
  document.title = `${baseGame.name || '浮生问道'} · v${baseGame.version || '?'}`;
  achievementCatalog = achievements;
  updateAchievementEntry();
  fillRootSelect(config);
  fillSelect('#path-select', config.paths);
  fillSelect('#monster-species-select', Object.fromEntries(Object.entries(config.monster_species || {}).map(([id, row]) => [id, row.name])));
  const speciesPlaceholder = new Option('请选择妖修种属', '', true, true);
  $('#monster-species-select').prepend(speciesPlaceholder);
  fillStartWorldSelect(config);
  const updateCreationFields = () => {
    fillStartWorldSelect(config);
    $('#monster-species-field').classList.toggle('hidden', $('#path-select').value !== 'monster' || !Object.keys(config.monster_species || {}).length);
  };
  $('#path-select').addEventListener('change', updateCreationFields);
  updateCreationFields();
  renderQuickStarts(config.quick_starts || []);
  window.CustomStart?.render(config, payload => mutate('/api/games', payload));
  renderExtensions(config.extensions || []);
  renderStartExtensionManager(config.extensions || []);
  renderSaveList(saves.games);
}

function renderSaveList(saves) {
  window.AuthoredTechniques?.lineages();
  const list = $('#save-list');
  list.replaceChildren();
  $('#save-count').textContent = saves.length ? `共 ${saves.length} 卷 · 最近落笔的旅程在前` : '尚无修行卷';
  if (!saves.length) {
    const empty = document.createElement('p'); empty.className = 'save-empty';
    empty.textContent = '开启新旅程，或导入旧存档，让前缘继续。'; list.appendChild(empty);
  }
  saves.forEach(save => {
    const row = document.createElement('div');
    row.className = 'save-entry';
    row.dataset.saveId = save.id;
    const button = document.createElement('button');
    button.className = 'save-resume';
    const saveVersion = save.game_version && save.game_version !== 'pre-1.0.0' ? ` · v${save.game_version}` : '';
    const title = document.createElement('strong'); title.textContent = save.name;
    const details = document.createElement('span'); details.textContent = `${save.realm_name || '修行者'} · ${save.layer || 1} 层 · ${save.age || 0} 岁 · ${save.world_name || '人界'}`;
    const meta = document.createElement('small');
    const savedAt = new Date(save.updated_at);
    meta.textContent = `${save.path_name || ''}${saveVersion} · ${Number.isNaN(savedAt.getTime()) ? '落笔时间未明' : savedAt.toLocaleString('zh-CN', {hour12:false})}`;
    const resume = document.createElement('span'); resume.className = 'save-resume-label'; resume.textContent = save.alive === false ? '回望此生 →' : '续接此生 →';
    button.append(title, details, meta, resume);
    if (save.compatible === false) {
      button.disabled = true;
      resume.textContent = '旧存档不兼容 · 请新建角色';
      meta.textContent = save.incompatibility;
    }
    button.onclick = () => loadGame(save.id);
    const exportButton = document.createElement('button'); exportButton.className = 'save-export';
    exportButton.textContent = '导出'; exportButton.setAttribute('aria-label', `导出存档：${save.name}`);
    exportButton.onclick = () => window.SaveTransfer?.exportSave(save.id);
    const remove = document.createElement('button');
    remove.className = 'save-delete';
    remove.textContent = '删除';
    remove.setAttribute('aria-label', `删除存档：${save.name}`);
    remove.onclick = () => {
      if (busy) return;
      openGameConfirm({title:'删除此存档', body:`确定删除「${save.name}」的存档吗？此操作无法撤销，其他存档和成就不受影响。`,
        confirmText:'确认删除', onConfirm:async () => {
          if (busy) return;
          busy = true; renderButtons();
          try {
            await api(`/api/games/${encodeURIComponent(save.id)}`, {method:'DELETE'});
            renderSaveList((await api('/api/games')).games);
            toast(`已删除「${save.name}」的存档`);
          } catch (error) { toast(error.message); }
          finally { busy = false; renderButtons(); }
        }});
    };
    const tools = document.createElement('div'); tools.className = 'save-entry-tools'; tools.append(exportButton, remove);
    row.append(button, tools);
    list.appendChild(row);
  });
  window.PanelPages?.paginate(list,{label:'存档'});
}

function updateAchievementEntry() {
  const progress = $('#achievement-entry-progress');
  if (progress && achievementCatalog) progress.textContent = `已解锁 ${achievementCatalog.unlocked} / ${achievementCatalog.total}`;
}

async function openAchievements() {
  if (busy) return;
  busy = true;
  try {
    achievementCatalog = await api('/api/achievements');
    updateAchievementEntry();
    renderAchievements(achievementCatalog);
    $('#start-screen').classList.add('hidden');
    $('#achievement-screen').classList.remove('hidden');
  } catch (error) { toast(error.message); }
  finally { busy = false; }
}

function closeAchievements() {
  $('#achievement-screen').classList.add('hidden');
  $('#start-screen').classList.remove('hidden');
}

function renderAchievements(catalog) {
  $('#achievement-summary').textContent = `已解锁 ${catalog.unlocked} / ${catalog.total} · 所有进度跨存档保留`;
  const root = $('#achievement-groups'); root.innerHTML = '';
  const sources = new Map();
  (catalog.achievements || []).forEach(achievement => {
    const source = achievement.source || {kind:'base', id:'base', name:'游戏本体'};
    const key = `${source.kind}:${source.id}`;
    if (!sources.has(key)) sources.set(key, {source, achievements:[]});
    sources.get(key).achievements.push(achievement);
  });
  [...sources.values()].sort((left, right) => {
    const order = {base:0, dlc:1, mod:2};
    return (order[left.source.kind] ?? 9) - (order[right.source.kind] ?? 9);
  }).forEach(group => {
    const section = document.createElement('section'); section.className = 'achievement-source';
    const head = document.createElement('div'); head.className = 'achievement-source-head';
    const title = document.createElement('h3');
    title.textContent = group.source.kind === 'base' ? '本体成就' : `${group.source.kind === 'dlc' ? 'DLC' : 'MOD'} · ${group.source.name}`;
    const progress = document.createElement('span');
    progress.textContent = `${group.achievements.filter(row => row.unlocked).length} / ${group.achievements.length}`;
    head.append(title, progress); section.appendChild(head);
    [['story','剧情成就'], ['cultivation','修炼成就']].forEach(([category, label]) => {
      const rows = group.achievements.filter(row => row.category === category);
      if (!rows.length) return;
      const categoryTitle = document.createElement('h4'); categoryTitle.className = 'achievement-category-title'; categoryTitle.textContent = label;
      const grid = document.createElement('div'); grid.className = 'achievement-grid';
      rows.forEach(achievement => {
        const row = document.createElement('div'); row.className = `achievement-row ${achievement.unlocked ? 'unlocked' : 'locked'}`;
        const medal = document.createElement('span'); medal.className = 'achievement-medal'; medal.textContent = achievement.unlocked ? '✓' : '？';
        const copy = document.createElement('div'); const name = document.createElement('b'); const condition = document.createElement('small');
        name.textContent = achievement.name; condition.textContent = `解锁条件：${achievement.description}`; copy.append(name, condition);
        if (achievement.unlocked) {
          const note = document.createElement('small'); note.className = 'achievement-unlock-note';
          const date = achievement.unlocked_at ? new Date(achievement.unlocked_at).toLocaleString('zh-CN') : '';
          note.textContent = `已解锁${achievement.player_name ? ` · ${achievement.player_name}` : ''}${date ? ` · ${date}` : ''}`; copy.appendChild(note);
        }
        row.append(medal, copy); grid.appendChild(row);
      });
      section.append(categoryTitle, grid);
    });
    root.appendChild(section);
  });
}

function queueAchievementToasts(achievements) {
  if (!achievements?.length || game?.settings?.achievement_popup === false) return;
  achievementToastQueue.push(...achievements);
  if (!achievementToastTimer) showNextAchievementToast();
}

function showNextAchievementToast() {
  const achievement = achievementToastQueue.shift();
  if (!achievement) { achievementToastTimer = null; return; }
  const node = $('#achievement-toast');
  $('#achievement-toast-name').textContent = achievement.name;
  $('#achievement-toast-description').textContent = achievement.description;
  node.classList.add('show');
  achievementToastTimer = setTimeout(() => {
    node.classList.remove('show');
    achievementToastTimer = setTimeout(showNextAchievementToast, 350);
  }, 3200);
}

function renderExtensions(extensions) {
  const list = $('#extension-list'); list.innerHTML = '';
  const loaded = extensions.filter(extension => extension.status === 'loaded').length;
  const baseVersion = configData?.base_game?.version || '?';
  $('#extension-summary').textContent = extensions.length ? `本体 v${baseVersion} · 已识别 ${extensions.length} · 已加载 ${loaded}` : `纯净本体 v${baseVersion}`;
  extensions.forEach(extension => {
    const row = document.createElement('div'); row.className = `extension-row ${extension.status}`;
    const status = extension.status === 'loaded' ? '已加载' : extension.status === 'disabled' ? '未启用' : '加载失败';
    const pending = extension.next_enabled == null ? '' : ` · 下次启动${extension.next_enabled ? '启用' : '禁用'}`;
    const title = document.createElement('b'); title.textContent = `${extension.kind_name} · ${extension.name} ${extension.version}`;
    const detail = document.createElement('small');
    detail.textContent = `${status}${pending}${extension.requires?.length ? ` · 依赖 ${extension.requires.join('、')}` : ''}${extension.description ? ` · ${extension.description}` : ''}`;
    row.append(title, detail);
    if (extension.error) { const error = document.createElement('small'); error.className = 'extension-error'; error.textContent = extension.error; row.appendChild(error); }
    list.appendChild(row);
  });
  if (!extensions.length) list.innerHTML = '<p class="empty">未安装任何 DLC 或 MOD；所有本体功能均可正常使用。</p>';
}

function renderStartExtensionManager(extensions) {
  const manager = $('#start-extension-manager');
  const list = $('#start-extension-list'); list.innerHTML = '';
  manager.classList.toggle('hidden', !extensions.length);
  extensions.forEach(extension => {
    const label = document.createElement('label'); label.className = 'start-extension-switch';
    const text = document.createElement('span'); text.textContent = extension.name;
    const kind = document.createElement('small'); kind.textContent = `${extension.kind_name}${extension.next_enabled == null ? '' : ' · 待重启'}`;
    text.appendChild(kind);
    const input = document.createElement('input'); input.type = 'checkbox';
    input.checked = extension.next_enabled == null ? !!extension.enabled : !!extension.next_enabled;
    input.disabled = extension.status === 'error';
    input.onchange = async () => {
      input.disabled = true;
      try {
        const result = await api(`/api/extensions/${encodeURIComponent(extension.id)}`, {
          method: 'POST', body: JSON.stringify({enabled: input.checked}),
        });
        extension.next_enabled = result.enabled;
        window.TutorialGuide?.configure(configData);
        renderStartExtensionManager(extensions);
        renderExtensions(extensions);
        toast(result.message);
      } catch (error) {
        input.checked = !input.checked; input.disabled = false; toast(error.message);
      }
    };
    label.append(text, input); list.appendChild(label);
  });
}

function renderQuickStarts(presets) {
  const list = $('#quick-start-list'); list.innerHTML = '';
  const groupFor = preset => preset.world === 'lost' ? '特殊境遇' : preset.realm_index >= 9 ? '上界仙途' : preset.realm_index >= 5 ? '高阶修行' : '初入仙途';
  const groups = new Map();
  presets.forEach(preset => {
    const group = groupFor(preset);
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(preset);
  });
  groups.forEach((entries, groupName) => {
    const section = document.createElement('details'); section.className = 'quick-start-group';
    section.open = list.childElementCount === 0;
    const heading = document.createElement('summary'); heading.className = 'quick-start-group-heading';
    heading.innerHTML = htmlText`<b>${groupName}</b><small>${entries.length} 项</small>`; section.appendChild(heading);
    const grid = document.createElement('div'); grid.className = 'quick-start-group-grid';
    entries.forEach(preset => {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'quick-start-button';
    button.dataset.presetId = preset.id; button.disabled = !preset.enabled;
    const pathName = configData?.paths?.[preset.path] || preset.path;
    const worldName = configData?.worlds?.[preset.world] || preset.world;
    const badge = preset.variant_label || '本体';
    const detail = preset.description || `${worldName} · ${pathName} · 使用对应境界的默认功法与行囊`;
    button.title = preset.enabled ? detail : preset.status || '当前不可用';
    button.innerHTML = htmlText`<span class="quick-start-title"><b>${preset.name}</b></span><span class="quick-start-meta"><span>${worldName} · ${preset.layer || 1}层</span><i>${badge}</i></span>`;
    button.setAttribute('aria-label', `${preset.name}，${pathName}，${worldName}，${preset.layer || 1}层，${badge}。${button.title}`);
    if (preset.select_path) {
      const wrapper = document.createElement('div'); wrapper.className = 'quick-start-species';
      const path = document.createElement('select'); path.dataset.quickPath = '1'; path.setAttribute('aria-label', '失落界面道途');
      path.append(new Option('请选择道途', ''));
      Object.keys(preset.path_presets).forEach(id => path.append(new Option(configData.paths[id], id)));
      const species = document.createElement('select'); species.dataset.quickSpecies = '1'; species.setAttribute('aria-label', '失落界面妖修种属');
      species.append(new Option('请选择妖修种属', ''));
      Object.entries(configData.monster_species || {}).forEach(([id, row]) => species.append(new Option(row.name, id)));
      const update = () => { species.hidden = path.value !== 'monster'; button.disabled = busy || !preset.enabled || !path.value || (path.value === 'monster' && !species.value); };
      path.onchange = species.onchange = update; update();
      button.onclick = () => startQuickGame(preset.id, path.value === 'monster' ? species.value : null, path.value);
      wrapper.append(path, species, button); grid.append(wrapper);
    } else if (preset.path === 'monster') {
      const wrapper = document.createElement('div'); wrapper.className = 'quick-start-species';
      const select = document.createElement('select'); select.setAttribute('aria-label', `${preset.name}种属`);
      select.append(new Option('请选择妖修种属', ''));
      Object.entries(configData?.monster_species || {}).forEach(([id, row]) => select.append(new Option(row.name, id)));
      select.disabled = !preset.enabled;
      button.disabled = true; select.onchange = () => { button.disabled = busy || !preset.enabled || !select.value; };
      button.onclick = () => startQuickGame(preset.id, select.value);
      wrapper.append(select, button); grid.append(wrapper);
    } else {
      if (preset.enabled) button.onclick = () => startQuickGame(preset.id);
      grid.appendChild(button);
    }
    });
    section.appendChild(grid); list.appendChild(section);
  });
}

async function startQuickGame(presetId, monsterSpeciesId = null, path = null) {
  const form = new FormData($('#new-game-form'));
  const payload = {inherit_from:form.get('inherit_from')||null, name: form.get('name') || '', gender:form.get('gender') || 'male', preset_id: presetId, monster_species_id:monsterSpeciesId};
  if (path) payload.path = path;
  if (form.get('seed')) payload.seed = Number(form.get('seed'));
  await mutate('/api/games', payload);
}

function fillRootSelect(config) {
  const select = $('#root-select');
  const groups = new Map();
  Object.entries(config.spirit_roots).forEach(([value, label]) => {
    const detail = config.spirit_root_details[value];
    const groupKey = `${detail.tier}-${detail.efficiency}`;
    if (!groups.has(groupKey)) {
      const group = document.createElement('optgroup'); group.label = `${detail.tier} · 效率 ×${detail.efficiency.toFixed(2)}`;
      groups.set(groupKey, group); select.appendChild(group);
    }
    const option = document.createElement('option'); option.value = value; option.textContent = label;
    groups.get(groupKey).appendChild(option);
  });
}

function fillSelect(selector, values) {
  Object.entries(values).forEach(([value, label]) => {
    const option = document.createElement('option'); option.value = value; option.textContent = label;
    $(selector).appendChild(option);
  });
}

function fillStartWorldSelect(config) {
  const select = $('#start-world-select');
  const previous = select.value;
  select.innerHTML = '';
  const path = $('#path-select').value;
  (config.start_worlds?.[path] || ['human']).forEach(world => {
    const option = document.createElement('option');
    option.value = world; option.textContent = config.worlds[world] || world;
    select.appendChild(option);
  });
  if ([...select.options].some(option => option.value === previous)) select.value = previous;
}

async function loadGame(id) {
  if (busy) return;
  busy = true; document.body.classList.add('busy'); renderButtons();
  try { render(await api(`/api/games/${id}`)); } catch (error) { toast(error.message); }
  finally { busy = false; document.body.classList.remove('busy'); renderButtons(); }
}

$('#new-game-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const payload = Object.fromEntries(form.entries());
  if (payload.seed) payload.seed = Number(payload.seed); else delete payload.seed;
  await mutate('/api/games', payload);
});

document.querySelectorAll('[data-action]').forEach(button => button.addEventListener('click', () => {
  if (button.dataset.action === 'treasure') { window.UtilityPanels.open('dungeon'); return; }
  mutate(`/api/games/${game.id}/advance`, {action: button.dataset.action, years: window.ThemeComposition?.units || 1});
}));

$('#new-game-button').onclick = showStart;
$('#restart-button').onclick = showStart;
$('#achievement-open').onclick = openAchievements;
$('#achievement-close').onclick = closeAchievements;
window.UtilityPanels?.init();
document.querySelectorAll('#history-filters input').forEach(input => input.addEventListener('change', () => {
  if (input.checked) historyFilters.add(input.value); else historyFilters.delete(input.value);
  if (game) renderHistory(game.history || []);
}));

async function mutate(path, payload) {
  if (busy) return;
  const trainingOperation=path.split('/').pop();
  if (trainingOperation==='owned-training' || trainingOperation==='disciple-gift' || trainingOperation==='mentorship-action' ||
      trainingOperation==='puppet-action' && ['infuse','pill','technique'].includes(payload?.action) ||
      trainingOperation==='family-action' && ['infuse','teach','gift_equipment'].includes(payload?.action) ||
      trainingOperation==='dao-companion' && ['gift_item','teach_technique'].includes(payload?.action)) {
    payload={...payload,expected_revision:game?.updated_at};
  }
  const sourceGameId = game?.id;
  const eventScene=path.endsWith('/choice')&&payload?.event_id===game?.pending_event?.id?window.EventScenes?.capture(game):null;
  if(path==='/api/games')payload={...payload,tutorial_enabled:window.TutorialGuide?.enabledForNewGame()||false};
  busy = true; document.body.classList.add('busy'); renderButtons();
  try { const result=await api(path, {method:'POST', body:JSON.stringify(payload)});render(result);if(eventScene)window.EventScenes?.settled(eventScene,result); }
  catch (error) {
    if (!error.status) console.error('游戏操作或界面更新失败', error);
    // Reconcile a stale display once without repeating a failed mutation.
    if (sourceGameId && game?.id === sourceGameId && path.startsWith(`/api/games/${sourceGameId}/`)) {
      try {
        const current = await api(`/api/games/${sourceGameId}`);
        if (game?.id === sourceGameId) render(current);
      } catch (refreshError) { console.error('操作失败后刷新存档状态失败', refreshError); }
    }
    toast(error.message);
  }
  finally { busy = false; document.body.classList.remove('busy'); renderButtons(); }
}

function showStart() {
  window.NpcMentions?.reset();
  window.PersonPages?.select('overview');
  window.NpcDevelopment?.reset();
  window.UtilityPanels?.reset();
  window.AuthoredTechniques?.lineages();
  window.UtilityPanels?.close('authored');
  window.EventScenes?.dispose();
  window.UtilityPanels?.close('trial-site');
  window.GameNavigation?.close({restoreFocus:false});
  window.UtilityPanels?.close('heavens');
  invalidateFormationPreview();
  window.TutorialGuide?.reset();
  window.GameThemes?.showStart();
  closeGameConfirm();
  game = null; $('#start-screen').classList.remove('hidden'); $('#achievement-screen').classList.add('hidden'); $('#game-screen').classList.add('hidden'); $('#new-game-button').classList.add('hidden');
  api('/api/games').then(saves => renderSaveList(saves.games)).catch(error => toast(error.message));
  api('/api/achievements').then(catalog => { achievementCatalog = catalog; updateAchievementEntry(); }).catch(() => {});
  ['asura-conversion','asura-body','asura-veins','asura-route','asura-domain','asura-powers','talisman', 'puppet-workshop','map', 'guixu', 'market', 'auction', 'exchange', 'merchant', 'ghost-parade', 'faction', 'intrigue', 'buddhist', 'buddhist-wish', 'sage', 'sage-inner-outer', 'war', 'world-npc', 'ranking', 'family', 'race', 'world-route', 'extension', 'spirit-field', 'personal-economy', 'inventory', 'secret-art', 'relationship', 'transformation', 'bloodline', 'ghost-soul', 'ghost-attachment', 'captive', 'crafting', 'tianji', 'formation', 'natal-artifact', 'heavenly-court', 'settings'].forEach(name => window.UtilityPanels?.close(name));
  formationDraftProfile = null;
  battleReportOpen = false;
  window.CombatReplay?.close();
  renderButtons();
}

function render(data) {
  window.UtilityPanels?.begin(data.id);
  game = data;
  window.BuildingAffairs?.bind(data,payload=>mutate(`/api/games/${data.id}/yaochi-action`,payload),payload=>mutate(`/api/games/${data.id}/upper-institution`,payload));
  window.NpcArt?.context(data);
  window.NpcMentions?.update(data);
  window.NpcDevelopment?.context(data,{api,mutate,busy:()=>busy});
  window.TrialSitePanel?.update(data, mutate, () => busy);
  window.DungeonPanel?.update(data, mutate, () => busy);
  window.HeavensPanel?.render(data,{api,toast,confirm:openGameConfirm,busy:()=>busy,
    refresh:async()=>render(await api(`/api/games/${game.id}`)),command:async(id,payload)=>{
    if(busy)return;
    busy=true;document.body.classList.add('busy');renderButtons();
    try{await api(`/api/games/${id}/heavens-command`,{method:'POST',body:JSON.stringify(payload)});render(await api(`/api/games/${id}`));}
    finally{busy=false;document.body.classList.remove('busy');renderButtons();}
  }});
  $('#start-screen').classList.add('hidden'); $('#achievement-screen').classList.add('hidden'); $('#game-screen').classList.remove('hidden'); $('#new-game-button').classList.remove('hidden');
  queueAchievementToasts(data.new_achievements || []);
  const p = data.player;
  window.CharacterSkins?.render(data, skin_id => mutate(`/api/games/${data.id}/character-skin`, {skin_id}));
  renderSecretArts(data.secret_arts || {});
  const transformationAvailable = data.transformation_system?.available !== false;
  const transformationDock = document.querySelector('[data-panel-target="transformation"]');
  transformationDock?.classList.toggle('hidden', !transformationAvailable);
  if (!transformationAvailable) window.UtilityPanels?.close('transformation');
  $('#player-name').textContent = p.name; $('#avatar').textContent = p.name.slice(0,1);
  $('#player-subtitle').textContent = `${p.spirit_root_display || p.spirit_root_name} · ${cultivationIdentity(p)} · ${p.world_name} · ${p.location_name}`;
  $('#slay-action span').textContent = p.path === 'monster'
    ? '猎杀异道不沾因果；击杀道修额外增长煞气'
    : '寻找弱者下手，夺宝但增加因果';
  $('#realm-name').textContent = p.awaiting_spirit_realm_crossing && p.world === 'human' ? `${p.realm_name} · 人界绝巅` : p.realm_name;
  let ranks=$('#cultivation-ranks');if(!ranks){ranks=document.createElement('p');ranks.id='cultivation-ranks';ranks.className='rank-triplet';$('#realm-name').after(ranks);}
  ranks.textContent=p.cultivation_ranks?`修为 ${p.cultivation_ranks.cultivation.name} · 炼体 ${p.cultivation_ranks.body.name} · 神识 ${p.cultivation_ranks.sense.name}`:'';
  const worldAge = p.world_age !== p.age ? ` · 世界纪年 ${p.world_age}` : '';
  $('#age-line').textContent = (p.lifespan == null ? `${p.age} 岁 · 寿元无尽` : `${p.age} 岁 · 寿元 ${p.lifespan}`) + worldAge;
  const tribulationLine = $('#tribulation-line');
  tribulationLine.classList.toggle('hidden', data.tribulation?.next_age == null);
  const tribulationCap = data.tribulation?.world_base_power_cap;
  tribulationLine.textContent = data.tribulation?.next_age == null ? '' : `雷劫：${data.tribulation.years_remaining} 年后 · 已历 ${data.tribulation.count} 次 · 累积雷威 ${number(data.tribulation.power || 0)}${tribulationCap == null ? '' : ` · 本界基础上限 ${number(tribulationCap)}`}`;
  meter('opportunity', p.opportunity, p.opportunity_required);
  if (p.opportunity_unbounded) {
    $('#opportunity-text').textContent = `${number(p.opportunity)} / 无尽`;
    $('#opportunity-bar').style.width = '100%';
  }
  let progressionNote = $('#upper-progression-note');
  if (!progressionNote) {
    progressionNote = document.createElement('p');
    progressionNote.id = 'upper-progression-note';
    progressionNote.className = 'rank-triplet';
    $('#cultivation-ranks').after(progressionNote);
  }
  progressionNote.textContent = data.breakthrough?.progression_note || '';
  progressionNote.classList.toggle('hidden', !progressionNote.textContent);
  renderQiMastery(p.qi_mastery || [], p.qi_gain_efficiencies || {});
  meter('hp', p.hp, p.max_hp, p.intrinsic_resources?.hp); meter('mp', p.mp, p.max_mp, p.intrinsic_resources?.mp);
  const energy = window.UpperEnergy.display(data);
  $('#mp-label').textContent = energy.label;
  $('#mp-meter').dataset.energyKind = energy.kind;
  if(energy.mode !== 'mana') meter('mp',energy.current,energy.maximum);
  if(energy.mode === 'conversion') $('#mp-text').textContent=`${Math.round(energy.current)}%`;
  $('#mp-meter').classList.toggle('blue', p.resource_kind !== 'immortal');
  $('#mp-meter').classList.toggle('purple', p.resource_kind === 'immortal');
  const immortalPower = p.immortal_power || {};
  $('#immortal-power-stat').classList.toggle('hidden', !immortalPower.visible);
  if (immortalPower.converted) {
    $('#immortal-power-state').textContent = '已完成转化 · 可发动仙家功法';
  } else {
    const stage = number(immortalPower.conversion_stage || 0);
    const total = number(immortalPower.conversion_total || 5);
    const ratio = Math.round(Number(immortalPower.usable_ratio || 0) * 100);
    const wait = number(immortalPower.wait_units_remaining || 0);
    const chance = Math.round(Number(immortalPower.current_trigger_chance || 0) * 100);
    const timing = wait > 0 ? `距下阶段最早触发还需 ${wait} 单位` : `当前触发率 ${chance}%`;
    $('#immortal-power-state').textContent = `转化 ${stage}/${total} · 可用上限 ${ratio}% · ${timing}`;
  }
  if (data.aperture?.native && !data.aperture.lower) {
    $('#immortal-power-stat').classList.remove('hidden');
    $('#immortal-power-stat dt').textContent = data.aperture.name;
    $('#immortal-power-state').textContent = `${energy.detail} · ${number(energy.current)} / ${number(energy.maximum)} · 本源法力 ${number(p.mp)} / ${number(p.max_mp)}`;
  } else $('#immortal-power-stat dt').textContent = '仙灵力';
  const ghost = data.ghost_system || {};
  $('#ghost-erosion-stat').classList.toggle('hidden', !ghost.available);
  $('#ghost-wangsheng-stat').classList.toggle('hidden', !ghost.available);
  $('#ghost-system-panel').classList.toggle('hidden', !ghost.available);
  if (ghost.available) {
    $('#ghost-erosion').textContent = `${Number(ghost.erosion_rate_pp || 0).toFixed(4)}%`;
    $('#ghost-wangsheng').textContent = number(ghost.wangsheng || 0);
    $('#ghost-system-title').textContent = '魂蚀、往生与轮回';
    const ihp = ghost.intrinsic_hp || {}, imp = ghost.intrinsic_mp || {};
    const erosionTime = ghost.erosion_time || {};
    const erosionClock = `魂蚀计时 ${formatDecimal(erosionTime.elapsed_equivalent_years || 0)}/${number(erosionTime.time_unit_years || p.time_unit_years)} 年（${precisePercent(erosionTime.progress_ratio || 0)}）`;
    const markText = ghost.effective_marks ? ` · 本境有效轮回 ${ghost.effective_marks} 次（突破 +${percent(ghost.breakthrough_bonus)}）` : '';
    const capText = `最终有效突破率封顶 ${percent(ghost.breakthrough_probability_cap || .98)}${ghost.erosion_growth_stopped?' · 已达九阶，魂蚀率永久停止增长':''}`;
    $('#ghost-system-summary').textContent = ghost.suspended
      ? `${ghost.suspension_reason} · 本魂 HP ${number(ihp.current)}/${number(ihp.reference)} · MP ${number(imp.current)}/${number(imp.reference)} · ${capText}`
      : `${ghost.soul_integrity?.label || '魂基'} · ${erosionClock} · 魂基 HP ${number(ihp.current)}/${number(ihp.reference)}（承载 ${percent(ihp.carry_ratio)}） · MP ${number(imp.current)}/${number(imp.reference)}（承载 ${percent(imp.carry_ratio)}）${markText} · ${capText} · 历史最高 ${ghost.highwater?.name || '未记录'}`;
    const hpDetail = `本体魂基 ${number(ihp.current)} / ${number(ihp.reference)}；本体承载 ${precisePercent(ihp.carry_ratio)}；外物原始 +${number(ihp.external_raw)}，实际 +${number(ihp.external_effective)}`;
    const mpDetail = `本体魂基 ${number(imp.current)} / ${number(imp.reference)}；本体承载 ${precisePercent(imp.carry_ratio)}；灵根法力容量 ×${Number(p.spirit_root_mana_multiplier || 1).toFixed(2)}；外物原始 +${number(imp.external_raw)}，实际 +${number(imp.external_effective)}`;
    $('#hp-text').title = hpDetail; $('#hp-text').dataset.tooltip = hpDetail;
    $('#mp-text').title = mpDetail; $('#mp-text').dataset.tooltip = mpDetail;
    $('#ghost-integrity-detail').textContent = `${erosionClock}；所有行动共享此进度，只有累计满一个当前境界时间单位才结算魂蚀。魂体完整度 ${precisePercent(ghost.soul_integrity?.ratio || 0)}（${ghost.soul_integrity?.label || '未知'}）。HP：${hpDetail}。MP：${mpDetail}。`;
    const imprintRows = ghost.imprints || [];
    $('#ghost-imprint-list').textContent = imprintRows.length
      ? `轮回印记（共 ${number(ghost.total_imprints)}）：${imprintRows.map(row => `${row.realm_name}${row.layer}层 ×${row.count}`).join('；')}。当前道路有效 ${number(ghost.effective_marks)} 枚，经验加成 ${percent(ghost.breakthrough_bonus)}。最近轮回锚点：${ghost.last_anchor?.name || '无'}。`
      : '轮回印记：当前修炼体系没有可记录的瓶颈。';
    const preview = ghost.reincarnation_preview;
    $('#ghost-reincarnation-preview').classList.toggle('hidden', !preview);
    $('#ghost-reincarnation-preview').textContent = preview
      ? `本次轮回预览：${preview.source} → ${preview.destination}；新增本境第 ${preview.next_imprint_count} 枚印记，${preview.affected_road}突破经验 +${percent(preview.added_bonus)}；往生 ${preview.wangsheng_before} → 0；魂蚀率保持 ${Number(preview.erosion_rate_pp).toFixed(4)}%；魂基 HP ${number(preview.intrinsic_hp_current)}、MP ${number(preview.intrinsic_mp_current)} 均不恢复；本体曾修至 ${preview.highwater}，来世超过这一层后，突破才会再增加魂基气血与法力。`
      : '';
    $('#ghost-wangsheng-action').textContent = `往生息蚀 · ${ghost.wangsheng_cost} 点`;
    $('#ghost-wangsheng-action').title = `魂蚀率 -${Number(ghost.wangsheng_reduction_pp || 0).toFixed(4)} 个百分点；不恢复既有魂伤`;
    $('#ghost-wangsheng-all-action').textContent = `尽数往生 · ${number(ghost.wangsheng_available_uses)} 次`;
    $('#ghost-wangsheng-all-action').title = '一次消耗当前能够支付的全部往生次数；魂蚀率最低为 0，溢出的压制不会恢复魂基';
    $('#ghost-reincarnate-action').classList.toggle('hidden', !ghost.can_reincarnate);
    renderGhostPhaseTwo(ghost.phase_two || {});
  } else {
    $('#hp-text').removeAttribute('title'); $('#hp-text').removeAttribute('data-tooltip');
    const manaDetail = `灵根法力容量 ×${Number(p.spirit_root_mana_multiplier || 1).toFixed(2)}；战斗耗蓝差在同一小境界最明显，随双方小境界与大境界差距递减`;
    $('#mp-text').title = manaDetail; $('#mp-text').dataset.tooltip = manaDetail;
    renderGhostPhaseTwo({enabled:false});
  }
  const combatNode = $('#combat-power');
  combatNode.textContent = number(p.combat_power);
  const combatHint = `当前境界期望战斗力：${number(p.expected_combat_power)}。${p.combat_power_assessment}`;
  combatNode.title = combatHint; combatNode.dataset.tooltip = combatHint;
  $('#karma').textContent = number(p.karma);
  $('#sha-qi').textContent = number(p.sha_qi || 0);
  $('#renown').textContent = number(p.renown);
  $('#infamy').textContent = number(p.infamy || 0);
  $('#infamy').title = p.infamy_assessment || '';
  $('#battle-power').textContent = number(p.battle_power || p.combat_power);
  $('#heart-demon-stat').classList.toggle('hidden', p.heart_demon == null);
  $('#heart-demon').textContent = p.heart_demon == null ? '' : number(p.heart_demon);
  $('#effective-karma').textContent = `${number(p.effective_karma)} × ${p.karma_factor}`;
  $('#technique').textContent = p.technique ? `${p.technique.name} Lv.${p.technique.level}` : '尚未获得';
  renderTechniques(p.technique_slots);
  renderKnownTechniques(p.known_techniques || []);
  renderPersonalTraits(p, data);
  renderTransformationSystem(data.transformation_system || {});
  renderMonsterBloodline(data.monster_bloodline || {});
  renderSocialPanels(data);
  renderWanted(data.wanted || []);
  renderPrison(data.imprisonment);
  $('#root-efficiency').textContent = `×${Number(p.cultivation_efficiency || 0).toFixed(2)}`;
  $('#root-efficiency').title = `灵根基础 ×${p.spirit_root_efficiency.toFixed(2)}；法力容量 ×${Number(p.spirit_root_mana_multiplier || 1).toFixed(2)}；战斗耗蓝影响在同一小境界完整生效，境界差越大越弱；最终机缘效率已计入主修功法、物品与气环境`;
  const qi = p.qi_environment || {};
  $('#qi-environment').textContent = (qi.display || []).map(entry => `${entry.name}${number(entry.concentration)}`).join(' · ');
  $('#qi-environment').title = qi.main_multiplier == null ? '尚无主修功法' : `当前主修环境倍率 ×${Number(qi.main_multiplier).toFixed(3)}`;
  const bodyCultivation = data.body_cultivation || {};
  $('#body-training').textContent = p.body_training
    ? `${p.body_training}/100 层${bodyCultivation.technique ? ` · 《${bodyCultivation.technique.name}》` : ''}${bodyCultivation.training_speed_multiplier > 1 ? ` · 修炼×${Number(bodyCultivation.training_speed_multiplier).toFixed(1)}` : ''}`
    : (bodyCultivation.technique ? `0/100 层 · 《${bodyCultivation.technique.name}》${bodyCultivation.training_speed_multiplier > 1 ? ` · 修炼×${Number(bodyCultivation.training_speed_multiplier).toFixed(1)}` : ''}` : '未入门');
  const sense = p.divine_sense || {};
  $('#divine-sense').textContent = `${p.cultivation_ranks?.sense?.name || ''} · Lv.${sense.level || 0} · 御傀 ${sense.used || 0}/${sense.capacity || 0}`;
  $('#divine-sense').title = sense.technique ? `《${sense.technique.name}》· 当前环境 ×${Number(sense.technique.environment_multiplier || 0).toFixed(3)}` : '尚未配置神识功法';
  $('#player-race').textContent = p.lineage_race_name === p.allegiance_race_name
    ? p.lineage_race_name
    : `血缘 ${p.lineage_race_name} · 势力 ${p.allegiance_race_name}`;
  $('#player-gender').textContent = p.gender_name || (p.gender === 'female' ? '女' : '男');
  $('#action-heading').textContent = p.time_unit_years === 1 ? '这一年，你将如何度过？' : `未来 ${p.time_unit_years} 年，你将如何度过？`;
  $('#time-unit-hint').textContent = `当前境界每个修炼行动单位最多流逝 ${p.time_unit_years} 年；炼体圆满即停，神识经验逐年累计并保留。切磋、生擒、灭杀、睦邻不耗时，每种当年一次；期间收益、寿元、NPC 修炼、突破与陨落均逐年结算。重大事件会在发生年份中断本期行动。`;
  const breakthrough = data.breakthrough || {};
  $('#breakthrough-panel').classList.toggle('hidden', !breakthrough.ready || !!data.monster_bloodline?.awaiting_evolution);
  $('#breakthrough-title').textContent = breakthrough.target_realm ? `冲击${breakthrough.target_realm}` : '境界瓶颈';
  $('#breakthrough-action').textContent = breakthrough.action_label || '突破瓶颈';
  const chanceText = breakthrough.chance ? `本次成功率 ${percent(breakthrough.chance.final)}（基础 ${percent(breakthrough.chance.base)}${breakthrough.chance.trait_bonus ? `，特质 +${percent(breakthrough.chance.trait_bonus)}` : ''}${breakthrough.chance.technique_secret_bonus ? `，其中功法秘术 +${percent(breakthrough.chance.technique_secret_bonus)}` : ''}${breakthrough.chance.wish_base_bonus ? `，其中愿力 +${percent(breakthrough.chance.wish_base_bonus)}` : ''}${breakthrough.chance.concubine_base_bonus ? `，其中侍妾关系 +${percent(breakthrough.chance.concubine_base_bonus)}` : ''}${breakthrough.chance.pity_bonus ? `，连续失败保底 +${percent(breakthrough.chance.pity_bonus)}` : ''}${breakthrough.chance.aid_bonus ? `，丹药 +${percent(breakthrough.chance.aid_bonus)}` : ''}${breakthrough.chance.reincarnation_bonus ? `，轮回经验 +${percent(breakthrough.chance.reincarnation_bonus)}` : ''}${breakthrough.chance.devouring_bonus ? `，吞噬元神 +${percent(breakthrough.chance.devouring_bonus)}` : ''}${breakthrough.chance.companion_bonus ? `，道侣同修 +${percent(breakthrough.chance.companion_bonus)}` : ''}${breakthrough.chance.artifact_bonus ? `，法宝 +${percent(breakthrough.chance.artifact_bonus)}` : ''}${breakthrough.chance.body_training_bonus ? `，炼体 +${percent(breakthrough.chance.body_training_bonus)}` : ''}${breakthrough.chance.optimal_state_bonus ? `，状态极佳 +${percent(breakthrough.chance.optimal_state_bonus)}` : ''}${breakthrough.chance.sage_bonus ? `，学说 ${(breakthrough.chance.sage_bonus > 0 ? '+' : '')}${percent(breakthrough.chance.sage_bonus)}` : ''}${breakthrough.chance.natal_origin_penalty ? `，本源损伤 -${percent(breakthrough.chance.natal_origin_penalty)}` : ''}${breakthrough.chance.heart_demon_penalty ? `，心魔 -${percent(breakthrough.chance.heart_demon_penalty)}` : ''}）` : '';
  const aidText = breakthrough.active_aids?.length ? ` 已服：${breakthrough.active_aids.map(item => item.name).join('、')}。` : '';
  $('#breakthrough-reason').textContent = breakthrough.met ? `${chanceText}。可继续整备后再冲关。${aidText}` : breakthrough.reason;
  $('#body-breakthrough-panel').classList.toggle('hidden', !bodyCultivation.ready);
  $('#body-breakthrough-title').textContent = bodyCultivation.target_layer ? `冲击炼体${bodyCultivation.target_layer}层` : '炼体已达极限';
  const bodyChance = bodyCultivation.chance;
  $('#body-breakthrough-reason').textContent = bodyChance
    ? `成功率 ${percent(bodyChance.final)}（基础 ${percent(bodyChance.base)}${bodyChance.technique_bonus ? `，功法 +${percent(bodyChance.technique_bonus)}` : ''}${bodyChance.technique_secret_bonus ? `，功法秘术 +${percent(bodyChance.technique_secret_bonus)}` : ''}${bodyChance.pity_bonus ? `，累计保底 +${percent(bodyChance.pity_bonus)}` : ''}）；失败保留七成积累。`
    : '';
  const bodyTrain = $('#body-train-action');
  bodyTrain.querySelector('span').textContent = !bodyCultivation.technique
    ? '需要先获得并配置一部炼体功法'
    : bodyCultivation.layer >= bodyCultivation.max_layer
      ? '肉身已达一百层极限'
      : bodyCultivation.ready
        ? '积累圆满，请先手动冲击下一层'
        : `积累 ${number(bodyCultivation.progress || 0)}/${number(bodyCultivation.required || 0)} · 《${bodyCultivation.technique.name}》`;
  const senseTrain = $('#sense-train-action');
  senseTrain.querySelector('span').textContent = !sense.technique
    ? '需要先获得并配置一部神识功法'
    : `经验 ${number(sense.level_experience || 0)}/${number(sense.next_level_experience || 0)} · 《${sense.technique.name}》`;
  const senseBreakthrough = $('#sense-breakthrough-action');
  senseBreakthrough.classList.toggle('hidden', !sense.technique);
  senseBreakthrough.querySelector('b').textContent = `突破神识至 ${Number(sense.level || 0) + 1} 级`;
  senseBreakthrough.querySelector('span').textContent = `消耗 ${number(sense.next_level_experience || 0)} 经验；境界自动提升神识时不消耗经验`;
  const cultivate = $('#cultivate-action');
  cultivate.querySelector('b').textContent = p.spirit_root === 'none' ? '打熬筋骨' : '潜心修炼';
  cultivate.querySelector('span').textContent = p.spirit_root === 'none' ? '寻求凡人炼体机缘' : '稳定积累机缘';
  const crossing = $('#spirit-crossing-action');
  const canNormalCross = p.path !== 'demonic' && !p.cultivation_suppressed && p.world === 'human' && p.realm_index === 5 && p.layer <= 3 && !p.spirit_realm_attempted && p.alive;
  const trueDemonGate = data.demonic_system?.true_demon_ascension;
  const canDemonicCross = !p.cultivation_suppressed && !!trueDemonGate?.available;
  const canCelestialCross = !!data.world_travel?.can_ascend_celestial;
  const canAsuraCross = !!data.world_travel?.can_ascend_asura;
  const canCross = canNormalCross || canDemonicCross || canCelestialCross || canAsuraCross;
  const companionCanCross = canNormalCross && data.dao_companion?.alive && data.dao_companion.world === 'human'
    && data.dao_companion.realm_index === 5 && data.dao_companion.layer <= 3;
  const crossingFriends = canNormalCross ? (data.dao_friends || []).filter(friend =>
    isFreeRelationship(friend) && friend.world === 'human' && friend.realm_index === p.realm_index
  ) : [];
  crossing.classList.toggle('hidden', !canCross);
  crossing.dataset.operation = canCelestialCross ? 'celestial-ascension' : canAsuraCross ? 'asura-ascension' : 'spirit-crossing';
  crossing.querySelector('b').textContent = canCelestialCross ? '渡劫飞升' : canAsuraCross ? '飞升修罗界' : canDemonicCross ? (p.world === 'human' ? '偷渡魔界' : '偷渡真魔界') : `偷渡${data.world_travel?.ascension_destination === 'hell' ? '地狱界' : p.path === 'monster' ? '妖界' : '灵界'}`;
  crossing.querySelector('span').textContent = canCelestialCross
    ? '开启九重飞升判定；第三、六、九关为可受雷伤减免影响的仙雷'
    : canAsuraCross
    ? '开启九重修罗天魔劫；第三、六、九关为可受雷伤减免影响的兵雷'
    : canDemonicCross
    ? (p.world === 'demon' && trueDemonGate
      ? `魔气等级 ${trueDemonGate.current_demon_qi_level}/${trueDemonGate.required_demon_qi_level}；未达要求仍可强行飞升，但会直接陨落；傀儡也无法携带`
      : '跨越界壁时无法携带任何傀儡，现有傀儡将全部遗失')
    : `${companionCanCross
      ? `你与${data.dao_companion.name}同为化神初期，道侣将安全同行`
      : '一次机会，连续通过信物、HP 与战力三重死关'}${crossingFriends.length ? `；另有 ${crossingFriends.length} 位同境道友愿冒险同行（生还率较低）` : ''}`;
  const worldTravel = data.world_travel || {};
  const crossWorld = $('#cross-world-action');
  const crossWorldSecondary = $('#cross-world-secondary-action');
  const routes = worldTravel.routes || [];
  [crossWorld, crossWorldSecondary].forEach((button, index) => {
    const route = routes[index];
    button.classList.toggle('hidden', !route);
    button.dataset.destination = route?.destination || '';
    const prefix = index ? '#cross-world-secondary' : '#cross-world';
    $(`${prefix}-title`).textContent = route?.label || '跨界移动';
    $(`${prefix}-hint`).textContent = route?.hint || '';
  });
  $('#seed-label').textContent = `天机数 ${data.seed}`;
  $('#world-news-debug').textContent = `跨界 Debug：${data.debug_world_news ? '开' : '关'}`;
  $('#world-news-debug').classList.toggle('active', !!data.debug_world_news);
  window.BuddhistWish?.render(data.buddhist_system || {}, data, payload => mutate(`/api/games/${data.id}/buddhist-action`, payload));
  window.ImmortalAperturePanel?.render(data.aperture || {}, payload=>mutate(`/api/games/${data.id}/aperture-action`,payload),{pending:!!data.pending_event,alive:data.player.alive});
  window.UpperInstitutionPanel?.render(data,payload=>mutate(`/api/games/${data.id}/upper-institution`,payload));
  window.SoulPanel?.render(data,payload=>mutate(`/api/games/${data.id}/soul`,payload));
  window.AuthoredTechniques?.render(data,payload=>api(`/api/games/${data.id}/authored-technique`,{method:'POST',body:JSON.stringify(payload)}),payload=>payload.action==='upgrade'?mutate(`/api/games/${data.id}/technique-upgrade`,{technique_id:payload.id}):mutate(`/api/games/${data.id}/authored-technique`,payload));
  window.ImmortalArtifacts?.render(data,payload=>mutate(`/api/games/${data.id}/immortal-artifact`,payload));
  window.MonsterCivilizationsPanel?.render(data,payload=>api(`/api/games/${data.id}/civilizations-view`,{method:'POST',body:JSON.stringify(payload)}),payload=>mutate(`/api/games/${data.id}/civilizations-action`,payload));
  window.UpperVoisinagePanel?.render(data,payload=>mutate(`/api/games/${data.id}/upper-voisinage`,payload));
  window.MonsterBody?.render(data,payload=>mutate(`/api/games/${data.id}/upper-voisinage`,payload));
  window.GhostBody?.render(data,payload=>mutate(`/api/games/${data.id}/upper-voisinage`,payload));
  window.CombatPlanPanel?.render(data, payload=>mutate(`/api/games/${data.id}/combat-plan`,payload));
  window.ImmortalEconomyPanel?.render(data, payload=>mutate(`/api/games/${data.id}/yaochi-action`,payload), payload=>mutate(`/api/games/${data.id}/immortal-action`,payload));
  window.DoctrinePanel?.render(data.doctrines || {}, payload => mutate(`/api/games/${data.id}/doctrine-action`, payload), {pending:!!data.pending_event, alive:data.player.alive, confirm:openGameConfirm, immortal:payload=>mutate(`/api/games/${data.id}/immortal-action`, payload)});
  window.FleetNetworkPanel?.render(data.personal_economy || {}, data.fleet_network || {}, payload => mutate(`/api/games/${data.id}/fleet-action`, payload), {
    isCurrent: () => game === data,
    loadGoods: async () => (await api('/api/fleet-goods')).goods,
  });
  window.LocalEconomy?.prepare(data.map?.economy,data,payload=>mutate(`/api/games/${data.id}/local-market-trade`,payload),payload=>mutate(`/api/games/${data.id}/fleet-action`,payload));
  UtilityPanels.schedule('inventory',()=>{renderInventory(p.inventory);window.PanelPages?.refresh(data.id);}); renderArtSkills(data.art_skills || []); UtilityPanels.schedule('spirit-field',()=>renderSpiritField(data.spirit_field || {})); renderDemonicSystem(data.demonic_system || {}); renderAsura(data.asura || {}); UtilityPanels.schedule('map',()=>{renderMap(data.map, data.auction_system);window.ExplorationPanel?.renderMap(data,mutate);}); window.GuixuPanel?.render(data.guixu_tide || {}, payload => mutate(`/api/games/${data.id}/guixu-action`, payload)); renderMarket(data.market); renderAuction(data.auction_system || {}); renderExchange(data.exchange_system || {}); window.MerchantPanel?.render(data.merchant_system || {}, payload => mutate(`/api/games/${data.id}/merchant-action`, payload), {debug:!!configData?.console_available && !!window.DebugConsole?.active(), debugGrant:alliance_id=>mutate(`/api/games/${data.id}/merchant-debug-hq`,{alliance_id}), preview:payload=>api(`/api/games/${data.id}/merchant-preview`,{method:"POST",body:JSON.stringify(payload)})}); renderFaction(data.faction); renderIntrigue(data.intrigue_system || {}); renderSageSystem(data.sage_system || {}); window.BuddhistPanel?.render(data.buddhist_system || {}, payload => mutate(`/api/games/${data.id}/buddhist-action`, payload), {pending:!!data.pending_event,alive:data.player.alive}); renderWars(data.war_system || {}); renderFamily(data.family, data.governance); renderWorldNpcs(data.world_npcs || []); renderSpiritRanking(data.spirit_ranking); renderRaceSystem(data.race_system); renderWorldRoute(data.world_route); renderTianji(data.tianji_artifacts || {}); renderCrafting(data.crafting_system || {}); renderFormation(data.formation_system || {}); renderNatalArtifact(data.natal_artifact || {}); renderHeavenlyCourt(data.heavenly_court || {}); renderHistory(data.history); renderSettings(data.settings || {}); renderBattleReport(data.last_combat_report); renderEvent(); window.ExplorationPanel?.render(data, mutate);
  $('#ending-card').classList.toggle('hidden', p.alive);
  $('#death-reason').textContent = p.death_reason || '';
  bindBuildingControls();
  window.ImmortalNavigation?.render(data,payload=>mutate(`/api/games/${data.id}/yaochi-action`,payload));
  window.GameThemes?.render(data);
  // First load enters the game in GameThemes; event art must see that state.
  window.EventScenes?.render(data);
  renderPostBattlePossession();
  renderButtons();
  window.TutorialGuide?.render(data,payload=>mutate(`/api/games/${data.id}/tutorial`,payload));
  window.GameNavigation?.refresh();
  window.PanelPages?.refresh(data.id);
}

function renderPostBattlePossession() {
  const pending = game?.pending_event;
  const active = !game?.player?.alive && pending?.id === 'SYS_POST_BATTLE_POSSESSION';
  const panel = $('#post-battle-possession');
  const choices = $('#post-battle-possession-choices');
  panel.classList.toggle('hidden', !active);
  choices.innerHTML = '';
  if (!active) return;
  (pending.choices || []).forEach(choice => {
    const button = document.createElement('button');
    button.className = 'post-battle-possession-choice';
    button.textContent = choice.text;
    button.disabled = busy || choice.enabled === false;
    button.onclick = () => mutate(`/api/games/${game.id}/post-battle-possession`, {target_id:choice.id});
    choices.appendChild(button);
  });
}

const craftingStatOrder = ['combat_power','max_hp','max_mp','opportunity_efficiency','body_training_efficiency','divine_sense_efficiency','tribulation_reduction','breakthrough_bonus'];

function craftingPayload() {
  const allocations = {};
  document.querySelectorAll('#crafting-allocations input[data-stat]').forEach(input => allocations[input.dataset.stat] = Number(input.value || 0));
  return {
    mold_id:$('#crafting-mold').value, primary_id:$('#crafting-primary').value,
    secondary_a_id:$('#crafting-secondary-a').value, secondary_b_id:$('#crafting-secondary-b').value,
    quench_id:$('#crafting-quench').value, name:$('#crafting-name').value, allocations,
    target_artifact_id:$('#crafting-target')?.value || '',
    forge_kind:$('#crafting-forge-kind')?.value || 'replica',
  };
}

function renderTianji(system) {
  const panel = $('#tianji-card'), dock = document.querySelector('[data-panel-target="tianji"]');
  panel?.classList.toggle('hidden', !system.available); dock?.classList.toggle('hidden', !system.available);
  $('#tianji-debug-lv5')?.classList.toggle('hidden', !configData?.console_available || !window.DebugConsole?.active() || !system.available);
  if (!system.available) { window.UtilityPanels?.close('tianji'); return; }
  UtilityPanels.schedule('tianji', () => paintTianji(system));
}

function paintTianji(system) {
  $('#tianji-heading').textContent = `已识 ${system.known_count || 0} / 100 · 生成代 ${system.generation_version} · ${system.world_name || '当前界面'}单件战力${system.world_combat_power_cap == null ? '完全解放' : `上限 ${number(system.world_combat_power_cap)}`}`;
  const root = $('#tianji-ranking'); root.innerHTML = '';
  (system.artifacts || []).forEach(artifact => {
    const row = document.createElement('details'); row.className = `tianji-rank-row knowledge-${artifact.knowledge_level}`;
    const summary = document.createElement('summary');
    const rank = document.createElement('b'); rank.textContent = `第 ${artifact.rank} 位`;
    const name = document.createElement('span'); name.textContent = artifact.name;
    const level = document.createElement('small'); level.textContent = `情报 Lv${artifact.knowledge_level}`;
    summary.append(rank, name, level); row.appendChild(summary);
    const detail = document.createElement('div'); detail.className = 'tianji-rank-detail';
    const lines = [
      `胎模：${artifact.mold_name || '???'}`,
      `伤害类型：${artifact.damage_type || "???"} · 基础战力：${artifact.base_combat_power == null ? '???' : number(artifact.base_combat_power)}`,
      artifact.player_crafted ? '玩家法宝按当前单件战力参与排名' : '神机榜值为原始战力，不随温养、镶嵌或界面压制改变',
      `来源世界：${artifact.origin_world_name || '???'}`,
      `器述：${artifact.description || '???'}`,
    ];
    lines.forEach(text => { const p=document.createElement('p'); p.textContent=text; detail.appendChild(p); });
    if (artifact.gameplay_tendency) { const p=document.createElement('p'); p.className='tianji-tendency'; p.textContent=`玩法倾向：${artifact.gameplay_tendency}`; detail.appendChild(p); }
    const groups = artifact.effect_groups;
    if (groups) {
      [['foundation','器基'],['core','核心器理'],['derived','衍生器理']].forEach(([key,label]) => {
        if (!groups[key]?.length) return;
        const title=document.createElement('h5'); title.className='tianji-effect-group'; title.textContent=label; detail.appendChild(title);
        groups[key].forEach(effect => { const p=document.createElement('p'); p.textContent=`【${effect.name}】${effect.description}`; detail.appendChild(p); });
      });
    } else if (artifact.effects) artifact.effects.forEach(effect => { const p=document.createElement('p'); p.textContent=`【${effect.name}】${effect.description}`; detail.appendChild(p); });
    if (artifact.recipe_clues) { const p=document.createElement('p'); p.textContent=`真方线索：${artifact.recipe_clues.map(tags => tags.join(' / ')).join('；')}`; detail.appendChild(p); }
    if (artifact.recipe) { const p=document.createElement('p'); p.textContent=`完整真方：${artifact.recipe.join(' · ')}`; detail.appendChild(p); }
    if (artifact.holder) { const p=document.createElement('p'); p.textContent=`持有者追踪：${artifact.holder.name}${artifact.holder.world_name ? ` · ${artifact.holder.world_name}` : ''}`; detail.appendChild(p); }
    const actions=document.createElement('div'); actions.className='tianji-actions';
    if ((system.owned_definition_ids || []).includes(artifact.id)) { const active=system.active_definition_id===artifact.id; const button=document.createElement('button'); button.textContent=active?'卸下神机位':'设为当前神机'; button.onclick=()=>mutate(`/api/games/${game.id}/tianji-action`,{action:active?'deactivate':'activate',artifact_id:artifact.id}); actions.appendChild(button); }
    detail.appendChild(actions); row.appendChild(detail); root.appendChild(row);
  });
}

function craftingStatText(stat, value, names) {
  const numeric = Number(value || 0);
  const shown = stat.endsWith('efficiency') || stat.endsWith('reduction') || stat === 'breakthrough_bonus'
    ? percent(numeric) : number(numeric);
  return `${names[stat] || stat} +${shown}`;
}

function renderCrafting(system) {
  const panel = $('#crafting-card'), dock = document.querySelector('[data-panel-target="crafting"]');
  panel.classList.toggle('hidden', !system.visible); dock?.classList.toggle('hidden', !system.visible);
  if (!system.visible) { window.UtilityPanels?.close('crafting'); return; }
  UtilityPanels.schedule('crafting', () => paintCrafting(system));
}

function paintCrafting(system) {
  const targets = game?.tianji_artifacts?.targets || [];
  $('#crafting-tianji-mode').classList.toggle('hidden', !game?.tianji_artifacts?.available);
  const targetSelect = $('#crafting-target'); targetSelect.innerHTML = '';
  targets.forEach(target => { const option=document.createElement('option'); option.value=target.id; option.textContent=`第 ${target.rank} 位 · ${target.name} · Lv${target.knowledge_level}`; targetSelect.appendChild(option); });
  $('#crafting-mode').value = 'free';
  $('#crafting-mode').onchange = updateCraftingMode;
  updateCraftingMode();
  $('#crafting-heading').textContent = `炼器 · 材料 ${system.materials?.length || 0} · 包裹成品 ${system.active_count || 0}`;
  const moldSelect = $('#crafting-mold'); moldSelect.innerHTML = '';
  (system.molds || []).forEach(mold => {
    const option = document.createElement('option'); option.value = mold.id;
    option.textContent = `${mold.name} · ${mold.rule.name}：${mold.rule.description}`; moldSelect.appendChild(option);
  });
  const fillMaterials = (selector, role) => {
    const select = $(selector); select.innerHTML = '';
    const placeholder = document.createElement('option'); placeholder.value = ''; placeholder.textContent = `选择${role === 'primary' ? '主材' : role === 'secondary' ? '辅材' : '淬火材料'}`; select.appendChild(placeholder);
    (system.materials || []).filter(row => row.roles?.includes(role)).forEach(material => {
      const option = document.createElement('option'); option.value = material.id;
      const effect = material.role_effects?.[role]?.description || '';
      option.textContent = `${material.name} · ${material.state} · 价值 ${number(material.material_value)} · ${effect}`;
      select.appendChild(option);
    });
  };
  fillMaterials('#crafting-primary', 'primary'); fillMaterials('#crafting-secondary-a', 'secondary');
  fillMaterials('#crafting-secondary-b', 'secondary'); fillMaterials('#crafting-quench', 'quench');

  const allocations = $('#crafting-allocations'); allocations.innerHTML = '';
  craftingStatOrder.forEach(stat => {
    const label = document.createElement('label'); const title = document.createElement('span');
    const input = document.createElement('input'); const cost = Number(system.stat_costs?.[stat] || 1);
    title.textContent = `${system.stat_names?.[stat] || stat} · 每点占 ${Number.isInteger(cost) ? cost : cost.toFixed(1)}`;
    input.type = 'number'; input.min = '0'; input.max = String(system.budget || 0); input.step = '1'; input.value = '0'; input.dataset.stat = stat;
    input.oninput = updateCraftingBudget; label.append(title, input); allocations.appendChild(label);
  });
  updateCraftingBudget();
  $('#crafting-preview-result').innerHTML = '<p class="empty">选定五位与属性预算后，可先推演全部固定效果和品质概率。</p>';
  $('#crafting-preview').onclick = previewCrafting;
  $('#crafting-save-blueprint').onclick = () => mutate(`/api/games/${game.id}/crafting-blueprint`, craftingPayload());

  const library = $('#crafting-material-library'); library.innerHTML = '';
  (system.materials || []).forEach(material => {
    const row = document.createElement('div'); row.className = 'crafting-material-row';
    const name = document.createElement('b'); name.textContent = material.name;
    const detail = document.createElement('small');
    detail.textContent = `${material.state} · ${material.source} · 材料价值 ${number(material.material_value)} · ${material.roles.map(role => ({primary:'主材',secondary:'辅材',quench:'淬火'})[role]).join('、')}`;
    row.append(name, detail); library.appendChild(row);
  });
  if (!system.materials?.length) library.innerHTML = '<p class="empty">暂无炼器材料。各界坊市每次换货会额外出现三份有独立品相的炼器材料；部分灵田实生灵植也可入器。</p>';

  const blueprints = $('#crafting-blueprint-list'); blueprints.innerHTML = '';
  (system.blueprints || []).forEach(blueprint => {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'crafting-blueprint';
    button.textContent = `${blueprint.name} · ${blueprint.material_types.join(' / ')}`;
    button.onclick = () => applyCraftingBlueprint(blueprint, system);
    blueprints.appendChild(button);
  });
  if (!system.blueprints?.length) blueprints.innerHTML = '<p class="empty">暂无图谱。</p>';
}

function updateCraftingBudget() {
  const system = game?.crafting_system || {}; let used = 0;
  document.querySelectorAll('#crafting-allocations input[data-stat]').forEach(input => used += Number(input.value || 0) * Number(system.stat_costs?.[input.dataset.stat] || 1));
  const label = $('#crafting-budget'); if (!label) return;
  label.textContent = `${used.toFixed(1)} / ${number(system.budget || 0)}`; label.classList.toggle('over', used > Number(system.budget || 0));
}

async function previewCrafting() {
  if (busy) return;
  busy = true; document.body.classList.add('busy'); renderButtons();
  try {
    const targetMode = $('#crafting-mode')?.value === 'target';
    const endpoint = targetMode ? 'tianji-preview' : 'crafting-preview';
    const preview = await api(`/api/games/${game.id}/${endpoint}`, {method:'POST', body:JSON.stringify(craftingPayload())});
    const root = $('#crafting-preview-result'); root.innerHTML = '';
    if (targetMode) {
      const title=document.createElement('h4'); title.textContent=`目标：第 ${preview.target.rank} 位 · ${preview.target.name}`;
      const match=document.createElement('p'); match.textContent=`四材接近度 ${percent(preview.recipe_closeness)} · 本界上限 ${percent(preview.world_cap)} · 最终发挥 ${percent(preview.replica_ratio)}`;
      const slots=document.createElement('p'); slots.className='muted'; slots.textContent=`主材 / 辅材甲 / 辅材乙 / 淬火：${preview.slot_similarities.map(value=>percent(value)).join(' · ')}`;
      const power=document.createElement('p'); power.textContent=`成品原始战力：${number(preview.combat_power)}；当前界面${preview.combat_power_cap == null ? '完全解放' : `单件上限 ${number(preview.combat_power_cap)}`}，实际生效 ${number(preview.effective_combat_power)}。目标炼制不会继承材料的普通炼器 Buff。`;
      const forge=document.createElement('button'); forge.className='primary'; forge.textContent=preview.forge_kind==='true_body'?'确认炼制本体':'确认炼制仿品';
      forge.onclick=()=>openGameConfirm({title:'确认神机目标炼制',body:`将永久消耗四份材料，炼成发挥度 ${percent(preview.replica_ratio)} 的${preview.forge_kind==='true_body'?'唯一真体':'仿品'}。`,confirmText:'开炉',onConfirm:()=>mutate(`/api/games/${game.id}/tianji-forge`,craftingPayload())});
      root.append(title,match,slots,power,forge); return;
    }
    const title = document.createElement('h4'); title.textContent = `${preview.mold.rule.name} · 主材基准 ${preview.scaling_realm_name} · 锚定价值 ${number(preview.anchor_value)}灵石`;
    const effects = document.createElement('p'); effects.textContent = [preview.mold.rule.description, ...(preview.material_effects || []).map(row => `${row.name}：${row.description}`)].join(' ');
    const normal = document.createElement('p'); normal.textContent = `普通品质：${Object.entries(preview.theoretical_stats.normal || {}).filter(([,value]) => Number(value)).map(([key,value]) => craftingStatText(key,value,game.crafting_system.stat_names || {})).join(' · ')}`;
    const odds = document.createElement('p'); odds.className = 'muted'; odds.textContent = `品质概率：${Object.entries(preview.quality_probabilities).map(([key,value]) => `${preview.quality_names[key]} ${percent(value)}`).join(' · ')}`;
    const forge = document.createElement('button'); forge.className = 'primary'; forge.textContent = '确认开炉';
    forge.onclick = () => openGameConfirm({title:'确认组合炼器', body:`将永久消耗这四份具体材料实例，成品最低为残缺品质，不会彻底失败。锚定价值 ${number(preview.anchor_value)} 灵石。`, confirmText:'开炉炼器', onConfirm:()=>mutate(`/api/games/${game.id}/crafting-forge`, craftingPayload())});
    root.append(title, effects, normal, odds, forge);
  } catch (error) { toast(error.message); }
  finally { busy = false; document.body.classList.remove('busy'); renderButtons(); }
}

function applyCraftingBlueprint(blueprint, system) {
  $('#crafting-mold').value = blueprint.mold_id;
  const used = new Set(); const selectors = ['#crafting-primary','#crafting-secondary-a','#crafting-secondary-b','#crafting-quench'];
  blueprint.material_types.forEach((definitionId, index) => {
    const material = (system.materials || []).find(row => row.definition_id === definitionId && !used.has(row.id));
    $(selectors[index]).value = material?.id || ''; if (material) used.add(material.id);
  });
  document.querySelectorAll('#crafting-allocations input[data-stat]').forEach(input => input.value = String(blueprint.allocations?.[input.dataset.stat] || 0));
  updateCraftingBudget();
  toast('已按图谱填入当前拥有的同类材料；缺少的实例保持为空。');
}

const formationMetricOrder = ['growth','kill','focus','balance','cycle','change'];
const formationPalaces = ['坎一','坤二','震三','巽四','中五','乾六','兑七','艮八','离九'];

function formationPayload(activate = false) {
  return {
    name: $('#formation-name').value,
    slots: [...document.querySelectorAll('#formation-grid select')].map(select => select.value || null),
    activate,
  };
}

function renderFormation(system) {
  const panel = $('#formation-card'), dock = document.querySelector('[data-panel-target="formation"]');
  panel.classList.toggle('hidden', !system.visible); dock?.classList.toggle('hidden', !system.visible);
  if (!system.visible) { window.UtilityPanels?.close('formation'); return; }
  // A new response still cancels any outstanding draft, even while closed.
  invalidateFormationPreview();
  UtilityPanels.schedule('formation', () => paintFormation(system));
}

function paintFormation(system) {
  $('#formation-heading').textContent = `V${system.system_version || 1} · 阵法 ${system.level || 0}级 · 传导 ${percent(system.alpha || 0)}`;
  const grid = $('#formation-grid'); grid.innerHTML = '';
  const activeBySlot = new Map((system.active_bindings || []).filter(Boolean).map(row => [Number(row.slot), row.id]));
  const materials = system.materials || [];
  for (let index = 0; index < 9; index += 1) {
    const cell = document.createElement('label'); cell.className = 'formation-slot'; cell.dataset.palace = formationPalaces[index]; cell.dataset.slot = String(index);
    const select = document.createElement('select'); select.dataset.slot = String(index); select.setAttribute('aria-label', `${formationPalaces[index]}阵材`);
    const empty = document.createElement('option'); empty.value = ''; empty.textContent = '空位'; select.appendChild(empty);
    materials.forEach(material => {
      const option = document.createElement('option'); option.value = material.id;
      option.textContent = `${material.name} · ${material.nature_name} ${Number(material.formation_value).toFixed(1)}${material.occupied ? ' · 占用中' : ''}`;
      option.dataset.locked = material.locked ? '1' : '0'; option.disabled = !!material.locked;
      select.appendChild(option);
    });
    select.value = activeBySlot.get(index) || '';
    const hint = document.createElement('small');
    const updateHint = () => {
      const material = materials.find(row => row.id === select.value);
      hint.textContent = material ? `${material.nature_name}性 · 阵值 ${Number(material.formation_value).toFixed(1)}` : '尚未布材';
    };
    select.onchange = () => { updateHint(); syncFormationSelects(); scheduleFormationPreview(); };
    updateHint(); cell.append(select, hint);
    cell.ondragover = event => { event.preventDefault(); cell.classList.add('drag-over'); };
    cell.ondragleave = () => cell.classList.remove('drag-over');
    cell.ondrop = event => {
      event.preventDefault(); cell.classList.remove('drag-over');
      const materialId = event.dataTransfer.getData('text/formation-material');
      if (materials.some(row => row.id === materialId && !row.locked)) {
        select.value = materialId; updateHint(); syncFormationSelects(); scheduleFormationPreview();
      }
    };
    grid.appendChild(cell);
  }
  const activeLoadout = (system.loadouts || []).find(row => row.id === system.active_formation_id);
  $('#formation-name').value = activeLoadout?.name || '';
  $('#formation-name').oninput = scheduleFormationPreview;
  syncFormationSelects();
  formationDraftProfile = system.profile || null;
  renderFormationReading(formationDraftProfile);

  $('#formation-preview').onclick = () => previewFormation(true);
  $('#formation-save').onclick = () => mutate(`/api/games/${game.id}/formation-save`, formationPayload(false));
  $('#formation-save-activate').onclick = () => mutate(`/api/games/${game.id}/formation-save`, formationPayload(true));
  const deactivate = $('#formation-deactivate');
  deactivate.dataset.formationUnavailable = system.active_formation_id ? '0' : '1';
  deactivate.disabled = !system.active_formation_id;
  deactivate.onclick = () => openGameConfirm({
    title:'收起当前阵法', body:'确认收阵？所有被占用的真实阵材实例都会原样返回材料库与行囊。', confirmText:'收阵',
    onConfirm:()=>mutate(`/api/games/${game.id}/formation-deactivate`, {}),
  });
  const deployPersonal = $('#formation-ground-personal');
  deployPersonal.dataset.formationUnavailable = system.can_deploy_personal ? '0' : '1';
  deployPersonal.disabled = !system.can_deploy_personal;
  deployPersonal.onclick = () => openGameConfirm({
    title:'镇下此地私阵',
    body:`将当前随身阵的全部真实阵材留在${system.current_location?.location_name || '此地'}。阵势完整度将跨战斗保存，远行后材料不会自动回到行囊。`,
    confirmText:'镇下私阵',
    onConfirm:()=>mutate(`/api/games/${game.id}/formation-ground-deploy`, {owner_kind:'player'}),
  });
  const deploySect = $('#formation-ground-sect');
  deploySect.dataset.formationUnavailable = system.can_deploy_sect ? '0' : '1';
  deploySect.disabled = !system.can_deploy_sect;
  deploySect.onclick = () => openGameConfirm({
    title:'设为宗门护山阵',
    body:'当前随身阵将成为本宗真实护山阵，进入宗门防守和离屏战争结算。宗门交战期间不可撤阵。',
    confirmText:'镇守山门',
    onConfirm:()=>mutate(`/api/games/${game.id}/formation-ground-deploy`, {owner_kind:'sect'}),
  });

  const library = $('#formation-material-library'); library.innerHTML = '';
  materials.forEach(material => {
    const row = document.createElement('div'); row.className = `formation-material-row${material.occupied ? ' occupied' : ''}`;
    row.draggable = !material.locked; row.dataset.materialId = material.id;
    row.ondragstart = event => {
      if (material.locked) { event.preventDefault(); return; }
      event.dataTransfer.setData('text/formation-material', material.id);
    };
    const title = document.createElement('b'); title.textContent = `${material.name}${material.occupied ? (material.locked ? ' · 镇地占用' : ' · 随身占用') : ''}`;
    const detail = document.createElement('small');
    const sourceNames = {formation_material:'专用阵材',crafting_material:'炼器共用',inventory:'行囊共用'};
    detail.textContent = `${material.nature_name}性 · 固有阵值 ${Number(material.formation_value).toFixed(1)} · ${sourceNames[material.source_kind] || material.source_kind} · ${material.source || '未知来源'}`;
    row.append(title, detail); library.appendChild(row);
  });
  if (!materials.length) library.innerHTML = '<p class="empty">暂无阵材。各界坊市每次换货会出现专用阵材，少量阵盘、灵植与炼器资源也能共用。</p>';

  const supplies = $('#formation-repair-supplies'); supplies.innerHTML = '';
  (system.repair_supplies || []).forEach(supply => {
    const chip = document.createElement('span');
    chip.textContent = `${supply.name} ×${supply.quantity} · 修复 ${Number(supply.repair_value).toFixed(0)}%`;
    supplies.appendChild(chip);
  });
  if (!system.repair_supplies?.length) supplies.innerHTML = '<span>暂无修阵资源，可在当前界面坊市购得。</span>';
  const groundList = $('#formation-ground-list'); groundList.innerHTML = '';
  (system.ground_arrays || []).forEach(array => {
    const row = document.createElement('div');
    row.className = `formation-ground-row${array.local ? ' local' : ''}${Number(array.durability) <= 0 ? ' broken' : ''}`;
    const info = document.createElement('span'); const title = document.createElement('b'); const detail = document.createElement('small');
    title.textContent = `${array.name} · ${array.owner_kind === 'sect' ? `护山阵（${array.owner_name}）` : '私阵'}`;
    detail.textContent = `${array.world_name} · ${array.location_name} · 永久完整度 ${Number(array.durability).toFixed(1)}% · 护阵战力 ${number(array.defense_power)} · 经历 ${array.battles || 0} 战${array.local ? ' · 你正在此地' : ''}`;
    info.append(title, detail);
    const tools = document.createElement('div'); tools.className = 'formation-ground-tools';
    const matching = (system.repair_supplies || []).filter(supply => supply.world === array.world);
    const repairSelect = document.createElement('select');
    matching.forEach(supply => { const option=document.createElement('option'); option.value=supply.id; option.textContent=`${supply.name} ×${supply.quantity}`; repairSelect.appendChild(option); });
    repairSelect.dataset.formationUnavailable = array.local && matching.length ? '0' : '1';
    const repair = document.createElement('button'); repair.textContent = '修阵';
    repair.dataset.formationUnavailable = array.local && matching.length && Number(array.durability) < 100 ? '0' : '1';
    repair.disabled = !array.local || !matching.length || Number(array.durability) >= 100;
    repair.onclick = () => mutate(`/api/games/${game.id}/formation-ground-repair`, {ground_formation_id:array.id,supply_id:repairSelect.value,quantity:1});
    const withdraw = document.createElement('button'); withdraw.textContent = '撤阵归库';
    withdraw.dataset.formationUnavailable = array.local ? '0' : '1'; withdraw.disabled = !array.local;
    withdraw.onclick = () => openGameConfirm({title:'撤除镇地阵',body:`确认撤去“${array.name}”？所有真实阵材会原样返回，但已损失的阵势完整度不会转化为材料损伤。`,confirmText:'撤阵',onConfirm:()=>mutate(`/api/games/${game.id}/formation-ground-withdraw`,{ground_formation_id:array.id})});
    if (matching.length) tools.append(repairSelect);
    tools.append(repair, withdraw); row.append(info, tools); groundList.appendChild(row);
  });
  if (!system.ground_arrays?.length) groundList.innerHTML = '<p class="empty">尚未布置镇地阵。先启用一份阵法预设，再把它镇入当前地域。</p>';

  const loadouts = $('#formation-loadout-list'); loadouts.innerHTML = '';
  (system.loadouts || []).forEach(loadout => {
    const row = document.createElement('div'); row.className = `formation-loadout${loadout.id === system.active_formation_id ? ' active' : ''}`;
    const info = document.createElement('div'); const title = document.createElement('b'); const detail = document.createElement('small');
    title.textContent = `${loadout.name}${loadout.id === system.active_formation_id ? ' · 当前启用' : ''}`;
    detail.textContent = `${(loadout.slots || []).filter(Boolean).length} 处阵基 · 只记录材料类型`;
    info.append(title, detail);
    const tools = document.createElement('div'); tools.className = 'formation-loadout-tools';
    const fill = document.createElement('button'); fill.textContent = '装入九宫'; fill.onclick = () => loadFormationPreset(loadout, system);
    const activate = document.createElement('button'); activate.textContent = loadout.id === system.active_formation_id ? '重新绑定' : '启阵';
    activate.onclick = () => mutate(`/api/games/${game.id}/formation-activate`, {formation_id:loadout.id});
    const remove = document.createElement('button'); remove.textContent = '删除';
    remove.onclick = () => openGameConfirm({title:'删除阵法预设', body:`确认删除“${loadout.name}”？若它正在运行会先自动收阵，真实材料不会丢失。`, confirmText:'删除', onConfirm:()=>mutate(`/api/games/${game.id}/formation-delete`, {formation_id:loadout.id})});
    tools.append(fill, activate, remove); row.append(info, tools); loadouts.appendChild(row);
  });
  if (!system.loadouts?.length) loadouts.innerHTML = '<p class="empty">尚未保存阵法预设。先排布至少两个能产生关系的节点。</p>';
}

function syncFormationSelects() {
  const selects = [...document.querySelectorAll('#formation-grid select')];
  const values = selects.map(select => select.value).filter(Boolean);
  selects.forEach(select => [...select.options].forEach(option => {
    option.disabled = option.dataset.locked === '1' || (!!option.value && option.value !== select.value && values.includes(option.value));
  }));
}

function invalidateFormationPreview() {
  formationPreviewSequence++;
  clearTimeout(formationPreviewTimer);
}

function scheduleFormationPreview() {
  invalidateFormationPreview();
  formationPreviewTimer = setTimeout(() => previewFormation(false), 240);
}

async function previewFormation(showError = false) {
  if (!game || busy) return;
  const sequence = ++formationPreviewSequence;
  const gameId = game.id;
  try {
    const profile = await api(`/api/games/${gameId}/formation-preview`, {method:'POST', body:JSON.stringify(formationPayload(false))});
    if (sequence !== formationPreviewSequence || game?.id !== gameId || busy) return;
    formationDraftProfile = profile;
    renderFormationReading(formationDraftProfile);
  } catch (error) {
    if (showError && sequence === formationPreviewSequence && game?.id === gameId) toast(error.message);
  }
}

function renderFormationReading(profile) {
  const metrics = $('#formation-metrics'); metrics.innerHTML = '';
  formationMetricOrder.forEach(key => {
    const value = Math.max(0, Math.min(100, Number(profile?.metrics?.[key] || 0)));
    const row = document.createElement('div'); row.className = 'formation-metric'; row.style.setProperty('--metric', `${value}%`);
    const label = document.createElement('span'); const name = document.createElement('b'); const score = document.createElement('strong');
    name.textContent = profile?.metric_names?.[key] || key; score.textContent = key === 'change' && profile?.active ? `${value.toFixed(0)} · ${profile.change_mode_name}` : value.toFixed(0);
    label.append(name, score); const bar = document.createElement('i'); row.append(label, bar); metrics.appendChild(row);
  });
  const effects = $('#formation-effects'); effects.innerHTML = '';
  const title = document.createElement('h4'); title.textContent = profile?.active ? `主要效果 · ${profile.name}` : '尚未形成有效阵势';
  const summary = document.createElement('p'); summary.textContent = profile?.active && profile.effects?.length ? profile.effects.join(' · ') : '放入至少两份能够相生、相克或同调的阵材后，系统会实时解析灵流。';
  const detail = document.createElement('small');
  detail.textContent = profile?.active
    ? `预计稳定性：${profile.stability} · 当前阵眼：${formationPalaces[Number(profile.core_node?.index || 0)]} · ${profile.core_node?.name || '未知'}（${profile.core_node?.nature_name || '中'}性） · 完整度归零后全部效果停止`
    : '阵法不会增加战斗力生命池；禁空与禁神识若被激活，会对敌我双方同时生效。';
  effects.append(title, summary, detail);
  const advanced = profile?.advanced || {};
  const matrixText = (advanced.matrix || []).map(row => row.map(value => Number(value).toFixed(2).padStart(8)).join(' ')).join('\n');
  const eigenText = (advanced.eigenvalues || []).map(value => `${Number(value.real).toFixed(3)}${Number(value.imag) >= 0 ? '+' : ''}${Number(value.imag).toFixed(3)}i`).join(', ');
  $('#formation-advanced').textContent = profile?.active
    ? `邻接传导 α = ${Number(profile.alpha).toFixed(4)}\n原始生势 = ${Number(advanced.raw_growth || 0).toFixed(3)}\n原始杀势 = ${Number(advanced.raw_kill || 0).toFixed(3)}\n主导特征值：${eigenText || '0'}\n\nM = DBD\n${matrixText}`
    : '当前没有可显示的作用矩阵。';
  requestAnimationFrame(() => drawFormationLines(profile));
}

function drawFormationLines(profile) {
  const svg = $('#formation-flow-lines'), wrapper = $('#formation-grid-wrap');
  svg.replaceChildren();
  if (!profile?.active || !wrapper) return;
  const cells = [...document.querySelectorAll('.formation-slot')];
  if (cells.length !== 9) return;
  const width = wrapper.clientWidth, height = wrapper.clientHeight;
  if (!width || !height) return;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const ns = 'http://www.w3.org/2000/svg'; const defs = document.createElementNS(ns, 'defs');
  const colors = {green:'var(--pine)', red:'var(--cinnabar)', gray:'var(--muted)'};
  Object.entries(colors).forEach(([name, color]) => {
    const marker = document.createElementNS(ns, 'marker'); marker.id = `formation-arrow-${name}`; marker.setAttribute('markerWidth','6'); marker.setAttribute('markerHeight','6'); marker.setAttribute('refX','5'); marker.setAttribute('refY','3'); marker.setAttribute('orient','auto'); marker.setAttribute('markerUnits','strokeWidth');
    const tip = document.createElementNS(ns, 'path'); tip.setAttribute('d','M0,0 L6,3 L0,6 Z'); tip.setAttribute('fill',color); marker.appendChild(tip); defs.appendChild(marker);
  });
  svg.appendChild(defs);
  const wrapRect = wrapper.getBoundingClientRect();
  const centers = cells.map(cell => { const rect = cell.getBoundingClientRect(); return {x:rect.left-wrapRect.left+rect.width/2,y:rect.top-wrapRect.top+rect.height/2}; });
  const matrix = profile.advanced?.matrix || [], adjacency = profile.advanced?.adjacency || [];
  const maximum = Math.max(...matrix.flat().map(value => Math.abs(Number(value || 0))), 0);
  if (!maximum) return;
  for (let from = 0; from < 9; from += 1) for (let to = 0; to < 9; to += 1) {
    const value = Number(matrix[from]?.[to] || 0), relative = Math.abs(value) / maximum;
    if (!value || relative < .12) continue;
    const start = centers[from], end = centers[to]; const dx = end.x-start.x, dy = end.y-start.y; const length = Math.hypot(dx,dy) || 1;
    const bend = (from < to ? 1 : -1) * Math.min(18, length * .09); const cx = (start.x+end.x)/2 - dy/length*bend, cy = (start.y+end.y)/2 + dx/length*bend;
    const weak = Math.abs(Number(adjacency[from]?.[to] || 0)) <= .55; const colorName = value < 0 ? 'red' : weak ? 'gray' : 'green';
    const path = document.createElementNS(ns, 'path'); path.setAttribute('d',`M ${start.x} ${start.y} Q ${cx} ${cy} ${end.x} ${end.y}`); path.setAttribute('fill','none'); path.setAttribute('stroke',colors[colorName]); path.setAttribute('stroke-width',String(1+relative*3.2)); path.setAttribute('stroke-opacity',String(.42+relative*.42)); path.setAttribute('marker-end',`url(#formation-arrow-${colorName})`); svg.appendChild(path);
  }
}

function loadFormationPreset(loadout, system) {
  const used = new Set(); const selects = [...document.querySelectorAll('#formation-grid select')];
  (loadout.slots || []).forEach((definitionId, index) => {
    const material = definitionId ? (system.materials || []).find(row => row.definition_id === definitionId && !used.has(row.id)) : null;
    selects[index].value = material?.id || ''; if (material) used.add(material.id);
    selects[index].dispatchEvent(new Event('change'));
  });
  $('#formation-name').value = loadout.name; scheduleFormationPreview();
  toast('已按预设类型绑定当前拥有的真实阵材；缺少的阵材保持为空。');
}

window.addEventListener('resize', () => drawFormationLines(formationDraftProfile));

function renderNatalMaterialPicker(picker, system, slotIndex, closePicker) {
  picker.replaceChildren(); picker.classList.remove('hidden');
  const heading=document.createElement('b'); heading.textContent=`第 ${slotIndex+1} 槽 · 选择镶材`;
  const close=document.createElement('button'); close.textContent='×';close.setAttribute('aria-label','关闭镶材选择');close.onclick=closePicker;
  const tools=document.createElement('div');tools.className='natal-material-filters';
  const scope=document.createElement('select');scope.setAttribute('aria-label','镶材范围');
  [['owned','随身镶材'],['local','本界图鉴'],['all','十一界图鉴']].forEach(([value,text])=>scope.add(new Option(text,value)));
  const search=document.createElement('input');search.type='search';search.placeholder='查找器名、产地或效果';search.setAttribute('aria-label','搜索镶材');
  tools.append(scope,search);
  const choices=document.createElement('div');choices.className='natal-material-grid';
  const pager=document.createElement('div');pager.className='natal-material-pages';
  const previous=document.createElement('button'),next=document.createElement('button'),count=document.createElement('span');
  previous.textContent='上一页';next.textContent='下一页';pager.append(previous,count,next);
  let page=0;
  const draw=()=>{
    const query=search.value.trim().toLocaleLowerCase();
    const rows=(system.materials||[]).filter(material=>
      (scope.value==='all'||(scope.value==='owned'?material.quantity>0:material.world===game.player.world))&&
      (!query||`${material.name} ${material.world_name} ${material.description}`.toLocaleLowerCase().includes(query)))
      .sort((a,b)=>Number(b.available)-Number(a.available)||a.minimum_realm-b.minimum_realm||a.name.localeCompare(b.name,'zh-CN'));
    const pages=Math.max(1,Math.ceil(rows.length/24));page=Math.min(page,pages-1);
    choices.replaceChildren();
    rows.slice(page*24,(page+1)*24).forEach(material=>{
      const option=document.createElement('button');option.className='natal-material-choice';option.dataset.materialId=material.item_id;
      option.dataset.natalUnavailable=material.available?'0':'1';option.title=material.description;
      const title=document.createElement('b'),detail=document.createElement('small'),effect=document.createElement('span');
      title.textContent=`${material.name} ×${material.quantity}`;
      detail.textContent=`${material.world_name} · ${material.minimum_realm_name}起${material.specialization?' · '+material.specialization:''}`;
      effect.textContent=material.description;
      option.append(title,detail,effect);
      window.PixelNatal?.material(option,material,game);
      option.onclick=()=>mutate(`/api/games/${game.id}/natal-artifact`,{action:'socket',item_id:material.item_id,slot_index:slotIndex});
      choices.appendChild(option);
    });
    if(!rows.length){const empty=document.createElement('p');empty.className='empty';empty.textContent=scope.value==='owned'?'暂无符合条件的随身镶材，可切换图鉴查看产地。':'没有符合条件的镶材。';choices.appendChild(empty);}
    count.textContent=`${page+1} / ${pages} · ${rows.length} 种`;
    previous.dataset.natalUnavailable=page===0?'1':'0';next.dataset.natalUnavailable=page===pages-1?'1':'0';
    renderButtons();
    picker.scrollTop=0;
  };
  scope.onchange=search.oninput=()=>{page=0;draw();};
  previous.onclick=()=>{page--;draw();};next.onclick=()=>{page++;draw();};
  picker.append(heading,close,tools,choices,pager);draw();
}

function renderNatalArtifact(system) {
  const panel=$('#natal-artifact-card'), dock=document.querySelector('[data-panel-target="natal-artifact"]');
  panel.classList.toggle('hidden',!system.visible); dock?.classList.toggle('hidden',!system.visible);
  if(!system.visible){window.UtilityPanels?.close('natal-artifact');return;}
  UtilityPanels.schedule('natal-artifact', () => paintNatalArtifact(system));
}

function paintNatalArtifact(system) {
  const root=$('#natal-artifact-content');root.innerHTML='';
  root.classList.toggle('pixel-natal-content',!!window.PixelLibrary?.active());
  if(!system.bound){
    $('#natal-artifact-heading').textContent='结丹后开放';
    const lead=document.createElement('p');lead.className='muted';lead.textContent='选择一件传统法宝收入丹田。认主后不可交易，其原有属性将随祭炼等级持续成长；组合炼器成品可直接在包裹中设置本命。';root.appendChild(lead);
    const candidates=document.createElement('div');candidates.className='natal-candidates';
    (system.candidates||[]).forEach(item=>{const row=document.createElement('div'),text=document.createElement('span'),name=document.createElement('b'),detail=document.createElement('small'),button=document.createElement('button');name.textContent=item.name;detail.textContent=item.description;text.append(name,detail);button.className='natal-action';button.textContent='炼为本命';button.onclick=()=>mutate(`/api/games/${game.id}/natal-artifact`,{action:'bind',item_id:item.id});row.append(text,button);candidates.appendChild(row);});
    if(!system.candidates?.length){const empty=document.createElement('p');empty.className='empty';empty.textContent='背包中暂无可认主的法宝或装备。';candidates.appendChild(empty);}root.appendChild(candidates);return;
  }
  $('#natal-artifact-heading').textContent=`${system.name} · ${system.level}级（无上限）`;
  const head=document.createElement('div');head.className='natal-head';
  const identity=document.createElement('div'),title=document.createElement('h3'),description=document.createElement('p');title.textContent=system.name;description.className='muted';description.textContent=system.description;identity.append(title,description);
  const refineTools=document.createElement('div');refineTools.className='natal-refine-tools';
  const refine=document.createElement('button');refine.className='natal-action';refine.textContent=`灵石温养 · ${number(system.refine_cost)}`;refine.dataset.natalUnavailable=system.can_refine?'0':'1';refine.onclick=()=>mutate(`/api/games/${game.id}/natal-artifact`,{action:'refine'});
  const refineAll=document.createElement('button');refineAll.className='natal-action natal-refine-all';refineAll.textContent=`一键温养 ×${number(system.refine_all_count||0)} · ${number(system.refine_all_cost||0)}`;refineAll.dataset.natalUnavailable=system.can_refine_all?'0':'1';refineAll.title='连续消耗灵石温养，直到当前灵石不足；本命法宝等级没有上限';refineAll.onclick=()=>mutate(`/api/games/${game.id}/natal-artifact`,{action:'refine_all'});refineTools.append(refine,refineAll);head.append(identity,refineTools);root.appendChild(head);
  const promotion=document.createElement('section');promotion.className='natal-promotion';
  const promotionInfo=document.createElement('p');promotionInfo.textContent=`实际温养 ${number(system.refinement_count||0)} 次 · 伤害类型：${system.damage_type||'凡'}。超过36次后可用三铸神魔铁×1进阶，原战力与温养等级不变。`;
  const promote=document.createElement('button');promote.className='natal-action natal-promote';promote.textContent='三铸进阶 · 伤害升仙';promote.dataset.natalUnavailable=system.can_promote?'0':'1';promote.title=system.promote_reason||'消耗三铸神魔铁×1';promote.onclick=()=>mutate(`/api/games/${game.id}/natal-artifact`,{action:'promote'});promotion.append(promotionInfo,promote);root.append(promotion);
  const progress=document.createElement('div');progress.className='natal-level-progress';const fill=document.createElement('i');fill.style.width=`${Math.min(100,Number(system.experience)/Math.max(1,Number(system.experience_required))*100)}%`;const label=document.createElement('span');label.textContent=`祭炼经验 ${system.experience}/${system.experience_required}`;progress.append(fill,label);root.appendChild(progress);
  const bonuses=document.createElement('div');bonuses.className='natal-bonuses';[['战斗力',number(system.bonuses.combat_bonus)],['下一级战力增益',`+${number(system.bonuses.next_level_combat_gain)}`],['最大 HP',number(system.bonuses.hp_bonus)],['最大 MP',number(system.bonuses.mp_bonus)],['机缘效率',`+${Math.round(system.bonuses.opportunity_bonus*100)}%`],['雷劫减免',`+${Math.round(system.bonuses.tribulation_reduction*100)}%`]].forEach(([name,value])=>{const row=document.createElement('span'),small=document.createElement('small'),strong=document.createElement('b');small.textContent=name;strong.textContent=value;row.append(small,strong);bonuses.appendChild(row);});root.appendChild(bonuses);
  if(system.pricing_description){const pricing=document.createElement('p');pricing.className='muted';pricing.textContent=system.pricing_description;root.appendChild(pricing);}
  if(system.is_tianji){const note=document.createElement('p');note.className='muted natal-tianji-cap';note.textContent=`神机原始战力 ${number(system.bonuses.base_combat_bonus)}；培养与镶嵌加成 +${number(system.bonuses.cultivation_combat_bonus)}；合计 ${number(system.bonuses.raw_combat_bonus)}；${system.bonuses.combat_cap==null?'当前界面完全解放':`当前界面单件上限 ${number(system.bonuses.combat_cap)}`}，实际计入 ${number(system.bonuses.combat_bonus)}。此上限只限制战力加成。`;root.appendChild(note);}
  const unbind=document.createElement('button');unbind.className='natal-action';unbind.textContent='移除本命 · 下次突破 −10%';unbind.onclick=()=>openGameConfirm({title:'移除本命法宝',body:'法宝与镶材归还，温养等级清除。损耗大量本源，下次修为突破概率降低10个百分点，重复移除累加。是否继续？',confirmText:'损耗本源并移除',onConfirm:()=>mutate(`/api/games/${game.id}/natal-artifact`,{action:'unbind'})});refineTools.appendChild(unbind);
  const visual=document.createElement('div');visual.className='natal-artifact-visual';
  const swordShadow=document.createElement('img');swordShadow.className='natal-sword-shadow';swordShadow.alt='';swordShadow.setAttribute('aria-hidden','true');
  const sword=document.createElement('img');sword.className='natal-sword natal-sword-body';sword.alt='';sword.setAttribute('aria-hidden','true');
  if(!window.PixelLibrary?.active()){swordShadow.src=sword.src='/assets/natal-artifact-ancient-sword.png?v=20260912-1';}
  visual.append(swordShadow,sword);
  const slotLayer=document.createElement('div');slotLayer.className='natal-slot-layer';
  const picker=document.createElement('div');picker.className='natal-material-picker hidden';visual.append(slotLayer,picker);
  const closePicker=()=>picker.classList.add('hidden');
  (system.slots||[]).forEach(slot=>{const button=document.createElement('button');button.className=`natal-slot slot-${slot.index} ${slot.unlocked?'':'locked'} ${slot.material_id?'filled':''}`;button.dataset.natalUnavailable=slot.unlocked?'0':'1';button.innerHTML=slot.material_id?'<span>◆</span>':'<span>＋</span>';const caption=document.createElement('small');caption.textContent=slot.unlocked?(slot.name||'空槽'):`${slot.index+1}槽·未解锁`;button.appendChild(caption);button.title=slot.description||caption.textContent;
    if(slot.unlocked&&slot.material_id){button.onclick=()=>mutate(`/api/games/${game.id}/natal-artifact`,{action:'unsocket',slot_index:slot.index});}
    else if(slot.unlocked){button.onclick=()=>renderNatalMaterialPicker(picker,system,slot.index,closePicker);}
    slotLayer.appendChild(button);});
  root.appendChild(visual);
  const hint=document.createElement('p');hint.className='natal-hint';hint.textContent=`已解锁 ${system.unlocked_slots} 槽，下一个槽位于 ${system.next_slot_level} 级开放。槽位与祭炼等级均无上限；修炼时本命法宝会随周天自动积累祭炼经验。`;root.appendChild(hint);
  window.PixelNatal?.decorate(system,game);
}

function renderHeavenlyCourt(court) {
  const panel = $('#heavenly-court-card');
  const dock = document.querySelector('[data-panel-target="heavenly-court"]');
  const visible = !!court.visible;
  panel.classList.toggle('hidden', !visible); dock?.classList.toggle('hidden', !visible);
  if (!visible) { window.UtilityPanels?.close('heavenly-court'); return; }
  UtilityPanels.schedule('heavenly-court', () => paintHeavenlyCourt(court));
}

function paintHeavenlyCourt(court) {
  const root = $('#heavenly-court-content'); root.innerHTML = '';
  if (!court.initialized) { root.textContent = '天庭正在汇集仙界势力名册。'; return; }
  $('#court-heading').textContent = `机构 · 玉京仙都 · 第 ${court.unit} 单位 · ${court.seat_count} 席（大${court.seat_sizes?.large||0}·中${court.seat_sizes?.medium||0}·小${court.seat_sizes?.small||0}）`;
  const legacy=game.player.institution_affiliations?.heavenly_court;
  if(legacy){const note=document.createElement('p');note.className='muted';note.textContent=`机构往来旧录：旧制贡献 ${legacy.legacy_contribution}，不占用宗门归属。`;root.append(note);}
  const summary = document.createElement('div'); summary.className = 'court-summary';
  const entitlement=game.yaochi?.westward;
  [['天庭权威',number(court.authority)],['府库灵石',number(court.treasury)],['战备装备',number(court.equipment)],['你的官阶',`${court.player_grade}品`],[entitlement?.adopted?'功德资历':'功德',`${number(court.player_merit)}${court.next_grade_merit ? ` / ${number(court.next_grade_merit)}` : ''}`],...(entitlement?.adopted?[['可用功德',number(entitlement.merit)]]:[]),['个人支持度',`${Number(court.player_support).toFixed(1)}%`],['掌握七曜',`${court.player_controls} / 7`],['每年俸禄',`${number(court.stipend)} 灵石`],['本宗影响力',number(court.player_seat_influence)]].forEach(([label,value]) => {
    const row=document.createElement('div'), small=document.createElement('small'), strong=document.createElement('strong'); small.textContent=label; strong.textContent=value; row.append(small,strong); summary.appendChild(row);
  }); root.appendChild(summary);
  window.renderOrganizationFinance?.(root, court.finance);
  const officeSection=document.createElement('section'), officeTitle=document.createElement('h3'), offices=document.createElement('div'); officeTitle.textContent='七曜星君'; offices.className='court-offices';
  (court.offices||[]).forEach(office => { const row=document.createElement('div'), name=document.createElement('b'), holder=document.createElement('small'); row.className=office.holder?.holder_id==='player'?'player-held':''; name.textContent=`${office.name} · ${office.element}`; holder.textContent=office.holder?`${office.holder.holder_name}${office.holder.holder_id==='player'?'（你）':''} · 至第 ${office.holder.end_unit} 单位`:'席位待选'; row.append(name,holder); if(office.holder && office.holder.holder_id!=='player')window.NpcArt?.traits(row,office.holder); offices.appendChild(row); });
  officeSection.append(officeTitle,offices); root.appendChild(officeSection);
  const electionHint=document.createElement('p');electionHint.className='doctrine-note';electionHint.textContent=`任期 ${court.term_units} 个时间单位；任满才换届。${court.election_notices?'选举可跳过，继续修行视为放弃当前参选。':'已关闭选举提示，由天庭自行选任。'} 获得四席之前较易争取支持，掌握多数后继续竞逐需要更多游说。`;root.append(electionHint);
  if (court.election) {
    const election=document.createElement('section'), heading=document.createElement('h3'), candidates=document.createElement('p'), method=document.createElement('select'), pledge=document.createElement('select'), resolve=document.createElement('button'); election.className='court-election'; heading.textContent=`${court.election.office_name}大选 · 第 ${court.election.round} 轮`; candidates.textContent=`候选：${court.election.candidates.map(row=>`${row.name}${row.id==='player'?'（你）':''}·${row.grade}品`).join('、')}`;
    [['none','不额外拉票'],['relationship','动用人脉'],['faction','花费本宗影响力'],['promise_decree','承诺推行决议'],['promise_law','承诺制定或废除天条']].forEach(([value,label])=>{const option=document.createElement('option');option.value=value;option.textContent=label;method.appendChild(option);});
    const updatePledges=()=>{pledge.innerHTML='';const rows=method.value==='promise_decree'?court.decrees:method.value==='promise_law'?court.laws:[];rows.forEach(row=>{const option=document.createElement('option');option.value=row.id;option.textContent=row.name;pledge.appendChild(option);});pledge.classList.toggle('hidden',!method.value.startsWith('promise_'));}; method.onchange=updatePledges; updatePledges();
    resolve.className='court-action'; resolve.textContent='完成本轮投票（不流逝时间）'; resolve.onclick=()=>mutate(`/api/games/${game.id}/heavenly-election`,{method:method.value,pledge_id:pledge.value}); const skip=document.createElement('button');skip.className='court-action';skip.textContent='放弃本次参选';skip.onclick=()=>mutate(`/api/games/${game.id}/heavenly-election`,{method:'abstain'});election.append(heading,candidates,method,pledge,resolve,skip);
    if(court.election.votes){const prior=document.createElement('small');prior.textContent=`上一轮：${Object.values(court.election.votes).sort((a,b)=>b-a).join(' / ')} 票；前两轮须达 13 票，第三轮以最高票定选。`;election.appendChild(prior);} root.appendChild(election);
  }
  const exam=document.createElement('section'), examText=document.createElement('span'), examButton=document.createElement('button'); exam.className='court-inline'; examText.textContent=court.player_grade>1?`晋升 ${court.player_grade-1} 品需 ${number(court.next_grade_merit)} 功德，并通过考核。`:'你已位列一品天官。'; examButton.className='court-action'; examButton.textContent='接受进阶考核'; examButton.dataset.courtUnavailable=court.player_grade<=1||court.player_merit<court.next_grade_merit?'1':'0'; examButton.onclick=()=>mutate(`/api/games/${game.id}/heavenly-court`,{action:'examination'}); exam.append(examText,examButton); root.appendChild(exam);
  const influence=document.createElement('input'); influence.type='number'; influence.min='0'; influence.max=String(Math.min(15,court.player_seat_influence)); influence.value='0'; influence.placeholder='宗门影响力 0-15'; influence.dataset.courtUnavailable=court.player_is_representative?'0':'1'; influence.title='宗门代表可花费至多15影响力：提高天条游说率或强化决议效果';
  const target=document.createElement('select'); target.className='court-target'; (court.target_npcs||[]).forEach(npc=>{const option=document.createElement('option');option.value=npc.id;option.textContent=`${npc.name} · ${npc.realm_name}${npc.wanted?' · 通缉中':''}`;target.appendChild(option);});
  const policies=document.createElement('div'), decreeSection=document.createElement('section'), decreeTitle=document.createElement('h3'), active=document.createElement('p'); policies.className='court-policy-grid'; decreeTitle.textContent=`决议（${court.active_decrees.length}/${court.decree_slots}）`; active.className='muted'; active.textContent=court.active_decrees.length?`生效中：${court.active_decrees.map(row=>`${row.name}至第${row.expires_unit}单位`).join('、')}`:'当前没有生效中的临时决议。'; decreeSection.append(decreeTitle,active,influence,target);
  (court.decrees||[]).forEach(decree=>{const button=document.createElement('button');button.className='court-action court-policy';button.textContent=decree.enabled?decree.name:`${decree.name}（${decree.disabled_reason}）`;button.dataset.courtUnavailable=decree.enabled?'0':'1';button.onclick=()=>mutate(`/api/games/${game.id}/heavenly-court`,{action:`decree:${decree.id}`,target_id:target.value,influence_spend:Number(influence.value)||0});decreeSection.appendChild(button);});
  const governance=document.createElement('section');governance.className='court-governance';
  const governanceTitle=document.createElement('h3');governanceTitle.textContent='七曜议政';governance.append(governanceTitle);
  const governanceHint=document.createElement('p');governanceHint.textContent=`在任 ${court.occupied_seats} 席：每个仙界时间单位由在任星君轮值议政，至多一项天条表决与一项政策。天条须获在任席位过半赞成；你的席位在自动议政时弃权，可自行发起表决。`;governance.append(governanceHint);
  for(const row of court.governance || []){const p=document.createElement('p');p.textContent=`第 ${row.unit} 单位 · ${row.summary}`;governance.append(p);}root.append(governance);
  const lawSection=document.createElement('section'), lawTitle=document.createElement('h3');lawTitle.textContent='天条';lawSection.appendChild(lawTitle);
  (court.laws||[]).forEach(law=>{const row=document.createElement('div'),text=document.createElement('span'),name=document.createElement('b'),detail=document.createElement('small'),button=document.createElement('button');row.className=`court-law ${law.active?'active':''}`;name.textContent=`${law.name} · ${law.active?'施行中':'未施行'}`;detail.textContent=law.description;text.append(name,detail);button.className='court-action';button.textContent=law.active?'提请废除':'提请施行';button.dataset.courtUnavailable=court.player_controls<1||(!law.active&&law.conflicts?.length)?'1':'0';if(!law.active&&law.conflicts?.length){button.textContent='须先废除互斥天条';detail.textContent+=` 与${law.conflicts.map(id=>court.laws.find(x=>x.id===id)?.name||id).join('、')}互斥。`;}button.onclick=()=>mutate(`/api/games/${game.id}/heavenly-court`,{action:`law:${law.id}`,enact:!law.active,influence_spend:Number(influence.value)||0});row.append(text,button);lawSection.appendChild(row);});
  policies.append(decreeSection,lawSection);root.appendChild(policies);
  if(court.pledges?.length){const pledges=document.createElement('p');pledges.className='court-pledges';pledges.textContent=`尚待履行：${court.pledges.map(row=>`${row.kind==='law'?'天条':'决议'} ${row.id}（第${row.deadline_unit}单位前）`).join('、')}`;root.appendChild(pledges);}
  window.CourtBureaus?.render(root,court.bureaus,payload=>mutate(`/api/games/${game.id}/yaochi-action`,payload),court.projects);
}

function renderIntrigue(system) {
  const panel = $('#intrigue-card');
  const dock = document.querySelector('[data-panel-target="intrigue"]');
  const content = $('#intrigue-content');
  const enabled = !!system?.enabled;
  panel.classList.toggle('hidden', !enabled); dock?.classList.toggle('hidden', !enabled);
  if (!enabled) { window.UtilityPanels?.close('intrigue'); content.innerHTML = ''; return; }
  UtilityPanels.schedule('intrigue', () => paintIntrigue(system));
}

function paintIntrigue(system) {
  const content = $('#intrigue-content');
  content.innerHTML = '';
  $('#intrigue-heading').textContent = `${(system.sections || []).length} 个相关势力 · 一人一票`;
  if (game?.map?.territory) {
    const territory = document.createElement('section'); territory.className = 'atlas-entry';
    const title = document.createElement('strong'); title.textContent = '山川形势 · 地方经营';
    const hint = document.createElement('p'); hint.textContent = '查看各宗地图影响、地区政策与地方决议；选定地域后议事。';
    const links = document.createElement('div'); links.className = 'atlas-entry-links';
    for (const [view, label] of [['influence','查看势力影响地图'],['decisions','地方政策与决议']]) {
      const link = document.createElement('button'); link.type = 'button'; link.textContent = label;
      link.dataset.territoryEntry = view;
      link.onclick = () => {
        const home = game.map.locations.find(p => p.influences?.some(r => r.owned && r.headquarters));
        window.UtilityPanels?.open('map');
        window.MapDirectory?.openTerritory(view, view === 'decisions' ? home?.id : null);
      };
      links.append(link);
    }
    territory.append(title, hint, links); content.append(territory);
  }
  const locked = () => !!game?.pending_event || !!game?.imprisonment || !game?.player?.alive;

  if ((system.player_guest_roles || []).length) {
    const roles=document.createElement('div');roles.className='intrigue-guest-roles';
    const label=document.createElement('span'); label.textContent='你的外部身份（受攻时需协防，不获得控制权）：'; roles.appendChild(label);
    system.player_guest_roles.forEach(role=>{const button=document.createElement('button');button.textContent=`辞去${role.faction_name}${role.title}`;button.disabled=locked();button.onclick=()=>mutate(`/api/games/${game.id}/intrigue-guest`,{kind:role.kind,action:'resign',npc_id:role.faction_id});roles.appendChild(button);});
    content.appendChild(roles);
  }

  if (system.pending_guest_invitation) {
    const invite = document.createElement('section'); invite.className = 'intrigue-invitation';
    const text = document.createElement('span'); text.textContent = `${system.pending_guest_invitation.faction_name}邀你担任${system.pending_guest_invitation.title}。防御战争必须出战，进攻战争可以拒绝。`;
    const accept = document.createElement('button'); accept.textContent = '接受'; accept.className = 'primary';
    accept.onclick = () => mutate(`/api/games/${game.id}/intrigue-guest`, {action:'accept_invitation'});
    const decline = document.createElement('button'); decline.textContent = '谢绝';
    decline.onclick = () => mutate(`/api/games/${game.id}/intrigue-guest`, {action:'decline_invitation'});
    accept.disabled = decline.disabled = locked(); invite.append(text, accept, decline); content.appendChild(invite);
  }

  (system.sections || []).forEach(section => {
    const block = document.createElement('section'); block.className = `intrigue-faction intrigue-${section.kind}`;
    const head = document.createElement('div'); head.className = 'intrigue-faction-head';
    const title = document.createElement('div'); const h3 = document.createElement('h3'); const meta = document.createElement('small');
    h3.textContent = `${section.kind_name} · ${section.name}`;
    meta.textContent = `控制者：${section.controller_name} · 主政：${section.policy} · 不满 ${section.unrest} · 敬畏 ${section.fear}`;
    title.append(h3, meta);
    const seals = document.createElement('span'); seals.className = 'intrigue-authority';
    seals.textContent = `${section.control_authority ? '有控制权' : '无控制权'} · ${section.decision_authority ? '有决策权' : `决策权需境界 ${section.decision_threshold}`}`;
    head.append(title, seals); block.appendChild(head);

    if (!section.positionless_race) {
      const positions = document.createElement('div'); positions.className = 'intrigue-position-grid';
      (section.positions || []).forEach(position => {
        const row = document.createElement('div'); row.className = `intrigue-position${position.holder_id ? ' occupied' : ''}`;
        const info = document.createElement('span'); const name = document.createElement('b'); const detail = document.createElement('small');
        name.textContent = `${position.name}：${position.holder_name}`; detail.textContent = position.id === 'leader' ? position.duty : `${position.duty} · 最低境界序 ${position.minimum_realm}`; info.append(name, detail); row.appendChild(info);
        if (section.kind === 'sect' && position.id === 'leader' && section.control_authority) {
          const select = document.createElement('select'); select.setAttribute('aria-label','掌门候选人');
          for (const member of section.leader_candidates || []) {
            const option = document.createElement('option'); option.value = member.id; option.textContent = member.name;
            option.selected = member.id === position.holder_id; select.append(option);
          }
          const appoint = document.createElement('button'); appoint.textContent = '任命掌门';
          appoint.disabled = locked() || !select.options.length;
          appoint.onclick = () => mutate(`/api/games/${game.id}/intrigue-personnel`, {kind:'sect', action:'appoint', npc_id:select.value, position_id:'leader'});
          row.append(select,appoint);
        }
        if (section.control_authority && !['leader','family_head','guest_elder','guest_retainer'].includes(position.id)) {
          const select = document.createElement('select');
          const empty = document.createElement('option'); empty.value = ''; empty.textContent = '选择候选人'; select.appendChild(empty);
          (section.members || []).filter(member => member.realm_index >= Number(position.minimum_realm) && !member.imprisoned).forEach(member => {
            const option = document.createElement('option'); option.value = member.id; option.textContent = `${member.name} · ${member.realm_name}`; select.appendChild(option);
          });
          const appoint = document.createElement('button'); appoint.textContent = '任命/调任'; appoint.onclick = () => {
            if (select.value) mutate(`/api/games/${game.id}/intrigue-personnel`, {kind:section.kind, action:'appoint', npc_id:select.value, position_id:position.id});
          };
          appoint.disabled = locked(); row.append(select, appoint);
        }
        positions.appendChild(row);
      });
      block.appendChild(positions);
    } else {
      const raceNote = document.createElement('p'); raceNote.className = 'muted'; raceNote.textContent = '种族势力只开放高阶成员议事与卿族身份，不产生玩家控制权，也不开放种族监狱。'; block.appendChild(raceNote);
    }

    const memberDetails = document.createElement('details'); memberDetails.className = 'intrigue-details';
    const memberSummary = document.createElement('summary'); memberSummary.textContent = `在册成员与性格（${section.members.length}）`; memberDetails.appendChild(memberSummary);
    const memberList = document.createElement('div'); memberList.className = 'intrigue-member-list';
    (section.members || []).forEach(member => {
      const row = document.createElement('div'); row.className = `intrigue-member${member.imprisoned ? ' imprisoned' : ''}`;
      const info = document.createElement('span'); const name = document.createElement('b'); const detail = document.createElement('small');
      name.textContent = `${member.name}${member.is_player ? '（你）' : ''} · ${member.position}`;
      detail.textContent = member.is_player
        ? `${member.realm_name} · 玩家本人 · 有票`
        : `${member.realm_name} · ${member.primary}${member.secondary ? ` / ${member.secondary}` : ''}${member.governance_style ? ` · ${member.governance_style}` : ''} · ${member.decision_authority ? '有票' : '无票'} · 好感 ${member.affinity} · 贡献 ${member.contribution}${member.imprisoned ? ' · 服刑中' : ''}`;
      info.append(name, detail);
      window.NpcArt?.traits(info,member);
      row.appendChild(info);
      if (section.control_authority) {
        const tools = document.createElement('div'); tools.className = 'intrigue-member-tools';
        [['reward','赏'],['punish','罚'],['dismiss','撤职'],['expel','逐出']].forEach(([action,label]) => {
          const button = document.createElement('button'); button.textContent = label;
          button.onclick = () => mutate(`/api/games/${game.id}/intrigue-personnel`, {kind:section.kind, action, npc_id:member.id});
          const serving = action === 'expel' && member.war_assigned;
          if (serving) button.title = '参战中，暂不可逐出';
          button.dataset.intrigueUnavailable = member.imprisoned || serving ? '1' : '0';
          button.disabled = locked() || member.imprisoned || serving; tools.appendChild(button);
        });
        const prison = document.createElement('button'); prison.textContent = member.imprisoned ? '释放' : '关押';
        prison.onclick = () => mutate(`/api/games/${game.id}/intrigue-personnel`, {kind:section.kind, action:member.imprisoned ? 'release' : 'imprison', npc_id:member.id, years:10, reason:'违抗势力法令'});
        prison.disabled = locked(); tools.appendChild(prison); row.appendChild(tools);
      }
      memberList.appendChild(row);
    });
    memberDetails.appendChild(memberList); block.appendChild(memberDetails);

    const memberIds = new Set((section.members || []).map(member => member.id));
    const detachedPrisoners = (section.prison || []).filter(prisoner => prisoner.prisoner_id !== 'player' && !memberIds.has(prisoner.prisoner_id));
    if (detachedPrisoners.length) {
      const details = document.createElement('details'); details.className = 'intrigue-details intrigue-detached-prisoners';
      const summary = document.createElement('summary'); summary.textContent = `离册囚犯（${detachedPrisoners.length}）`; details.appendChild(summary);
      detachedPrisoners.forEach(prisoner => {
        const row = document.createElement('div'); row.className = 'intrigue-member';
        const text = document.createElement('span'); text.textContent = `${prisoner.name} · 剩余 ${number(prisoner.sentence_remaining)} 年 · ${prisoner.reason || '未注明事由'}`; row.appendChild(text);
        window.NpcArt?.traits(text,prisoner);
        if (section.control_authority) {
          const release = document.createElement('button'); release.textContent = '释放'; release.disabled = locked();
          release.onclick = () => mutate(`/api/games/${game.id}/intrigue-personnel`, {kind:section.kind, action:'release', npc_id:prisoner.prisoner_id});
          row.appendChild(release);
        }
        details.appendChild(row);
      });
      block.appendChild(details);
    }

    {
      const guests = document.createElement('details'); guests.className = 'intrigue-details';
      const guestSummary = document.createElement('summary'); guestSummary.textContent = `${section.kind === 'race' ? '卿族' : section.kind === 'family' ? '家族供奉' : '客卿长老'}（${section.guests.length}）`; guests.appendChild(guestSummary);
      const guestList = document.createElement('div'); guestList.className = 'intrigue-guest-list';
      (section.guests || []).forEach(guest => {
        const row = document.createElement('div'); row.className = 'intrigue-guest'; const label = document.createElement('span'); label.textContent = `${guest.name} · 守土必至 / 征伐自愿`; row.appendChild(label);
        if(guest.npc_id!=='player')window.NpcArt?.traits(label,guest);
        if (section.control_authority && guest.npc_id !== 'player') {
          [['regularize','转正'],['remove','撤销']].forEach(([action,text]) => { const button=document.createElement('button'); button.textContent=text; button.disabled=locked(); button.onclick=()=>mutate(`/api/games/${game.id}/intrigue-guest`,{kind:section.kind,action,npc_id:guest.npc_id}); row.appendChild(button); });
        }
        guestList.appendChild(row);
      });
      if (!section.guests.length) { const empty=document.createElement('p'); empty.className='empty'; empty.textContent='暂无客卿。'; guestList.appendChild(empty); }
      if (section.kind !== 'race' && section.control_authority && section.guest_candidates.length) {
        const inviteRow=document.createElement('div'); inviteRow.className='intrigue-guest-invite'; const select=document.createElement('select');
        section.guest_candidates.forEach(candidate=>{const option=document.createElement('option');option.value=candidate.id;option.textContent=`${candidate.name} · ${candidate.relationship || '故交'} · 好感 ${candidate.affinity} · 境界序 ${candidate.realm_index}`;select.appendChild(option);});
        const button=document.createElement('button');button.textContent='邀请客卿';button.disabled=locked();button.onclick=()=>mutate(`/api/games/${game.id}/intrigue-guest`,{kind:section.kind,action:'invite',npc_id:select.value});inviteRow.append(select,button);guestList.appendChild(inviteRow);
      }
      guests.appendChild(guestList); block.appendChild(guests);
    }

    if (section.kind === 'sect' && section.disciple_recruitment) {
      const recruitment=section.disciple_recruitment, area=document.createElement('section');area.className='intrigue-recruitment';
      const heading=document.createElement('h4');heading.textContent='内政决议 · 扩招徒弟';area.appendChild(heading);
      if (recruitment.pending) {
        const note=document.createElement('p');note.className='muted';note.textContent=`${recruitment.pending.filter_summary}。${recruitment.pending.message}`;area.appendChild(note);
        const list=document.createElement('div');list.className='intrigue-recruitment-candidates';
        (recruitment.pending.candidates||[]).forEach(candidate=>{
          const label=document.createElement('label'),check=document.createElement('input'),text=document.createElement('span'),name=document.createElement('b'),detail=document.createElement('small');
          label.className='intrigue-recruitment-candidate';check.type='checkbox';check.value=candidate.id;check.disabled=locked();name.textContent=`${candidate.name} · ${candidate.realm_name} · ${candidate.gender_name}`;
          detail.textContent=`${candidate.spirit_root_name} · ${candidate.path_name} · 战力 ${number(candidate.combat_power)}（同境基准 ${Math.round(candidate.combat_ratio*100)}%） · ${candidate.age}岁${candidate.lifespan?` / 寿元 ${candidate.lifespan}`:' / 寿元无尽'}`;
          text.append(name,detail);label.append(check,text);list.appendChild(label);window.NpcArt?.traits(text,candidate);
        });
        if (!(recruitment.pending.candidates||[]).length) { const empty=document.createElement('p');empty.className='empty';empty.textContent='宗门要求太苛刻，暂无散修符合。';list.appendChild(empty); }
        const confirm=document.createElement('button');confirm.className='primary';confirm.textContent=(recruitment.pending.candidates||[]).length?'录取所选弟子':'结束本次招募';confirm.disabled=locked();confirm.onclick=()=>{
          const ids=[...list.querySelectorAll('input[type="checkbox"]:checked')].map(node=>node.value);
          mutate(`/api/games/${game.id}/intrigue-recruitment`,{action:'confirm',candidate_ids:ids});
        };area.append(list,confirm);
      } else {
        const note=document.createElement('p');note.className='muted';note.textContent=`决议通过后最多出现 ${recruitment.max_candidates} 名候选散修；条件越苛刻，越可能招不满或无人符合。战力筛选按候选人的自身境界基准计算。`;area.appendChild(note);
        const form=document.createElement('form');form.className='intrigue-recruitment-form';
        const makeSelect=(label,rows)=>{const wrap=document.createElement('label'),span=document.createElement('span'),select=document.createElement('select');span.textContent=label;(rows||[]).forEach(row=>{const option=document.createElement('option');option.value=row.id;option.textContent=row.name;select.appendChild(option);});wrap.append(span,select);form.appendChild(wrap);return select;};
        const root=makeSelect('灵根筛选',recruitment.spirit_root_options),realm=makeSelect('修为筛选',recruitment.realm_options),path=makeSelect('修炼功法',recruitment.path_options),combat=makeSelect('战斗力筛选',recruitment.combat_options),gender=makeSelect('性别筛选',recruitment.gender_options);
        const submit=document.createElement('button');submit.type='submit';submit.className='primary';submit.textContent='提交扩招决议';submit.disabled=locked()||!recruitment.available;
        form.onsubmit=event=>{event.preventDefault();mutate(`/api/games/${game.id}/intrigue-recruitment`,{action:'propose',player_vote:true,filters:{spirit_root:root.value,realm_index:realm.value,path:path.value,combat:combat.value,gender:gender.value}});};form.appendChild(submit);area.appendChild(form);
      }
      block.appendChild(area);
    }

    const vote = document.createElement('form'); vote.className = 'intrigue-resolution-form';
    const voteTitle = document.createElement('b'); voteTitle.textContent = '发起重大决议';
    const type = document.createElement('select');
    Object.entries(system.resolution_types || {}).filter(([id]) => (id !== 'replace_leader' || section.kind === 'sect') && (id !== 'imprison_member' || ['sect','family'].includes(section.kind)) && !['expand_influence','build_outpost','territory_policy','territory_spar','territory_harass','relocate'].includes(id) && id !== 'disciple_recruitment' && !(section.kind === 'sect' && id === 'mass_recruitment') && (section.kind !== 'family' || ['imprison_member','mass_recruitment','investment','policy'].includes(id))).forEach(([id,label])=>{const option=document.createElement('option');option.value=id;option.textContent=label;type.appendChild(option);});
    type.setAttribute('aria-label', `${section.kind_name}决议类型`);
    const target = document.createElement('select');
    target.setAttribute('aria-label', `${section.kind_name}决议目标`);
    const sentence = document.createElement('input'); sentence.type='number'; sentence.min='1';sentence.max='1000';sentence.step='1';sentence.value='10';sentence.setAttribute('aria-label',`${section.kind_name}监禁年数`);
    const reason = document.createElement('input');reason.type='text';reason.maxLength=40;reason.placeholder='监禁事由';reason.setAttribute('aria-label',`${section.kind_name}监禁事由`);
    const prisonNote = document.createElement('small');prisonNote.textContent='仅可监禁本组织合法在册成员；外部人物请通过势力通缉令处理。表决通过后执行，刑期 1–1000 年。';
    const playerChoice = document.createElement('select'); [['1','投赞成票'],['0','投反对票']].forEach(([value,label])=>{const option=document.createElement('option');option.value=value;option.textContent=label;playerChoice.appendChild(option);});
    const refreshTargets = () => {
      target.innerHTML=''; let rows=[];
      if (['declare_war','make_peace','form_alliance','break_alliance'].includes(type.value)) rows=section.resolution_targets || [];
      else if (type.value === 'replace_leader') rows=section.leader_candidates || [];
      else if (type.value === 'policy') rows=Object.entries(system.styles || {}).map(([id,name])=>({id,name}));
      else if (type.value === 'relocate') rows=system.available_worlds || [];
      else if (type.value === 'intervene_war') rows=section.war_targets || [];
      else if (type.value === 'imprison_member') rows=section.imprisonment_targets || [];
      const imprisoning=type.value==='imprison_member';
      sentence.hidden=reason.hidden=prisonNote.hidden=!imprisoning;
      sentence.required=imprisoning;
      sentence.dataset.intrigueUnavailable=reason.dataset.intrigueUnavailable=imprisoning?'0':'1';
      sentence.disabled=reason.disabled=!imprisoning;
      submit.dataset.intrigueUnavailable=section.decision_authority && (!imprisoning || rows.length) ? '0' : '1';
      submit.disabled=locked() || submit.dataset.intrigueUnavailable==='1';
      if (!rows.length) rows=[{id:'',name:imprisoning?'没有可监禁的在册成员':'无需指定目标'}];
      rows.forEach(row=>{const option=document.createElement('option');option.value=row.id;option.textContent=row.name;target.appendChild(option);});
    };
    const submit=document.createElement('button');submit.textContent='提交议事';submit.className='primary';submit.dataset.intrigueUnavailable=section.decision_authority?'0':'1';submit.disabled=locked()||!section.decision_authority;
    type.onchange=refreshTargets; refreshTargets();
    vote.onsubmit=event=>{event.preventDefault();mutate(`/api/games/${game.id}/intrigue-resolution`,{kind:section.kind,resolution_type:type.value,target_id:target.value,player_vote:playerChoice.value==='1',...(type.value==='imprison_member'?{years:Number(sentence.value),reason:reason.value}:{})});};
    vote.append(voteTitle,type,target,playerChoice,sentence,reason,prisonNote,submit);block.appendChild(vote);
    content.appendChild(block);
  });

  if ((system.resolutions || []).length) {
    const log=document.createElement('section');log.className='intrigue-resolution-log';const h3=document.createElement('h3');h3.textContent='近期议决';log.appendChild(h3);
    system.resolutions.forEach(resolution=>{const row=document.createElement('div');const title=document.createElement('b');const detail=document.createElement('small');title.textContent=`${resolution.faction_name} · ${resolution.type_name} · ${resolution.result==='passed'?'通过':'否决'}`;detail.textContent=`${resolution.yes}/${resolution.total} 票赞成 · ${resolution.age} 岁`;row.append(title,detail);log.appendChild(row);});content.appendChild(log);
  }
}

function updateCraftingMode() {
  const targetMode=$('#crafting-mode')?.value==='target';
  document.querySelectorAll('.tianji-target-control').forEach(node=>node.classList.toggle('hidden',!targetMode));
  $('#crafting-allocations')?.classList.toggle('hidden',targetMode);
  $('#crafting-budget')?.parentElement?.classList.toggle('hidden',targetMode);
  $('#crafting-name')?.parentElement?.classList.toggle('hidden',targetMode);
  $('#crafting-save-blueprint')?.classList.toggle('hidden',targetMode);
  if (targetMode && !$('#crafting-target')?.options.length) toast('尚无 Lv3 以上神机情报，无法目标炼制。');
}

function renderSecretArts(system) {
  const targets = system.targets || [];
  const concealment = system.concealment || {};
  const suppression = system.suppression || {};
  $('#secret-art-heading').textContent = `神识 Lv.${number(system.divine_sense_level || 0)}`;
  $('#secret-art-sense').textContent = `当前神识 Lv.${number(system.divine_sense_level || 0)}；真实修为自然增长基准 Lv.${number(system.natural_sense_level || 0)}。达到伪装修为基准可察觉收敛，达到原修为基准才能看穿真实境界。`;
  $('#secret-conceal-status').textContent = concealment.active
    ? `正在收敛为${concealment.realm_name}；你的真实属性不变，外界与主动遭遇按伪装气机判断。`
    : `当前未收敛；对外显示为${system.current_realm_name || '当前境界'}。`;
  $('#secret-suppress-status').textContent = suppression.active
    ? `实际压制为${suppression.realm_name}；原修为${suppression.true_realm_name}已封存，解除时按当前气血比例恢复。`
    : `当前未压制；修为按${system.current_realm_name || '当前境界'}完整生效。`;
  for (const selector of ['#secret-conceal-realm', '#secret-suppress-realm']) {
    const select = $(selector);
    const previous = select.value;
    select.innerHTML = '';
    targets.forEach(target => {
      const option = document.createElement('option');
      option.value = `${target.realm_index}:${target.layer || 1}`;
      option.textContent = `${target.name} · 识别基准 Lv.${target.sense_requirement}`;
      select.appendChild(option);
    });
    if (targets.some(target => `${target.realm_index}:${target.layer || 1}` === previous)) select.value = previous;
    else if (targets.length) select.value = `${targets[targets.length - 1].realm_index}:${targets[targets.length - 1].layer || 1}`;
  }
  $('#secret-conceal-activate').dataset.available = targets.length ? '1' : '0';
  $('#secret-conceal-cancel').dataset.available = concealment.active ? '1' : '0';
  $('#secret-suppress-activate').dataset.available = targets.length && !suppression.active && !system.suppression_block_reason ? '1' : '0';
  $('#secret-suppress-cancel').dataset.available = suppression.active && !system.suppression_block_reason ? '1' : '0';
  $('#secret-suppress-activate').title = $('#secret-suppress-cancel').title = system.suppression_block_reason || '';
  window.SecretArtPanel?.render(system, payload => mutate(`/api/games/${game.id}/secret-art`, payload));
}

function renderSageSystem(system) {
  const panel = $('#sage-card');
  const dock = document.querySelector('[data-panel-target="sage"]');
  const innerOuterPanel = $('#sage-inner-outer-card');
  const innerOuterDock = document.querySelector('[data-panel-target="sage-inner-outer"]');
  const visible = !!system.available;
  const teachingVisible = visible && !!system.teaching_available;
  panel?.classList.toggle('hidden', !teachingVisible);
  dock?.classList.toggle('hidden', !teachingVisible);
  innerOuterPanel?.classList.toggle('hidden', !visible);
  innerOuterDock?.classList.toggle('hidden', !visible);
  if (!visible) {
    window.UtilityPanels?.close('sage');
    window.UtilityPanels?.close('sage-inner-outer');
    return;
  }
  if (!teachingVisible) window.UtilityPanels?.close('sage');
  UtilityPanels.schedule('sage', teachingVisible ? () => paintSageTeaching(system) : null);
  UtilityPanels.schedule('sage-inner-outer', () => paintSageInnerOuter(system));
}

function paintSageInnerOuter(system) {
  const inner = system.inner_outer || {};
  $('#sage-inner-outer-heading').textContent = `浩然 Lv.${inner.level || 0}`;
  const haoranSummary = $('#sage-haoran-summary'); haoranSummary.innerHTML = '';
  const level = document.createElement('strong'); level.textContent = `浩然之气 Lv.${inner.level || 0}`;
  const exp = document.createElement('span'); exp.textContent = Number(inner.level || 0) >= Number(inner.max_level || 30)
    ? `${number(inner.exp || 0)} · 已达当前上限`
    : `${number(inner.exp || 0)} / ${number(inner.next_threshold || 0)}`;
  const progress = document.createElement('div'); progress.className = 'sage-haoran-progress';
  const floor = Number(inner.level_floor || 0), next = Number(inner.next_threshold || 1);
  const ratio = Number(inner.level || 0) >= Number(inner.max_level || 30) ? 1 : Math.max(0, Math.min(1, (Number(inner.exp || 0) - floor) / Math.max(1, next - floor)));
  const fill = document.createElement('i'); fill.style.width = `${ratio * 100}%`; progress.appendChild(fill);
  haoranSummary.append(level, exp, progress);
  const passives = $('#sage-haoran-passives'); passives.innerHTML = '';
  (inner.passive_text || []).forEach(text => { const chip=document.createElement('span'); chip.textContent=text; passives.appendChild(chip); });
  if (!passives.childElementCount) passives.innerHTML = '<small>炼化第一部经典后开始形成浩然被动。</small>';

  const manualList = $('#sage-manual-list'); manualList.innerHTML = '';
  (inner.manuals || []).forEach(manual => {
    const row=document.createElement('div'); row.className=`sage-manual${manual.can_refine ? ' refinable' : ''}`;
    const info=document.createElement('span');
    const title=document.createElement('b'); title.textContent=`《${manual.name}》Lv.${manual.manual_level} ×${manual.quantity}`;
    const detail=document.createElement('small'); detail.textContent=`原初 ${manual.origin_realm_name}（${manual.origin_realm_index}阶） · 已参 Lv.${manual.refined_level} · ${manual.can_refine ? `新增 Lv.${manual.refined_level + 1}—Lv.${manual.manual_level}，浩然 +${number(manual.gain)}` : '没有新的经典内容'}`;
    info.append(title,detail);
    const button=document.createElement('button'); button.type='button'; button.className='sage-inner-outer-action'; button.dataset.available=manual.can_refine?'1':'0'; button.textContent=manual.can_refine?'炼化':'已参透'; button.disabled=busy||!manual.can_refine||!!game.pending_event||!game.player.alive;
    button.onclick=()=>openGameConfirm({title:'炼化传承玉简',body:`确认消耗《${manual.name}》Lv.${manual.manual_level}？本次获得 ${number(manual.gain)} 浩然经验；相同或更低等级以后不能再次产生收益。`,confirmText:'炼化',onConfirm:()=>mutate(`/api/games/${game.id}/sage-refine-manual`,{item_id:manual.item_id})});
    row.append(info,button); manualList.appendChild(row);
  });
  if (!manualList.childElementCount) manualList.innerHTML='<p class="empty">包裹中没有传承玉简。</p>';

  const classicList = $('#sage-classic-list'); classicList.innerHTML='';
  (inner.classics || []).forEach(classic => {
    const row=document.createElement('div'); row.className='sage-classic';
    row.innerHTML=htmlText`<b>${classic.name}</b><span>原初 ${classic.origin_realm_name}</span><strong>已参 Lv.${classic.refined_level} / 9</strong><small>${classic.manual_level > classic.refined_level ? `包裹有 Lv.${classic.manual_level} 玉简，可再得 ${number(classic.gain)}` : '暂无更高等级玉简'}</small>`;
    classicList.appendChild(row);
  });
  if (!classicList.childElementCount) classicList.innerHTML='<p class="empty">尚未炼化任何经典。</p>';

  const outerList=$('#sage-outer-list'); outerList.innerHTML='';
  (inner.outer_actions || []).forEach(action=>{
    const card=document.createElement('div'); card.className='sage-outer-card';
    const title=document.createElement('b'); title.textContent=action.name;
    const reward=document.createElement('strong'); reward.textContent=action.reward;
    const cost=document.createElement('span'); cost.textContent=`消耗 ${number(action.cost)} 浩然经验 · Lv.${action.before_level} → Lv.${action.after_level}`;
    const changes=document.createElement('small'); changes.textContent=(action.effect_changes||[]).join('；')||'本次消费不跨越浩然被动档位';
    const button=document.createElement('button'); button.type='button'; button.className='sage-inner-outer-action'; button.dataset.available=action.can_use?'1':'0'; button.textContent=action.can_use?'预览并施行':action.reason||'不可施行'; button.disabled=busy||!action.can_use||!!game.pending_event||!game.player.alive;
    button.onclick=()=>openGameConfirm({title:`外王 · ${action.name}`,body:`${action.reward}\n浩然经验：${number(action.before_exp)} → ${number(action.after_exp)}\n浩然等级：Lv.${action.before_level} → Lv.${action.after_level}\n${(action.effect_changes||[]).join('\n')||'长期被动数值不跨档'}\n此消费不可逆。`,confirmText:'确认施行',onConfirm:()=>mutate(`/api/games/${game.id}/sage-outer-king`,{action:action.id})});
    card.append(title,reward,cost,changes,button); outerList.appendChild(card);
  });

}

function paintSageTeaching(system) {
  const doctrines = system.doctrines || [];
  const current = doctrines.find(row => row.id === system.membership_id);
  $('#sage-heading').textContent = current ? current.name : system.teaching_available ? '尚未入说' : '游学诸界';
  const numeric = system.numeric_rules || {};
  const controlLead = Number(numeric.control_lead_percent ?? 10).toFixed(1).replace(/\.0$/, '');
  $('#sage-note').textContent = `本界各家学说共分 ${numeric.world_pool || 100} 点学说声望，单一学说最高 ${numeric.doctrine_cap || 60} 点；门内威望高出现任执掌者 ${controlLead}% 方可接掌道统。学说只接纳儒修，跨界期间玩家席位冻结。`;
  $('#sage-teaching-sections')?.classList.toggle('hidden', !system.teaching_available);

  const membership = $('#sage-membership'); membership.innerHTML = '';
  if (current) {
    const title = document.createElement('h3'); title.textContent = `${current.name} · 学说声望 ${Number(current.external || 0).toFixed(1)}/${numeric.doctrine_cap || 60}`;
    const details = document.createElement('p'); details.textContent = `你的席次 ${current.player_rank || '未入榜'} · 门人 ${(current.active_disciples || []).length} · 已出师 ${current.graduates || 0} · 奉祀 ${(system.sages || {})[current.sage_id]?.name || '孔子'}`;
    const curve = system.disciple_curve || {};
    const curveText = document.createElement('p'); curveText.className = 'muted'; curveText.textContent = `门人规模基准 N₀=${curve.n0 || 0}，硬上限 ${curve.hard_cap || 0}；当前突破修正 ${(Number(curve.breakthrough_pp || 0) >= 0 ? '+' : '')}${Number(curve.breakthrough_pp || 0).toFixed(2)} 个百分点。`;
    const finalEffects = document.createElement('div'); finalEffects.className = 'sage-effect-summary current';
    const finalTitle = document.createElement('b'); finalTitle.textContent = '当前最终生效'; finalEffects.appendChild(finalTitle);
    const effectChips = document.createElement('div'); effectChips.className = 'sage-effect-chips';
    (system.effect_text || []).forEach(text => { const chip = document.createElement('span'); chip.textContent = text; effectChips.appendChild(chip); });
    if (!effectChips.childElementCount) effectChips.innerHTML = '<small>当前没有额外数值效果。</small>';
    finalEffects.appendChild(effectChips);
    const actions = document.createElement('div'); actions.className = 'sage-actions';
    ['sage_preach','sage_teach','sage_answer'].forEach(action => {
      const values = system.action_values?.[action] || {};
      const button = document.createElement('button'); button.type = 'button'; button.className = 'sage-action-card';
      const realmScale = Number(numeric.inner_realm_scale_percent || 8) / 100;
      button.innerHTML = htmlText`<b>${values.name || action}</b><span>学说声望 +${Number(values.external || 0).toFixed(1)} · 门内威望 +${Number(values.inner || 0).toFixed(1)}（境界修正 ×${(1 + Number(game.player.realm_index || 0) * realmScale).toFixed(2)}）</span><small>HP -${values.hp_cost_percent || 0}% · MP -${values.mp_cost_percent || 0}%｜${values.description || ''}</small>`;
      button.onclick = () => mutate(`/api/games/${game.id}/advance`, {action, years:1}); actions.appendChild(button);
    });
    const recruit = document.createElement('button'); recruit.type = 'button'; recruit.textContent = system.recruit_enabled ? '停止收徒' : '开启收徒';
    recruit.onclick = () => mutate(`/api/games/${game.id}/sage-recruitment`, {enabled:!system.recruit_enabled});
    const leave = document.createElement('button'); leave.type = 'button'; leave.textContent = '退出学说';
    leave.onclick = () => openGameConfirm({title:'退出学说', body:'你的门内威望将归零，十年内不能重新加入本界学说。', confirmText:'确认退出', onConfirm:()=>mutate(`/api/games/${game.id}/sage-doctrine`, {action:'leave'})});
    actions.append(recruit, leave); membership.append(title, details, curveText, finalEffects, actions);
  } else {
    membership.innerHTML = '<h3>游学之身</h3><p class="muted">可加入本界已有学说；结丹后也可选择四层主张开宗立说。</p>';
  }

  const list = $('#sage-doctrine-list'); list.innerHTML = '';
  doctrines.forEach(doctrine => {
    const row = document.createElement('div'); row.className = `sage-doctrine${doctrine.id === system.membership_id ? ' active' : ''}`;
    const title = document.createElement('b'); title.textContent = `${doctrine.name} · 学说声望 ${Number(doctrine.external || 0).toFixed(1)}`;
    const details = document.createElement('small'); details.textContent = `成员 ${(doctrine.members || []).length} · 执掌者 ${(doctrine.members || []).find(member => member.id === doctrine.controller_id)?.name || '无'} · 先贤 ${(system.sages || {})[doctrine.sage_id]?.name || '孔子'}`;
    const tenets = document.createElement('small'); tenets.className = 'sage-doctrine-tenets'; tenets.textContent = `宗旨：${(doctrine.combo_details || []).map(item => item.name).join(' · ') || '未载'}`;
    const effects = document.createElement('div'); effects.className = 'sage-effect-chips';
    (doctrine.passive_effect_text || []).forEach(text => { const chip = document.createElement('span'); chip.textContent = text; effects.appendChild(chip); });
    row.append(title, details, tenets, effects);
    if (!system.membership_id) { const join = document.createElement('button'); join.textContent = '加入'; join.onclick = () => mutate(`/api/games/${game.id}/sage-doctrine`, {action:'join', doctrine_id:doctrine.id}); row.appendChild(join); }
    const ranking = document.createElement('div'); ranking.className = 'sage-ranking';
    const rankingTitle = document.createElement('div'); rankingTitle.className = 'sage-ranking-title'; rankingTitle.innerHTML = '<b>学说席次</b><small>执掌者固定列首，其余按门内威望排序</small>'; ranking.appendChild(rankingTitle);
    (doctrine.members || []).forEach(member => {
      const memberRow = document.createElement('div'); memberRow.className = `sage-member-row${member.is_player ? ' player' : ''}`;
      const identity = document.createElement('span'); identity.className = 'sage-member-identity';
      identity.innerHTML = htmlText`<i>${member.rank}</i><span><b>${member.name}${member.is_player ? '（你）' : ''}</b><small>${member.role_name} · ${member.realm_name}</small></span>`;
      const values = document.createElement('span'); values.className = 'sage-member-values'; values.innerHTML = htmlText`<b>门内威望 ${Number(member.inner || 0).toFixed(2)}</b><small>战力 ${number(member.combat_power || 0)}</small>`;
      window.NpcArt?.traits(identity.lastElementChild,member);
      memberRow.append(identity, values);
      if (!member.is_player && system.membership_id) {
        const debate = document.createElement('button'); debate.type = 'button'; debate.className = 'sage-debate-button';
        const same = doctrine.id === system.membership_id;
        debate.textContent = same ? `同门论道 · 胜则门内威望 +${Number(system.debate_values?.same_doctrine_inner_gain || 1.2).toFixed(1)}` : `学派论道 · 胜则学说声望 +${Number(system.debate_values?.other_doctrine_external_gain || .8).toFixed(1)}`;
        debate.disabled = !member.can_debate;
        if (!member.can_debate && member.debate_available_age > Number(game.player.age || 0)) debate.title = `${member.debate_available_age} 岁后可再论道`;
        debate.onclick = () => mutate(`/api/games/${game.id}/sage-debate`, {doctrine_id:doctrine.id, member_id:member.id});
        memberRow.appendChild(debate);
      }
      ranking.appendChild(memberRow);
    });
    row.appendChild(ranking);
    list.appendChild(row);
  });

  const fields = {classic:'sage-classic',philosophy:'sage-philosophy',practice:'sage-practice',script:'sage-script'};
  const updateFoundingPreview = () => {
    const preview = $('#sage-founding-preview'); preview.innerHTML = '';
    const heading = document.createElement('b'); heading.textContent = '立说后固定效果'; preview.appendChild(heading);
    const chips = document.createElement('div'); chips.className = 'sage-effect-chips';
    Object.values(fields).forEach(id => {
      const select = $(`#${id}`); const detail = system.choice_details?.[select.value] || {};
      const detailNode = $(`#${id}-detail`);
      if (detailNode) detailNode.textContent = `${detail.description || ''}${detail.effect_text?.length ? `｜${detail.effect_text.join('、')}` : ''}`;
      (detail.effect_text || []).forEach(text => { const chip = document.createElement('span'); chip.textContent = `${detail.name} · ${text}`; chips.appendChild(chip); });
    });
    preview.appendChild(chips);
  };
  Object.entries(fields).forEach(([key, id]) => {
    const select = $(`#${id}`); select.innerHTML = '';
    (system.combination_choices?.[key] || []).forEach(value => {
      const option = document.createElement('option'); option.value = value;
      option.textContent = system.choice_details?.[value]?.name || value; select.appendChild(option);
    });
    select.onchange = updateFoundingPreview;
  });
  updateFoundingPreview();
  $('#sage-founding').classList.toggle('hidden', !!system.membership_id || Number(game.player.realm_index) < 3);
  $('#sage-found').onclick = () => mutate(`/api/games/${game.id}/sage-doctrine`, {action:'found', name:$('#sage-doctrine-name').value, combo:{classic:$('#sage-classic').value, philosophy:$('#sage-philosophy').value, practice:$('#sage-practice').value, script:$('#sage-script').value}});

  const worship = $('#sage-worship-list'); worship.innerHTML = '';
  Object.entries(system.sages || {}).forEach(([sageId, sage]) => {
    const button = document.createElement('button'); button.type = 'button';
    button.className = `sage-worship-card${current?.sage_id === sageId ? ' active' : ''}${sage.compatible_current ? ' compatible' : ''}`;
    const header = document.createElement('span'); header.className = 'sage-worship-head';
    const name = document.createElement('b'); name.textContent = sage.name;
    const state = document.createElement('i'); state.textContent = current?.sage_id === sageId ? '当前奉祀' : sage.compatible_current ? '相性契合' : '折半生效';
    header.append(name, state);
    const description = document.createElement('small'); description.textContent = sage.description || '';
    const affinity = document.createElement('small'); affinity.className = 'sage-affinity'; affinity.textContent = `相性：${(sage.compatible_names || []).join('、') || '无'}`;
    const effect = document.createElement('strong'); effect.textContent = `当前组合：${(sage.applied_effect_text || []).join('、') || '无数值效果'}`;
    button.append(header, description, affinity, effect);
    button.disabled = !current || current.player_rank > 3 || current.sage_id === sageId;
    button.onclick = () => mutate(`/api/games/${game.id}/sage-worship`, {sage_id:sageId}); worship.appendChild(button);
  });
}

function renderFaction(faction) {
  UtilityPanels.schedule('faction', game?.spatial?.scene?.society ? null : () => paintFaction(faction));
}

function paintFaction(faction) {
  const summary = $('#faction-summary'); summary.innerHTML = '';
  const diplomacyDetail = $('#faction-diplomacy-detail'); diplomacyDetail.innerHTML = '';
  const rewards = $('#faction-rewards'); const roster = $('#faction-roster'); const dispatch = $('#faction-dispatch');
  rewards.classList.toggle('hidden', !faction.member); roster.classList.toggle('hidden', !faction.member);
  dispatch.classList.toggle('hidden', !faction.member || !faction.can_dispatch);
  RaceCouncil.directory(summary, game.race_system, faction.member);
  if (!faction.member) {
    $('#faction-title').textContent = `${faction.world_name}宗门`; $('#faction-role').textContent = faction.system_available ? '尚未入门' : '暂未开放';
    $('#faction-description').textContent = faction.system_available
      ? `在${faction.world_name}游历时可能遇到当地宗门招募。加入后可领取年度福利，也必须承担本界宗门任务。`
      : `${faction.world_name}当前尚未配置可加入宗门。`;
    faction.available.forEach(entry => {
      const card = document.createElement('div'); card.className = 'faction-brief';
      const name = document.createElement('b'); name.textContent = entry.name;
      const detail = document.createElement('span'); detail.textContent = `${entry.path} · ${entry.description}`;
      card.append(name, detail); summary.appendChild(card);
      if (game.tutorial?.guide.active && game.tutorial.guide.step === 'join' && game.tutorial.guide.admissions.some(s => s.id === entry.id)) {
        const join = document.createElement('button'); join.type = 'button'; join.className = 'tutorial-faction-join';
        join.dataset.factionId = entry.id; join.textContent = `接受引荐，加入${entry.name}`;
        join.onclick = () => mutate(`/api/games/${game.id}/tutorial`, {action:'guide_join', step:'join', target_id:entry.id}); card.append(join);
      }
    });
    if (faction.can_found) summary.appendChild(namedCreationForm('创建自己的宗门', '宗门名号', '开宗立派', name => mutate(`/api/games/${game.id}/create-faction`, {name})));
    return;
  }
  $('#faction-title').textContent = faction.name; $('#faction-role').textContent = faction.role;
  $('#faction-description').textContent = faction.description;
  const details = document.createElement('p'); details.className = 'faction-meta';
  details.textContent = `${timelineText(faction.join_age)}入门 · 宗门贡献 ${faction.contribution} · 宗门总战力 ${number(faction.total_power || 0)}`; summary.appendChild(details);
  window.renderOrganizationFinance?.(summary, faction.finance);
  window.SectTasks?.render(summary,faction.task_board,payload=>mutate(`/api/games/${game.id}/sect-task`,payload));
  window.renderOrganizationBusiness?.(summary, 'sect', faction, game, payload => mutate(`/api/games/${game.id}/fleet-action`, payload));
  window.InstitutionGovernance?.render(summary,(game.fleet_network?.institutions||[]).filter(r=>r.kind==='sect'&&r.id==='organization:sect:'+game.player.faction_id),payload=>mutate(`/api/games/${game.id}/fleet-action`,payload));
  window.OrganizationDepot?.render(summary, faction.depot, payload => mutate(`/api/games/${game.id}/fleet-action`, payload));
  window.OrganizationHeritage?.render(summary, faction.heritage, payload => mutate(`/api/games/${game.id}/fleet-action`, payload));
  if (faction.can_leave) {
    const leave = document.createElement('button'); leave.className = 'relationship-exit'; leave.textContent = '退出宗门';
    leave.onclick = () => mutate(`/api/games/${game.id}/leave-faction`, {}); summary.appendChild(leave);
  }
  if (faction.can_arrange_succession) {
    const succession = document.createElement('button'); succession.className = 'relationship-action';
    succession.textContent = faction.succession_plan?.arranged
      ? `已安排${faction.succession_plan.successor_name || '门人'}继任`
      : '安排后事并指定继任者';
    succession.disabled = !!faction.succession_plan?.arranged;
    succession.onclick = () => mutate(`/api/games/${game.id}/faction-succession`, {});
    summary.appendChild(succession);
  }
  if (faction.founded_by_player && faction.pressure > 0) {
    const warning = document.createElement('p'); warning.className = 'governance-warning';
    warning.textContent = `护山失败 ${faction.pressure}/${faction.pressure_limit}；每次排挤都会触发守山事件，第三次防守失败才会解散。`;
    summary.appendChild(warning);
  }
  if (faction.has_diplomatic_voice && faction.diplomacy?.length) {
    summary.appendChild(diplomacyForm(
      faction.diplomacy, `/api/games/${game.id}/faction-diplomacy`, '召开宗门外交表决'
    ));
    faction.diplomacy.filter(entry => entry.transfer_candidates?.length).forEach(entry => {
      summary.appendChild(vassalTransferForm('sect', entry.target_id, entry.target_name, entry.transfer_candidates));
    });
  }
  if (faction.diplomacy?.length) {
    const heading = document.createElement('h3'); heading.textContent = '外交详情与大事'; diplomacyDetail.appendChild(heading);
  }
  (faction.diplomacy || []).forEach(entry => {
    const card = document.createElement('div'); card.className = `diplomacy-detail-card ${entry.status}`;
    const vote = entry.last_vote ? ` · 最近表决 ${entry.last_vote.yes}/${entry.last_vote.total} 票${entry.last_vote.passed ? '通过' : '未通过'}` : '';
    const truce = entry.truce_units_remaining ? ` · 停战期剩 ${entry.truce_units_remaining} 单位` : '';
    const dependency = entry.status === 'vassal' ? ` · ${entry.overlord === faction.id ? '对方依附本宗' : '本宗依附对方'}` : '';
    const leaders = entry.leaders?.length ? entry.leaders.join('、') : '暂无坐镇修士';
    card.innerHTML = htmlText`<b>${entry.target_name} · ${entry.status_name}</b><small>宗门好感 ${number(entry.affinity)} · 在册 ${entry.living_count} 人 · 总战力 ${number(entry.combined_power)}${truce}${dependency}${vote}</small><small>坐镇修士：${leaders}</small>`;
    if (entry.recent_events?.length) {
      const news = document.createElement('div'); news.className = 'diplomacy-news';
      entry.recent_events.forEach(event => {
        const line = document.createElement('small'); line.textContent = `${timelineText(event.age)} · ${event.summary}`; news.appendChild(line);
      });
      card.appendChild(news);
    }
    diplomacyDetail.appendChild(card);
  });
  if (faction.diplomacy_events?.length) {
    const feed = document.createElement('section'); feed.className = 'diplomacy-news';
    const heading = document.createElement('h3'); heading.textContent = '近期宗门外交大事'; feed.appendChild(heading);
    faction.diplomacy_events.forEach(event => {
      const line = document.createElement('small'); line.textContent = `${timelineText(event.age)} · ${event.summary}`; feed.appendChild(line);
    });
    diplomacyDetail.appendChild(feed);
  }
  if (faction.can_dispatch) {
    $('#faction-dispatch-hint').textContent = faction.dispatch_used
      ? '本年度已经派遣过弟子，来年方可再次差遣。'
      : `每年可派遣一次，消耗 ${faction.dispatch_cost} 点宗门贡献；成功率约 ${percent(faction.dispatch_success)}。`;
    document.querySelectorAll('[data-dispatch]').forEach(button => {
      button.onclick = () => mutate(`/api/games/${game.id}/faction-dispatch`, {target:button.dataset.dispatch});
      button.disabled = busy || faction.dispatch_used || faction.contribution < faction.dispatch_cost || !!game.pending_event || !game.player.alive;
    });
  }
  $('#faction-reward-hint').textContent = faction.fixed_reward_unlocked
    ? '元婴初期后拥有议事席，可勾选并固定今后的年度奖励。'
    : '元婴初期前，年度结算会从下列福利中随机发放一项。';
  const options = $('#faction-reward-options'); options.innerHTML = '';
  Object.entries(faction.reward_options).forEach(([id, reward]) => {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'reward-choice';
    if (faction.reward_preference === id) button.classList.add('selected');
    button.innerHTML = htmlText`<b>${reward.name}</b><span>${reward.description}</span>`;
    button.disabled = !faction.fixed_reward_unlocked || busy || !!game.pending_event || !game.player.alive;
    button.onclick = () => mutate(`/api/games/${game.id}/faction-reward`, {reward_id:id});
    options.appendChild(button);
  });
  $('#faction-roster-note').textContent = `按修为降序 · 已陨落 ${faction.fallen_count} 人`;
  const list = $('#faction-roster-list'); list.innerHTML = '';
  faction.roster.forEach((npc, index) => {
    const row = document.createElement('div'); row.className = 'roster-row';
    if (npc.is_player) row.classList.add('self');
    const order = document.createElement('i'); order.textContent = String(index + 1).padStart(2, '0');
    const relation = npc.is_master ? ' · 师父' : npc.is_disciple ? ' · 弟子' : npc.is_friend ? ' · 道友' : '';
    const identity = document.createElement('div'); identity.className = 'roster-identity';
    const heading = document.createElement('div'); heading.className = 'roster-heading';
    const name = document.createElement('b'); name.textContent = `${npc.name}${npc.is_player ? '（你）' : ''}${relation}`;
    const cultivation = document.createElement('strong'); cultivation.textContent = npc.cultivation_ranks ? `修为 ${npc.realm_name} · 炼体 ${npc.cultivation_ranks.body.name} · 神识 ${npc.cultivation_ranks.sense.name}` : npc.realm_name;
    heading.append(name, cultivation); identity.appendChild(heading);
    const biography = document.createElement('p'); biography.className = 'roster-biography';
    biography.textContent = [npc.title, npc.gender_name || '性别未明', npc.race_name || '种族未明', cultivationIdentity(npc), npc.spirit_root_name || '灵根未明'].filter(Boolean).join(' · ');
    identity.appendChild(biography);
    const status = document.createElement('dl'); status.className = 'roster-status';
    const addStatus = (label, value, warning = false) => {
      const field = document.createElement('div'); if (warning) field.className = 'warning';
      const term = document.createElement('dt'); term.textContent = label;
      const detail = document.createElement('dd'); detail.textContent = value;
      field.append(term, detail); status.appendChild(field);
    };
    addStatus('年龄', `${npc.age} 岁`);
    addStatus('寿元', npc.lifespan == null ? '无尽' : `${npc.lifespan} 岁`);
    addStatus('战力', number(npc.combat_power || 0));
    addStatus('宗门贡献', number(npc.is_player ? faction.contribution : npc.contribution || 0));
    addStatus('突破', npc.breakthrough_chance == null ? '当前无瓶颈' : percent(npc.breakthrough_chance));
    if (npc.affinity != null) addStatus('好感', `${number(npc.affinity)}${npc.attitude ? ` · ${npc.attitude}` : ''}`);
    if (npc.wounds) addStatus('伤势', `负伤 ${npc.wounds} 级`, true);
    if (npc.social_hint?.companion_name) addStatus('道侣', npc.social_hint.companion_name);
    if (npc.social_hint?.concubine_count) addStatus('侍妾', `${npc.social_hint.concubine_count} 人`);
    if (npc.treasure_name) addStatus('重宝', npc.treasure_name);
    if (npc.learned_techniques?.length) addStatus('所学功法',npc.learned_techniques.map(t=>`${t.name} Lv.${t.level}`).join('、'));
    if (npc.main_technique_name) addStatus('主修功法', `${npc.main_technique_name} Lv.${npc.main_technique_level || 1}`);
    if (npc.combat_artifact_name) addStatus('主战法宝', npc.combat_artifact_name);
    identity.appendChild(status);
    if (npc.is_player) window.NpcArt?.selfAvatar(identity,game.player,()=>$('#player-details-dialog').showModal());
    else window.NpcArt?.avatar(identity,npc,true);
    const controls = document.createElement('div'); controls.className = 'relationship-actions';
    if (npc.can_request_master) controls.appendChild(relationshipButton(npc, 'master', '拜师'));
    if (npc.can_accept_disciple) controls.appendChild(relationshipButton(npc, 'disciple', '收徒'));
    if (npc.in_party) controls.appendChild(partyButton(npc, 'leave', '离队'));
    else if (npc.can_invite_party) controls.appendChild(partyButton(npc, 'invite', '邀请同行'));
    if (npc.can_propose_companion) controls.appendChild(companionProposalButton(npc));
    if (npc.can_befriend) controls.appendChild(friendButton(npc));
    if (npc.can_recruit_concubine) {
      const concubine = document.createElement('button'); concubine.className = 'relationship-action'; concubine.textContent = '纳为侍妾';
      concubine.onclick = () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:npc.id, action:'recruit'}); controls.appendChild(concubine);
    }
    if (npc.can_intercept) {
      const intercept = document.createElement('button'); intercept.className = 'relationship-action danger'; intercept.textContent = '截杀';
      intercept.dataset.available = '1';
      intercept.onclick = () => mutate(`/api/games/${game.id}/faction-intercept`, {npc_id:npc.id});
      controls.appendChild(intercept);
    }
    row.append(order, identity, controls); list.appendChild(row);
  });

  function relationshipButton(npc, role, label) {
    const button = document.createElement('button'); button.className = 'relationship-action'; button.textContent = label;
    button.onclick = () => mutate(`/api/games/${game.id}/faction-relationship`, {npc_id:npc.id, role});
    return button;
  }
  function partyButton(npc, action, label) {
    const button = document.createElement('button'); button.className = 'party-action'; button.textContent = label;
    button.onclick = () => mutate(`/api/games/${game.id}/party`, {npc_id:npc.id, action});
    return button;
  }
  function companionProposalButton(npc) {
    const button = document.createElement('button'); button.className = 'companion-action'; button.textContent = '结为道侣';
    button.onclick = () => mutate(`/api/games/${game.id}/dao-companion`, {npc_id:npc.id, action:'propose'});
    return button;
  }
  function friendButton(npc) {
    const button = document.createElement('button'); button.className = 'friend-action'; button.textContent = '结为道友';
    button.onclick = () => mutate(`/api/games/${game.id}/dao-friend`, {npc_id:npc.id, action:'befriend'});
    return button;
  }
}

function renderWars(system) {
  const {id, updated_at: revision} = game;
  const sendWar = (operation, payload) => mutate(`/api/games/${id}/${operation}`, {...payload, expected_revision:revision});
  const list = $('#war-list'); list.innerHTML = '';
  window.StrategicWarPanel?.render(system.strategic, game.id, payload=>mutate(`/api/games/${game.id}/strategic-war`,payload));
  const strategicCount=(system.strategic?.wars||[]).filter(w=>w.status!=='ended').length;
  const independentCount=(system.wars||[]).filter(w=>['active','peace_ready'].includes(w.status)).length;
  $('#war-status').textContent = strategicCount||independentCount ? `战争 ${strategicCount} · 独立战役 ${independentCount}` : '当前无战事';
  if (!system.wars?.length) {
    if(system.strategic?.wars?.length)return;
    list.innerHTML = '<p class="empty">暂无战事。宣战通过后，可在这里查看战况。</p>';
    return;
  }
  system.wars.forEach(war => {
    const card = document.createElement('details'); card.className = `war-card ${war.status}`;
    card.dataset.warId=war.id;
    card.open = ['active', 'peace_ready'].includes(war.status);
    const summary = document.createElement('summary');
    const state = war.status === 'ended' ? '已结束' : war.kind==='race' ? '旧族战待接续' : war.status === 'peace_ready' ? '胜负已定' : war.controller === 'player' ? '由你指挥' : 'AI 演算中';
    summary.innerHTML = htmlText`<b>${war.attacker_name || '未知进攻方'} vs ${war.defender_name || '未知防御方'}</b><span>${state} · ${war.player_side ? '本方' : '攻方'}战争分数 ${number(war.display_score)}</span>`;
    const body = document.createElement('div'); body.className = 'war-body';
    const morale = document.createElement('div'); morale.className = 'war-morale';
    const attackPower = war.power_summary?.attacker || {};
    const defendPower = war.power_summary?.defender || {};
    const attackFormation = war.formation_summary?.attacker || {};
    const defendFormation = war.formation_summary?.defender || {};
    const formationLine = formation => formation.active
      ? `${formation.name} · 完整度 ${percent(formation.integrity || 0)} · 战役修正 ${formation.modifier >= 1 ? '+' : ''}${percent((formation.modifier || 1) - 1)}${formation.conditions?.length ? ` · ${formation.conditions.join('、')}` : ''}`
      : '无统御阵势';
    morale.innerHTML = htmlText`<div><b>${war.attacker_name || '未知进攻方'}</b><span>士气 ${number(war.morale.attacker)} · 厌战 ${number(war.exhaustion.attacker)}%</span><small>总战力 ${number(attackPower.total || 0)} · 高阶战力 ${number(attackPower.elite || 0)} · 阵势后 ${number(attackPower.effective_composite || attackPower.composite || 0)}</small><small>${formationLine(attackFormation)}</small><i style="width:${Math.min(100, war.morale.attacker)}%"></i></div><div><b>${war.defender_name || '未知防御方'}（守方战力 +10%）</b><span>士气 ${number(war.morale.defender)} · 厌战 ${number(war.exhaustion.defender)}%</span><small>总战力 ${number(defendPower.total || 0)} · 高阶战力 ${number(defendPower.elite || 0)} · 阵势后 ${number(defendPower.effective_composite || defendPower.composite || 0)}</small><small>${formationLine(defendFormation)}</small><i style="width:${Math.min(100, war.morale.defender)}%"></i></div>`;
    body.appendChild(morale);
    window.WarLogistics?.render(body, war, action => sendWar('war-action', {war_id:war.id, action}));
    const coalitions = document.createElement('div'); coalitions.className = 'war-coalitions';
    ['attacker', 'defender'].forEach(side => {
      const column = document.createElement('section');
      const heading = document.createElement('b'); heading.textContent = side === 'attacker' ? '进攻阵营' : '防御阵营'; column.appendChild(heading);
      (war.coalitions?.[side] || []).forEach(power => {
        const tag = document.createElement('span'); tag.textContent = `${power.name || power.id || '未知势力'}${power.role === 'leader' ? '（战争领袖）' : '（盟友）'}`; column.appendChild(tag);
      });
      coalitions.appendChild(column);
    });
    body.appendChild(coalitions);
    if(war.economic_transfers?.length){
      const receipt=document.createElement('section');receipt.className='war-economic-receipt';
      const title=document.createElement('h3');title.textContent='战后经济产权交接';receipt.append(title);
      for(const row of war.economic_transfers){const line=document.createElement('p');line.textContent=`第 ${row.year} 年 · 产业 ${row.estates.length} 处 / 市税 ${row.markets.length} 处 / 接管商队 ${row.fleets.length} 支 / 独立商队 ${row.released.length} 支`;receipt.append(line);}
      const note=document.createElement('small');note.textContent='资产保留原地点与库存；接管产业暂停后续生产，请到所在地恢复经营。';receipt.append(note);body.append(receipt);
    }
    const rosters = document.createElement('div'); rosters.className = 'war-rosters';
    ['attacker', 'defender'].forEach(side => {
      const column = document.createElement('section');
      const heading = document.createElement('h3'); heading.textContent = side === 'attacker' ? '进攻方参战修士' : '防御方参战修士'; column.appendChild(heading);
      (war.roster?.[side] || []).forEach(npc => {
        const row = document.createElement('small');
        const death = ({battle:'阵亡', execution:'依约处死'})[npc.war_death] || '已故';
        row.className = !npc.alive ? 'fallen' : npc.escaped ? 'escaped' : '';
        row.textContent = `${npc.name || '无名修士'}〔${npc.owner_name || '势力未明'}〕 · ${npc.realm_name || '境界未明'} · 战力 ${number(npc.combat_power)}${!npc.alive ? ` · ${death}` : npc.escaped ? ' · 逃脱' : npc.wounds ? ` · 负伤${npc.wounds}级` : ''}`;
        window.NpcArt?.traits(row,npc);
        column.appendChild(row);
      });
      rosters.appendChild(column);
    });
    body.appendChild(rosters);
    const actions = document.createElement('div'); actions.className = 'war-actions war-command-group';
    const roundOrder = {expected_battles: war.battles ?? 0};
    if (war.can_participate && war.status === 'active') {
      actions.appendChild(warButton(war.id, 'participate_round', `亲自参加第 ${Number(war.battles || 0) + 1} 场会战`, false, roundOrder));
    }
    if (war.player_controls && war.status !== 'ended') {
      if (war.can_call_allies && war.status === 'active') actions.appendChild(warAllyForm(war));
      if (!war.preliminary_resolved && war.status === 'active') actions.appendChild(warButton(war.id, 'conquest', '先锋出阵'));
      if (war.status === 'active') actions.appendChild(warButton(war.id, 'round', war.preliminary_resolved ? '命主力会战（本人不参战）' : '跳过先锋，命主力会战', false, roundOrder));
      if (war.status === 'active') {
        actions.appendChild(warButton(war.id, 'retreat', '主动撤退', true));
        const hint = document.createElement('small');
        hint.className = 'war-retreat-hint';
        hint.textContent = `撤退视为战败，对方可用 ${war.retreat_budget} 分提出和约。`;
        actions.appendChild(hint);
      }
      if (war.peace_offer?.recipient_side === war.player_side) body.appendChild(warPeaceOffer(war));
      else if (war.can_negotiate) body.appendChild(warPeaceForm(war, system.terms || {}));
    } else if (war.status !== 'ended' && war.kind === 'race') {
      const hint = document.createElement('p'); hint.className = 'muted'; hint.textContent = '旧族战由本界族议处理，请在山河战局中核对原案条款。'; body.appendChild(hint);
    } else if (war.status !== 'ended' && war.player_side) {
      const hint = document.createElement('p'); hint.className = 'muted';
      hint.textContent = war.action_blocked ? '当前事件或人物状态限制战争操作，恢复后可继续处理。'
        : war.awaiting_command ? '你已取得话语权，下一次外交行动将核对并移交指挥权。当前可亲自参战。'
        : '本场战争由势力指挥。你可以在交战时亲自参战。';
      body.appendChild(hint);
    }
    if (actions.children.length) body.appendChild(actions);
    if (war.logs?.length) {
      const logs = document.createElement('details'); logs.className = 'war-logs'; logs.open = war.status !== 'ended';
      const logSummary = document.createElement('summary'); logSummary.textContent = `战报 ${war.logs.length} 条`;
      logs.appendChild(logSummary);
      [...war.logs].reverse().forEach(log => { const line = document.createElement('small'); line.textContent = `${timelineText(log.age)} · ${log.title}：${log.text}`; logs.appendChild(line); });
      body.appendChild(logs);
    }
    card.append(summary, body); list.appendChild(card);
  });

  function warButton(warId, action, label, danger = false, options = {}) {
    const button = document.createElement('button'); button.type = 'button'; button.textContent = label;
    if (danger) button.className = 'danger';
    button.onclick = () => sendWar('war-action', {war_id:warId, action, ...options});
    return button;
  }

  function warAllyForm(war) {
    const form = document.createElement('form'); form.className = 'war-ally-form';
    const select = document.createElement('select');
    (war.callable_allies || []).forEach(ally => {
      const option = document.createElement('option'); option.value = ally.id;
      option.textContent = `邀请 ${ally.name || ally.id}（成功率约 ${number(ally.chance_percent)}%）`;
      select.appendChild(option);
    });
    const button = document.createElement('button'); button.type = 'submit'; button.textContent = '发送参战邀请';
    form.append(select, button);
    form.onsubmit = event => { event.preventDefault(); sendWar('war-action', {war_id:war.id, action:'call_allies', ally_id:select.value}); };
    return form;
  }

  function warPeaceForm(war, terms) {
    const form = document.createElement('form'); form.className = 'war-peace-form';
    if (war.white_peace_only) {
      const peace = document.createElement('button');
      peace.type = 'submit';
      peace.textContent = war.no_peace_partner ? '签约一方已灭亡，签订无条件和平' : war.status === 'active' ? '签订无条件和平' : '双方相持，签订白和';
      form.appendChild(peace);
      form.onsubmit = event => {
        event.preventDefault();
        sendWar('war-peace', {war_id:war.id, term:'white_peace'});
      };
      return form;
    }
    const heading = document.createElement('b'); heading.textContent = '提出和谈条件';
    const term = document.createElement('select');
    Object.entries(terms).forEach(([id, def]) => {
      if (war.kind !== 'sect' && ['dissolve', 'annex', 'economic_rights','remove_influence','destroy_outpost'].includes(id)) return;
      term.add(new Option(def.name, id));
    });
    const targetPower = document.createElement('select'); targetPower.className = 'conditional-power';
    const enemySide = war.player_side === 'attacker' ? 'defender' : 'attacker';
    const opponents = war.coalitions[enemySide].filter(power =>
      !war.demand_ratios || Object.prototype.hasOwnProperty.call(war.demand_ratios, power.id));
    const ownName = war[war.player_side + '_name'];
    opponents.forEach(power => targetPower.add(new Option(
      `和谈对象：${power.name}${power.role === 'leader' ? '' : '（盟友）'}`, power.id)));
    const quote = document.createElement('small');
    quote.className = 'war-peace-quote';
    quote.setAttribute('aria-live', 'polite');
    const opponent = () => opponents.find(power => power.id === targetPower.value);
    const cost = id => opponent().role === 'leader' ? terms[id].cost : terms[id].ally_cost;
    const concessionWarning = () => {
      if (term.value === 'dissolve') return `让步将解散本方的${ownName}，由${opponent().name}接收相关资产。`;
      if (term.value === 'annex') return `让步将使本方的${ownName}并入${opponent().name}，原势力不再独立。`;
      return '';
    };
    const target = document.createElement('select'); target.className = 'conditional-target';
    const ownTarget = document.createElement('select');
    ownTarget.className = 'conditional-concession-target';
    ownTarget.setAttribute('aria-label', '让步求和时处死的本方修士');
    ownTarget.add(new Option('让步求和须先选择本方修士', ''));
    (war.roster?.[war.player_side] || [])
      .filter(npc => npc.can_execute && npc.owner_id === war[war.player_side + '_id'])
      .forEach(npc => ownTarget.add(new Option(`让步处死本方 ${npc.name}（${npc.realm_name}）`, npc.id)));
    const fillTargets = () => {
      target.innerHTML = '';
      if(['remove_influence','destroy_outpost'].includes(term.value)){
        (war.territory_targets?.[targetPower.value]||[]).filter(r=>term.value!=='destroy_outpost'||r.outpost).forEach(r=>{const option=document.createElement('option');option.value=r.id;option.textContent=`${r.name}${r.headquarters ? (term.value === 'remove_influence' ? '（驻地，将强制迁移）' : '（驻地，仅捣毁据点）') : ''}`;target.append(option);});return;
      }
      (war.roster?.[enemySide] || []).filter(npc => npc.can_execute && npc.owner_id === targetPower.value).forEach(npc => { const option = document.createElement('option'); option.value = npc.id; option.textContent = `索赔处死敌方 ${npc.name}`; target.appendChild(option); });
    };
    const third = document.createElement('select'); third.className = 'conditional-third';
    (war.third_parties || []).forEach(power => { const option = document.createElement('option'); option.value = power.id; option.textContent = `第三方：${power.name}`; third.appendChild(option); });
    const thirdStatus = document.createElement('select'); thirdStatus.className = 'conditional-third';
    Object.entries(game?.governance?.diplomacy_statuses || {}).filter(([id]) => id !== 'war').forEach(([id, name]) => { const option = document.createElement('option'); option.value = id; option.textContent = `改为${name}`; thirdStatus.appendChild(option); });
    const demand = document.createElement('button'); demand.type = 'submit'; demand.textContent = '以战果提出条件';
    const concede = document.createElement('button'); concede.type = 'button'; concede.textContent = '出卖本方利益求和'; concede.className = 'danger';
    const sync = () => {
      const territorial = ['remove_influence','destroy_outpost'].includes(term.value);
      target.classList.toggle('hidden', term.value !== 'execute' && !territorial);
      ownTarget.classList.toggle('hidden', term.value !== 'execute');
      third.classList.toggle('hidden', term.value !== 'change_relation');
      thirdStatus.classList.toggle('hidden', term.value !== 'change_relation');
      const missingThird = term.value === 'change_relation' && !third.value;
      for (const option of term.options) {
        const id = option.value, def = terms[id];
        const name = id === 'annex' ? '合并势力' : id === 'dissolve' ? '解散势力' : def.name;
        const ratio = def.power_ratio ? `，总战力比至少 ${def.power_ratio}` : '';
        option.textContent = def.cost ? `${name}（索赔需 ${cost(id)} 分${ratio}）` : name;
      }
      const required = cost(term.value);
      const insufficient = required > 0 && war.display_score < required;
      const reason = required > 100 ? '，超过战分上限 100' : insufficient ? '，本方战分不足' : '';
      const threshold = terms[term.value].power_ratio;
      const weakDemand = threshold && war.demand_ratios?.[targetPower.value] < threshold;
      const weakConcession = threshold && war.concession_ratio < threshold;
      const warning = (weakDemand ? '本方战力比不足，无法索赔。' : '')
        + (weakConcession ? '对方战力比不足，无法接受此项让步。' : concessionWarning());
      const party = war.third_parties?.find(p => p.id === third.value);
      let direction = '';
      if (term.value === 'change_relation' && thirdStatus.value === 'vassal' && party?.family_overlord) {
        const ownClan = war.family_id === war[war.player_side + '_id'];
        if (ownClan || war.family_id === opponent().id) {
          const clan = ownClan ? ownName : opponent().name;
          const [subject, lord] = party.family_overlord === war.family_id ? [party.name, clan] : [clan, party.name];
          direction = `${ownClan ? '让步' : '索赔'}后，${subject}将依附${lord}。`;
        }
      }
      quote.textContent = required ? `向${opponent().name}索赔需 ${required} 分${reason}。${warning}${direction}` : '';
      quote.hidden = !required;
      quote.classList.toggle('danger', Boolean(warning));
      demand.disabled = insufficient || weakDemand || ((term.value === 'execute' || territorial) && !target.value) || missingThird;
      concede.disabled = weakConcession || territorial || missingThird || (term.value === 'execute' && !ownTarget.value);
    };
    third.onchange = thirdStatus.onchange = ownTarget.onchange = sync;
    targetPower.onchange = term.onchange = () => { ownTarget.value = ''; fillTargets(); sync(); };
    fillTargets(); sync();
    form.append(heading, term, targetPower, target, third, thirdStatus, quote, demand, ownTarget, concede);
    const payload = forceConcede => ({war_id:war.id, term:term.value, target_power_id:targetPower.value || '', target_id:target.value || '', third_party_id:third.value || '', third_status:thirdStatus.value || 'neutral', concede:forceConcede});
    form.onsubmit = event => { event.preventDefault(); if (!demand.disabled) sendWar('war-peace', payload(false)); };
    concede.onclick = () => {
      const execute = term.value === 'execute';
      if (execute && (!ownTarget.value || !window.confirm(`确认以「${ownTarget.selectedOptions[0].textContent}」为条件求和？签约后无法撤销。`))) return;
      const warning = concessionWarning();
      if (warning && !window.confirm(`${warning}签约后无法撤销，确认让步求和？`)) return;
      sendWar('war-peace', {...payload(true), target_id:execute ? ownTarget.value : ''});
    };
    return form;
  }

  function warPeaceOffer(war) {
    const offer = document.createElement('section'); offer.className = 'war-peace-offer';
    const heading = document.createElement('b'); heading.textContent = `敌方和约要求（可用 ${war.peace_offer.budget} / 已用 ${war.peace_offer.total_cost} 战争分数）`; offer.appendChild(heading);
    (war.peace_offer.demands || []).forEach(row => {
      const line = document.createElement('span');
      const description = ['annex', 'dissolve', 'vassal'].includes(row.term)
        ? row.label
        : `${row.label}：${row.target_power_name}${row.target_name ? ` · ${row.target_name}` : ''}`;
      line.textContent = `${description}（${row.cost}）`;
      offer.appendChild(line);
    });
    const revision = war.peace_offer.revision || 0;
    if (revision) heading.prepend('和约已更新，请重新核对。');
    offer.appendChild(warButton(war.id, 'accept_ai_peace', '接受战败和约', true, {offer_revision:revision}));
    return offer;
  }
}

function namedCreationForm(title, placeholder, buttonLabel, onSubmit) {
  const form = document.createElement('form'); form.className = 'governance-form';
  const heading = document.createElement('b'); heading.textContent = title;
  const input = document.createElement('input'); input.maxLength = 18; input.placeholder = placeholder;
  const button = document.createElement('button'); button.type = 'submit'; button.textContent = buttonLabel;
  form.append(heading, input, button);
  form.onsubmit = event => { event.preventDefault(); if (input.value.trim()) onSubmit(input.value.trim()); };
  return form;
}

function diplomacyForm(targets, endpoint, title, excluded=[]) {
  const form = document.createElement('form'); form.className = 'governance-form diplomacy-form';
  const heading = document.createElement('b'); heading.textContent = title;
  const target = document.createElement('select');
  targets.forEach(entry => {
    const option = document.createElement('option'); option.value = entry.target_id || entry.id;
    option.textContent = `${entry.target_name || entry.name}（现为${entry.status_name || '中立'}）`; target.appendChild(option);
  });
  const status = document.createElement('select');
  Object.entries(game?.governance?.diplomacy_statuses || {}).forEach(([value, label]) => {
    if(excluded.includes(value))return;
    const option = document.createElement('option'); option.value = value; option.textContent = label; status.appendChild(option);
  });
  const button = document.createElement('button'); button.type = 'submit'; button.textContent = '提交表决';
  form.append(heading, target, status, button);
  form.onsubmit = event => {
    event.preventDefault(); mutate(endpoint, {target_id:target.value, status:status.value});
  };
  return form;
}

function vassalTransferForm(kind, targetId, targetName, candidates) {
  const form = document.createElement('form'); form.className = 'governance-form';
  const heading = document.createElement('b'); heading.textContent = `从${targetName}调遣外援`;
  const select = document.createElement('select');
  candidates.forEach(npc => {
    const option = document.createElement('option'); option.value = npc.id;
    option.textContent = `${npc.name} · ${npc.realm_name}`; select.appendChild(option);
  });
  const button = document.createElement('button'); button.type = 'submit'; button.textContent = '执行调动';
  form.append(heading, select, button);
  form.onsubmit = event => { event.preventDefault(); mutate(`/api/games/${game.id}/vassal-transfer`, {kind, target_id:targetId, npc_id:select.value}); };
  return form;
}

function renderFamily(family, governance) {
  UtilityPanels.schedule('family', game?.spatial?.scene?.society ? null : () => paintFamily(family, governance));
}

function paintFamily(family, governance) {
  const content = $('#family-content'); content.innerHTML = '';
  $('#family-status').textContent = family?.exists
    ? (family.extinct ? '传承已绝' : family.same_world ? `${family.living_count} 人在册` : '身处其他界面')
    : '尚未立族';
  $('#family-title').textContent = family?.exists ? family.name : '修仙家族';
  $('#family-description').textContent = family?.exists
    ? family.description
    : '与道侣缠绵可能孕育后代；双方境界越高概率越低，化神起无法自然孕育。拥有踏入仙途的后代后方可立族。';

  window.FamilyPanel?.render(content, family, payload => mutate(`/api/games/${game.id}/family-action`, payload));
  window.renderOrganizationBusiness?.(content, 'family', family, game, payload => mutate(`/api/games/${game.id}/fleet-action`, payload));
  window.InstitutionGovernance?.render(content,(game.fleet_network?.institutions||[]).filter(r=>r.kind==='family'),payload=>mutate(`/api/games/${game.id}/fleet-action`,payload));
  window.OrganizationDepot?.render(content, family?.depot, payload => mutate(`/api/games/${game.id}/fleet-action`, payload));
  window.OrganizationHeritage?.render(content, family?.heritage, payload => mutate(`/api/games/${game.id}/fleet-action`, payload));
  if ((!family?.exists || family?.extinct) && family?.can_found) {
    content.appendChild(namedCreationForm('建立修仙家族', '家族名号', '开枝立族', name => mutate(`/api/games/${game.id}/create-family`, {name})));
  }
  const bounty = document.createElement('div'); bounty.className = 'family-list';
  bounty.innerHTML = '<h3>势力通缉令</h3>';
  if (!governance?.can_issue_bounty) {
    bounty.innerHTML += '<p class="empty">取得种族、宗门或家族任一方的话语权后即可颁令。</p>';
  } else if (governance.bounty_candidates?.length) {
    const form = document.createElement('form'); form.className = 'governance-form';
    const authority = document.createElement('select');
    (governance.bounty_authorities || []).forEach(entry => {
      const option = document.createElement('option'); option.value = entry.id;
      option.textContent = `以${entry.name}名义`; authority.appendChild(option);
    });
    const select = document.createElement('select');
    governance.bounty_candidates.forEach(npc => {
      const option = document.createElement('option'); option.value = npc.id;
      option.textContent = `${npc.name} · ${npc.realm_name} · ${npc.source}`; select.appendChild(option);
    });
    const button = document.createElement('button'); button.type = 'submit'; button.textContent = '颁布通缉';
    form.append(authority, select, button); form.onsubmit = event => { event.preventDefault(); mutate(`/api/games/${game.id}/issue-bounty`, {npc_id:select.value, authority:authority.value}); };
    bounty.appendChild(form);
  }
  (governance?.bounties || []).forEach(order => {
    const row = document.createElement('div'); row.className = 'family-row';
    row.innerHTML = htmlText`<b>${order.name}</b><small>${order.issuer_name || '麾下势力'} · ${order.status === 'active' ? `追缉中 · 已追索 ${order.attempts} 次` : order.status === 'completed' ? '已伏诛' : order.status === 'suspended' ? '权限中断，暂停追缉' : '已结案'}</small>`;
    bounty.appendChild(row);
  });
  content.appendChild(bounty);
}

function renderWorldNpcs(npcs) {
  UtilityPanels.schedule('world-npc', () => paintWorldNpcs(npcs));
}

function paintWorldNpcs(npcs) {
  const list = $('#world-npc-list'); list.innerHTML = '';
  npcs.forEach(npc => {
    const row = document.createElement('div'); row.className = `world-npc-row${npc.perceived_alive ? '' : ' absent'}`;
    const info = document.createElement('div');
    const name = document.createElement('b'); name.textContent = [npc.name,npc.title].filter(Boolean).join(' · ');
    const detail = document.createElement('small');
    detail.textContent = npc.perceived_alive ? [npc.realm_name, cultivationIdentity(npc), npc.attitude].filter(Boolean).join(' · ') : npc.status;
    const controls = document.createElement('div'); controls.className = 'world-npc-controls';
    const status = document.createElement('span'); status.textContent = npc.status; controls.appendChild(status);
    if (npc.in_party || npc.can_invite_party) {
      const button = document.createElement('button'); button.className = 'party-action';
      button.textContent = npc.in_party ? '离队' : '邀请同行';
      button.onclick = () => mutate(`/api/games/${game.id}/party`, {npc_id:npc.id, action:npc.in_party ? 'leave' : 'invite'});
      controls.appendChild(button);
    }
    if (npc.can_propose_companion) {
      const button = document.createElement('button'); button.className = 'companion-action'; button.textContent = '结为道侣';
      button.onclick = () => mutate(`/api/games/${game.id}/dao-companion`, {npc_id:npc.id, action:'propose'});
      controls.appendChild(button);
    }
    if (npc.can_befriend) {
      const button = document.createElement('button'); button.className = 'friend-action'; button.textContent = '结为道友';
      button.onclick = () => mutate(`/api/games/${game.id}/dao-friend`, {npc_id:npc.id, action:'befriend'});
      controls.appendChild(button);
    }
    if (npc.can_invite_guest) {
      const button = document.createElement('button'); button.className = 'relationship-action'; button.textContent = '邀请客卿';
      button.onclick = () => mutate(`/api/games/${game.id}/intrigue-guest`, {kind:'sect', action:'invite', npc_id:npc.id});
      controls.appendChild(button);
    }
    if (npc.can_recruit_concubine) {
      const button = document.createElement('button'); button.className = 'companion-action'; button.textContent = '纳为侍妾';
      button.onclick = () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:npc.id, action:'recruit'});
      controls.appendChild(button);
    }
    info.append(name, detail); window.NpcArt?.avatar(info,npc); row.append(info, controls); list.appendChild(row);
  });
}

function renderSpiritRanking(ranking) {
  const card = $('#ranking-card'); card.classList.toggle('hidden', !ranking?.available);
  document.querySelector("[data-panel-target='ranking']")?.classList.toggle('hidden', !ranking?.available);
  if (!ranking?.available) { $('#ranking-list').innerHTML = ''; return; }
  UtilityPanels.schedule('ranking', () => paintSpiritRanking(ranking));
}

function paintSpiritRanking(ranking) {
  const list = $('#ranking-list'); list.innerHTML = '';
  $('#ranking-title').textContent = ranking.title || '上界天榜前二十';
  $('#ranking-player-status').textContent = ranking.on_board ? `你当前位列第 ${ranking.player_rank}` : `你当前未入前二十（总排名 ${ranking.player_rank}）`;
  ranking.entries.forEach(entry => {
    const row = document.createElement('div'); row.className = `ranking-row${entry.is_player ? ' self' : ''}`;
    row.innerHTML = htmlText`<i>${String(entry.rank).padStart(2, '0')}</i><span><b>${entry.name}${entry.is_player ? '（你）' : ''}</b><small>${entry.title || `${ranking.world_name || '上界'}强者`} · ${entry.race_name} · 战力 ${number(entry.combat_power)}</small></span><strong>${entry.realm_name}</strong>`;
    if(!entry.is_player)window.NpcArt?.traits(row.querySelector('span'),entry);
    list.appendChild(row);
  });
}

function renderParty(party) {
  const list = $('#party-list'); list.innerHTML = '';
  if (!party.length) { list.innerHTML = '<p class="empty">当前独自行动，可邀请宗门或世界 NPC 同行。</p>'; return; }
  party.forEach(member => {
    const row = document.createElement('div'); row.className = 'party-row';
    const info = document.createElement('div'); info.className = 'party-member-info';
    info.innerHTML = htmlText`<b>${member.name}</b><small>${member.realm_name} · 战力 ${number(member.combat_power)}</small><small>关系：${member.attitude} · 好感 ${number(member.affinity || 0)}</small>`;
    window.NpcArt?.traits(info,member);
    const tools = document.createElement('div'); tools.className = 'party-tools';
    const interact = document.createElement('button'); interact.className = 'party-action'; interact.textContent = member.can_interact ? '交流心得' : '本期已交流';
    interact.dataset.available = member.can_interact ? '1' : '0';
    interact.onclick = () => mutate(`/api/games/${game.id}/party`, {npc_id:member.id, action:'interact'});
    tools.appendChild(interact);
    if (member.can_cross_spirit || member.selected_for_crossing) {
      const crossing = document.createElement('button'); crossing.className = 'party-action';
      crossing.textContent = member.selected_for_crossing ? '取消飞升同行' : '约定同行飞升';
      crossing.dataset.available = '1';
      crossing.onclick = () => mutate(`/api/games/${game.id}/party`, {npc_id:member.id, action:member.selected_for_crossing ? 'crossing_remove' : 'crossing_add'});
      tools.appendChild(crossing);
    }
    const leave = document.createElement('button'); leave.className = 'party-action'; leave.textContent = '离队'; leave.dataset.available = '1';
    leave.onclick = () => mutate(`/api/games/${game.id}/party`, {npc_id:member.id, action:'leave'});
    tools.appendChild(leave); tools.appendChild(violenceButton("party", member, "突然袭击")); row.append(info, tools); list.appendChild(row);
  });
}

function renderWanted(entries) {
  const list = $('#wanted-list'); list.innerHTML = '';
  if (!entries.length) { list.innerHTML = '<p class="empty">尚未被任何势力通缉。</p>'; return; }
  entries.forEach(entry => {
    const row = document.createElement('div'); row.className = 'wanted-row';
    row.innerHTML = htmlText`<b>${entry.display_name || entry.name}</b><small>敌对值 ${number(entry.hostility)} · 每次时间流逝均可能遭遇追杀</small>`;
    list.appendChild(row);
  });
}

function renderPrison(prison) {
  const card = $('#prison-card'); card.classList.toggle('hidden', !prison);
  $('#action-card').classList.toggle('hidden', !!prison);
  if (!prison) return;
  $('#prison-title').textContent = `${prison.name}大牢`;
  const liveHostility = prison.hostility ?? game?.player?.hostility?.[prison.key] ?? 0;
  const cultivationRisk = game?.player?.realm_index >= 9 ? '真仙及以上不会跌落境界' : '服刑可能导致修为倒退';
  const factionPrison = prison.facility === 'faction_prison';
  $('#prison-description').textContent = factionPrison
    ? `你被实际收押在该势力的监狱，尚余刑期 ${prison.remaining_years} 年。可服刑、静待或在禁制下受限修炼；V1 不开放越狱。`
    : `尚余刑期 ${prison.remaining_years} 年，当前敌对值 ${number(liveHostility)}。每次服刑都会降低敌意；${cultivationRisk}，越狱失败则会加重敌对值。`;
  $('#prison-wait').classList.toggle('hidden', !factionPrison); $('#prison-cultivate').classList.toggle('hidden', !factionPrison); $('#prison-escape').classList.toggle('hidden', factionPrison);
}

$('#prison-endure').onclick = () => mutate(`/api/games/${game.id}/prison-action`, {action:'endure'});
$('#prison-wait').onclick = () => mutate(`/api/games/${game.id}/prison-action`, {action:'wait'});
$('#prison-cultivate').onclick = () => mutate(`/api/games/${game.id}/prison-action`, {action:'cultivate'});
$('#prison-escape').onclick = () => mutate(`/api/games/${game.id}/prison-action`, {action:'escape'});

function renderRaceSystem(system) {
  const card = $('#race-card'); card.classList.toggle('hidden', !system?.available);
  document.querySelector("[data-panel-target='race']")?.classList.toggle('hidden', !system?.available);
  if (!system?.available) return;
  UtilityPanels.schedule('race', () => paintRaceSystem(system));
}

function paintRaceSystem(system) {
  $('#race-world-label').textContent = `${system.world_name || '上界'}族群`;
  $('#race-description').textContent = system.has_diplomatic_voice
    ? `你在${system.player_race_name}议中有一席。选本族可召集诸宗会商，选别族可议两族盟约。`
    : `你当前属于${system.player_race_name}。族群外交会影响遭遇、截杀与盟友因果；大乘后可取得一人一票的议席。`;
  const races = $('#race-list'); races.innerHTML = '';
  const raceEntries = Object.values(system.races);
  let initialChip = null;
  const showRace = race => {
    const detail = $('#race-detail'); detail.innerHTML = '';
    const heading = document.createElement('div'); heading.className = 'race-detail-heading';
    heading.innerHTML = htmlText`<b>${race.name}</b><span>${race.description || ''}</span>`;
    const relations = document.createElement('div'); relations.className = 'race-relations';
    (race.relations || []).forEach(relation => {
      const row = document.createElement('div'); row.className = `race-relation ${relation.status}`;
      row.innerHTML = htmlText`<b>${relation.race_name}</b><span>${relation.status_name} · 好感 ${number(relation.affinity)}</span>`;
      relations.appendChild(row);
    });
    const factions = document.createElement('div'); factions.className = 'race-factions';
    factions.innerHTML = '<h3>支持该族的宗门</h3>';
    (race.supported_factions || []).forEach(faction => {
      const row = document.createElement('p');
      const elders = (faction.elders || []).join('、');
      const detail = elders ? `长老 · ${elders}` : faction.active ? '长老之位暂缺' : '门人鲜少在外行走';
      const seats = race.council?.expires > game.player.age && (!faction.kind || faction.kind === 'sect')
        ? ` · 余${faction.places}荐额` : '';
      row.innerHTML = htmlText`<b>${faction.name}</b><span>${detail}${seats}${faction.grievance ? ' · 分席有隙' : ''}</span>`;
      factions.appendChild(row);
    });
    const events = document.createElement('div'); events.className = 'race-events';
    events.innerHTML = '<h3>族群大事</h3>';
    if (!(race.recent_events || []).length) events.innerHTML += '<p class="empty">尚无载入史册的宣战、结盟、停战、依附或断盟。</p>';
    (race.recent_events || []).forEach(event => {
      const row = document.createElement('p'); row.innerHTML = htmlText`<b>${timelineText(event.age)}</b><span>${event.summary}</span>`; events.appendChild(row);
    });
    detail.append(heading, factions);
    RaceCouncil.meeting(detail, system, race, game, payload => mutate(`/api/games/${game.id}/race-council`, payload));
    detail.append(relations, events);
    if (system.has_diplomatic_voice && race.id !== system.player_race) {
      const ownRelation = (race.relations || []).find(entry => entry.race === system.player_race) || {status_name:'中立'};
      detail.appendChild(diplomacyForm(
        [{target_id:race.id, target_name:race.name, status_name:ownRelation.status_name}],
        `/api/games/${game.id}/race-diplomacy`, `发起${system.player_race_name}大乘议会`,system.strategic_available?[]:['war']
      ));
      const transfer = (system.vassal_transfers || []).find(entry => entry.target_id === race.id);
      if (transfer) detail.appendChild(vassalTransferForm('race', transfer.target_id, transfer.target_name, transfer.candidates));
    }
  };
  raceEntries.forEach(race => {
    const chip = document.createElement('button'); chip.type = 'button'; chip.className = `race-chip${race.id === system.player_race ? ' current' : ''}`;
    chip.textContent = race.name; chip.title = race.description || '';
    chip.onclick = () => { races.querySelectorAll('.race-chip').forEach(node => node.classList.remove('selected')); chip.classList.add('selected'); showRace(race); };
    if (race.id === system.player_race) initialChip = chip;
    races.appendChild(chip);
  });
  const initial = raceEntries.find(race => race.id === system.player_race) || raceEntries[0];
  if (initial) { (initialChip || races.firstElementChild)?.classList.add('selected'); showRace(initial); }
  const list = $('#race-alliance-list'); list.innerHTML = '';
  system.alliances.forEach(alliance => {
    const row = document.createElement('div'); row.className = 'race-alliance';
    const namesById = Object.fromEntries(raceEntries.map(race => [race.id, race.name]));
    const names = alliance.members.map(id => namesById[id] || id).join('、');
    const relationText = alliance.status === 'vassal' ? '处于依附关系' : '处于结盟状态';
    row.innerHTML = htmlText`<b>${alliance.name}</b><span>${names}${relationText}；主动击杀友好族群成员会使因果大幅增加。</span>`;
    list.appendChild(row);
  });
}

function renderWorldRoute(route) {
  UtilityPanels.schedule('world-route', () => paintWorldRoute(route));
}

function paintWorldRoute(route) {
  if (!route) return;
  $('#world-route-title').textContent = `${route.name} · ${route.path_name}`;
  $('#world-route-status').textContent = `当前：${route.current_world_name}`;
  $('#world-route-description').textContent = route.lineage_race_name === route.allegiance_race_name
    ? `血缘与势力归属均为${route.lineage_race_name}。未开放的界面仅展示架构，不会提前触发内容。`
    : `血缘仍为${route.lineage_race_name}，当前政治与宗门势力归属为${route.allegiance_race_name}。`;
  const list = $('#world-route-stages'); list.innerHTML = '';
  (route.stages || []).forEach((stage, index) => {
    const row = document.createElement('div');
    row.className = `world-route-stage${stage.current ? ' current' : ''}${stage.enabled ? '' : ' future'}${stage.kind === 'system' ? ' system' : ''}`;
    row.innerHTML = htmlText`<i>${index + 1}</i><span><b>${stage.label}</b><small>${stage.current ? '当前所在界面' : stage.enabled ? '界面已启用' : stage.kind === 'system' ? '未来跨界系统框架' : '未来独立界面'}${stage.description ? ` · ${stage.description}` : ''}</small></span>`;
    list.appendChild(row);
  });
}

function bloodlineDetail(name, description, style = '') {
  const details = document.createElement('details'); details.className = `bloodline-detail ${style}`;
  const summary = document.createElement('summary'); summary.textContent = name;
  const text = document.createElement('p'); text.textContent = description || '此词条暂无额外数值效果。';
  details.append(summary, text); return details;
}

function renderMonsterBloodline(system) {
  const panel = $('#bloodline-card');
  const dock = document.querySelector('[data-panel-target="bloodline"]');
  const visible = !!system.visible;
  panel.classList.toggle('hidden', !visible);
  dock?.classList.toggle('hidden', !visible);
  dock?.classList.toggle('dlc-active', !!system.available);
  if (!visible) { window.UtilityPanels?.close('bloodline'); return; }
  const current = $('#bloodline-current');
  const marks = $('#bloodline-marks');
  const history = $('#bloodline-history');
  const candidates = $('#bloodline-candidates');
  [current, marks, history, candidates].forEach(node => { node.innerHTML = ''; });
  if (!system.available) {
    const generalTraits = system.general_traits || [];
    $('#bloodline-summary').textContent = `本体通用特质 · ${generalTraits.length} / ${system.general_trait_pool_size || 16}`;
    $('#bloodline-note').textContent = system.reason || '血脉内容当前不可用。';
    $('#bloodline-evolution-section').classList.add('hidden');
    const heading = document.createElement('div'); heading.className = 'bloodline-identity';
    heading.innerHTML = '<span><b>凡妖蜕性</b><small>仅在血脉 DLC 未启用时生效；每次成功突破大境界随机获得一项未拥有特质。</small></span>';
    current.appendChild(heading);
    const traitList = document.createElement('div'); traitList.className = 'bloodline-traits';
    generalTraits.forEach(trait => {
      traitList.appendChild(bloodlineDetail(trait.name, trait.description, 'general'));
    });
    if (!generalTraits.length) {
      const empty = document.createElement('p'); empty.className = 'empty';
      empty.textContent = '尚未取得通用特质；下一次成功突破大境界时获得。'; traitList.appendChild(empty);
    }
    current.appendChild(traitList);
    return;
  }
  $('#bloodline-evolution-section').classList.toggle('hidden', !system.awaiting_evolution);
  const pool = system.species_trait_pool || {acquired:0, total:0};
  $('#bloodline-summary').textContent = `${system.species.name} · ${system.current.name} · 族血 ${pool.acquired}/${pool.total}`;
  $('#bloodline-note').textContent = '每次成功突破大境界，从本源族群血脉库随机觉醒一项未拥有特质；血脉是永久本体，当前节点六维直接替代上一节点。';

  const heading = document.createElement('div'); heading.className = 'bloodline-identity';
  const identity = document.createElement('span');
  const title = document.createElement('b'); title.textContent = system.current.name;
  const detail = document.createElement('small'); detail.textContent = `本源：${system.species.name} · ${system.current.description}`;
  identity.append(title, detail); heading.appendChild(identity); current.appendChild(heading);
  const statNames = {might:'威能', guard:'防护', mobility:'身法', sense:'神识', sustain:'续航', breach:'破法'};
  const stats = document.createElement('div'); stats.className = 'bloodline-profile';
  Object.entries(system.current.profile || {}).forEach(([id, value]) => {
    const item = document.createElement('span');
    const name = document.createElement('small'); name.textContent = statNames[id] || id;
    const amount = document.createElement('b'); amount.textContent = `×${Number(value).toFixed(2)}`;
    item.append(name, amount); stats.appendChild(item);
  });
  current.appendChild(stats);
  const currentTraits = document.createElement('div'); currentTraits.className = 'bloodline-traits';
  (system.current.traits || []).forEach(trait => {
    currentTraits.appendChild(bloodlineDetail(trait.name, trait.description));
  });
  (system.current.abilities || []).forEach(ability => {
    const chip = document.createElement('span'); chip.className = 'ability'; chip.textContent = ability; currentTraits.appendChild(chip);
  });
  current.appendChild(currentTraits);

  const markRows = [
    ...(system.adaptations || []).map(row => ({...row, kind:'适应'})),
    ...(system.imprints || []).map(row => ({...row, kind:'血脉'})),
    ...(system.acquired_traits || []).map(row => ({...row, kind:'觉醒'})),
    ...(system.general_traits || []).map(row => ({...row, kind:'冻结通用'})),
  ];
  markRows.forEach(mark => {
    marks.appendChild(bloodlineDetail(`${mark.kind} · ${mark.name}`, mark.description, mark.kind === '血脉' ? 'imprint' : mark.kind === '冻结通用' ? 'general frozen' : ''));
  });
  if (!markRows.length) { const empty = document.createElement('p'); empty.className = 'empty'; empty.textContent = '尚未获得适应印记或特殊血脉印记。'; marks.appendChild(empty); }
  (system.history || []).forEach((node, index) => {
    if (index) { const arrow = document.createElement('i'); arrow.textContent = '→'; history.appendChild(arrow); }
    const item = document.createElement('span'); item.textContent = node.name; history.appendChild(item);
  });

  const lineageSection = $('#custom-lineage-section');
  const lineageBox = $('#custom-lineage'); lineageBox.innerHTML = '';
  const lineage = system.custom_lineage;
  const editor = system.custom_lineage_editor;
  lineageSection.classList.toggle('hidden', !lineage && !editor && !system.custom_lineage_retroactive_available);
  if (lineage) {
    const summary = document.createElement('div'); summary.className = 'custom-lineage-summary';
    const identity = document.createElement('b'); identity.textContent = `${lineage.name} · ${lineage.stage_name}`;
    const meta = document.createElement('small'); meta.textContent = `祖血编号 ${lineage.id} · 已用功业点 ${lineage.spent_points} · 规则 ${lineage.rules?.length || 0} 条`;
    summary.append(identity, meta);
    (lineage.rules || []).forEach((rule, index) => {
      const row = document.createElement('p'); row.textContent = `${index + 1}. ${rule.description}（${rule.cost}点）`; summary.appendChild(row);
    });
    lineageBox.appendChild(summary);
  }
  if (system.custom_lineage_retroactive_available && !editor) {
    const notice = document.createElement('div'); notice.className = 'custom-lineage-retroactive';
    const text = document.createElement('span'); text.textContent = '检测到V3自立血脉存档，可按当前可重建的进化、渡劫和事件记录补刻祖血。';
    const button = document.createElement('button'); button.textContent = '补刻祖血';
    button.onclick = () => mutate(`/api/games/${game.id}/custom-lineage-prepare`, {evolution_id:'__retroactive__'});
    notice.append(text, button); lineageBox.appendChild(notice);
  }
  if (editor) {
    const form = document.createElement('form'); form.className = 'custom-lineage-editor';
    const deedTitle = document.createElement('b'); deedTitle.textContent = `${editor.stage_name} · 功业点 ${editor.deeds.total} · 规则槽 ${editor.slots}`;
    const deedList = document.createElement('div'); deedList.className = 'custom-lineage-deeds';
    editor.deeds.breakdown.forEach(deed => {
      const chip = document.createElement('span'); chip.textContent = `${deed.source}·${deed.name} +${deed.points}`; chip.title = deed.detail; deedList.appendChild(chip);
    });
    const nameLabel = document.createElement('label'); nameLabel.textContent = '祖血名称';
    const nameInput = document.createElement('input'); nameInput.maxLength = 16; nameInput.required = true;
    nameInput.value = editor.existing?.name || ''; nameInput.placeholder = '2—16字，与内部编号独立';
    nameInput.disabled = !!editor.existing; nameLabel.appendChild(nameInput);
    const rulesBox = document.createElement('div'); rulesBox.className = 'custom-lineage-rules';
    const total = document.createElement('strong'); total.className = 'custom-lineage-total';
    const invalidReason = document.createElement('small'); invalidReason.className = 'custom-lineage-invalid';
    const components = editor.components;
    const byId = key => Object.fromEntries((components[key] || []).map(row => [row.id, row]));
    const indexes = {phases:byId('phases'), schedules:byId('schedules'), conditions:byId('conditions'), targets:byId('targets'), effects:byId('effects')};
    const valuePools = editor.values || {};
    const selectedRules = (editor.existing?.rules || []).map(rule => ({...rule}));
    let submitButton = null;
    let addButton = null;
    const optionSelect = (rows, value, field, locked) => {
      const select = document.createElement('select'); select.dataset.field = field;
      rows.forEach(entry => { const option = document.createElement('option'); option.value = entry.id ?? entry.value; option.textContent = entry.name || entry.label; select.appendChild(option); });
      if (value != null) select.value = String(value); select.disabled = locked; return select;
    };
    const describeRule = rule => {
      const phase = indexes.phases[rule.phase];
      const schedule = indexes.schedules[rule.schedule];
      const condition = indexes.conditions[rule.condition];
      const effect = indexes.effects[rule.effect];
      const value = (valuePools[effect?.value_pool] || []).find(entry => String(entry.value) === String(rule.value));
      if (!phase || !schedule || !condition || !effect || !value) return '规则组件尚未完整选择。';
      const timing = phase.id === 'round_start' ? '开始时' : '结束时';
      const conditionText = condition.kind === 'always' ? '' : `若${condition.name}，`;
      const targetText = rule.target === 'player' ? '自身' : '敌方';
      const verb = effect.kind === 'restore_combat_state' ? '恢复' : rule.target === 'player' ? '提高' : '降低';
      return `${schedule.name}${timing}，${conditionText}${targetText}${effect.name}${verb}${value.label}。`;
    };
    const calculate = () => {
      let spent = 0;
      const reasons = [];
      [...rulesBox.children].forEach((row, index) => {
        const read = field => row.querySelector(`[data-field="${field}"]`)?.value;
        const rule = Object.fromEntries(['phase','schedule','condition','target','effect','value'].map(field => [field, read(field)]));
        const schedule = indexes.schedules[read('schedule')] || {};
        const condition = indexes.conditions[read('condition')] || {};
        const target = indexes.targets[read('target')] || {};
        const effect = indexes.effects[read('effect')] || {};
        const value = (valuePools[effect.value_pool] || []).find(entry => String(entry.value) === read('value')) || {};
        const cost = Math.max(editor.minimum_rule_cost, Number(schedule.cost||0)+Number(effect.cost||0)+Number(value.cost||0)+Number(target.cost||0)-Number(condition.discount||0));
        const rowReasons = [];
        if (!indexes.phases[rule.phase] || !schedule.id || !condition.id || !target.id || !effect.id || value.value == null) rowReasons.push('规则组件不完整');
        if (effect.id && !effect.phases?.includes(rule.phase)) rowReasons.push('该效果不能在所选时点触发');
        if (effect.id && !effect.targets?.includes(rule.target)) rowReasons.push('该效果不能作用于所选目标');
        row.querySelector('.rule-cost').textContent = `${cost}点`;
        row.querySelector('.rule-preview').textContent = describeRule(rule);
        row.querySelector('.rule-invalid').textContent = rowReasons.join('；');
        row.classList.toggle('invalid', rowReasons.length > 0);
        if (rowReasons.length) reasons.push(`第${index + 1}条：${rowReasons.join('、')}`);
        spent += cost;
      });
      const remaining = editor.deeds.total - spent;
      total.textContent = `当前费用 ${spent} 点 · 剩余血脉点数 ${remaining} / ${editor.deeds.total}`;
      total.classList.toggle('invalid', remaining < 0);
      if (remaining < 0) reasons.push(`血脉点数不足，还缺 ${-remaining} 点`);
      const cleanName = nameInput.value.trim();
      if (cleanName.length < 2 || cleanName.length > 16) reasons.push('祖血名称须为 2 至 16 个字符');
      if (!rulesBox.children.length) reasons.push('至少需要铭刻一条规则');
      invalidReason.textContent = reasons.length ? `不合法原因：${reasons.join('；')}` : '当前配置合法，可以确认铭刻。';
      invalidReason.classList.toggle('valid', reasons.length === 0);
      if (submitButton) submitButton.disabled = reasons.length > 0;
      if (addButton) addButton.disabled = rulesBox.children.length >= editor.slots;
    };
    const addRule = (rule = null, locked = false) => {
      if (rulesBox.children.length >= editor.slots) return;
      const row = document.createElement('div'); row.className = `custom-lineage-rule${locked ? ' frozen' : ''}`;
      const phase = optionSelect(components.phases, rule?.phase || 'round_start', 'phase', locked);
      const schedule = optionSelect(components.schedules, rule?.schedule || 'round_1', 'schedule', locked);
      const condition = optionSelect(components.conditions, rule?.condition || 'always', 'condition', locked);
      const target = optionSelect(components.targets, rule?.target || 'player', 'target', locked);
      const effect = optionSelect(components.effects, rule?.effect || 'might', 'effect', locked);
      const values = optionSelect(valuePools[indexes.effects[effect.value]?.value_pool] || [], rule?.value ?? 0.03, 'value', locked);
      const cost = document.createElement('span'); cost.className = 'rule-cost';
      const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = locked ? '已铭刻' : '移除'; remove.disabled = locked;
      const preview = document.createElement('p'); preview.className = 'rule-preview';
      const reason = document.createElement('small'); reason.className = 'rule-invalid';
      remove.onclick = () => { row.remove(); calculate(); };
      const refreshValues = () => {
        const prior = values.value; values.innerHTML = '';
        (valuePools[indexes.effects[effect.value]?.value_pool] || []).forEach(entry => { const option = document.createElement('option'); option.value = entry.value; option.textContent = entry.label; values.appendChild(option); });
        if ([...values.options].some(option => option.value === prior)) values.value = prior;
        calculate();
      };
      const refreshEffects = () => {
        const prior = effect.value; effect.innerHTML = '';
        components.effects.filter(entry => entry.phases.includes(phase.value) && entry.targets.includes(target.value)).forEach(entry => {
          const option = document.createElement('option'); option.value = entry.id; option.textContent = entry.name; effect.appendChild(option);
        });
        if ([...effect.options].some(option => option.value === prior)) effect.value = prior;
        refreshValues();
      };
      [schedule, condition, values].forEach(select => select.onchange = calculate);
      phase.onchange = refreshEffects; target.onchange = refreshEffects;
      effect.onchange = refreshValues;
      row.append(phase, schedule, condition, target, effect, values, cost, remove, preview, reason); rulesBox.appendChild(row); refreshEffects();
    };
    selectedRules.forEach(rule => addRule(rule, true));
    const controls = document.createElement('div'); controls.className = 'custom-lineage-controls';
    const add = document.createElement('button'); add.type = 'button'; add.textContent = '追加规则'; add.onclick = () => addRule(); addButton = add;
    const cancel = document.createElement('button'); cancel.type = 'button'; cancel.textContent = '取消'; cancel.onclick = () => loadGame(game.id);
    const submit = document.createElement('button'); submit.type = 'submit'; submit.textContent = editor.retroactive ? '确认补刻' : `确认${editor.stage_name}并进化`; submitButton = submit;
    controls.append(add, cancel, submit);
    nameInput.oninput = calculate;
    form.append(deedTitle, deedList, nameLabel, rulesBox, total, invalidReason, controls);
    form.onsubmit = event => {
      event.preventDefault();
      const rules = [...rulesBox.children].map(row => Object.fromEntries(['phase','schedule','condition','target','effect','value'].map(field => {
        const value = row.querySelector(`[data-field="${field}"]`).value; return [field, field === 'value' ? Number(value) : value];
      })));
      mutate(`/api/games/${game.id}/custom-lineage-confirm`, {evolution_id:editor.evolution_id, name:nameInput.value, rules});
    };
    lineageBox.appendChild(form); calculate();
  }

  const requirementText = requirement => {
    if (!requirement) return [];
    if (requirement.kind === 'leaf') return [{text:requirement.text, met:requirement.met}];
    if (requirement.kind === 'not') return (requirement.children || []).flatMap(requirementText).map(row => ({text:`不满足：${row.text}`, met:requirement.met}));
    const join = requirement.kind === 'any' ? '以下任一：' : '';
    const rows = (requirement.children || []).flatMap(requirementText);
    return join && rows.length ? rows.map(row => ({...row, text:`${join}${row.text}`})) : rows;
  };
  (system.candidates || []).forEach(candidate => {
    const card = document.createElement('article'); card.className = `bloodline-candidate${candidate.enabled ? '' : ' locked'}`;
    const top = document.createElement('div');
    const text = document.createElement('span'); const name = document.createElement('b'); const description = document.createElement('small');
    name.textContent = candidate.name; description.textContent = candidate.description; text.append(name, description);
    const button = document.createElement('button'); button.className = 'bloodline-evolve'; button.textContent = candidate.enabled ? '选择进化' : '条件未满足';
    button.dataset.available = candidate.enabled ? '1' : '0';
    button.onclick = () => mutate(
      `/api/games/${game.id}/${candidate.custom_lineage ? 'custom-lineage-prepare' : 'monster-evolve'}`,
      {evolution_id:candidate.id},
    );
    top.append(text, button); card.appendChild(top);
    const changes = document.createElement('small'); changes.className = 'bloodline-change';
    changes.textContent = `${Object.entries(candidate.profile || {}).map(([id, value]) => `${statNames[id]}×${Number(value).toFixed(2)}`).join(' · ')}${candidate.lifespan_gain ? ` · 寿元 +${candidate.lifespan_gain}` : ''}`;
    card.appendChild(changes);
    const checks = document.createElement('div'); checks.className = 'bloodline-checks';
    const qi = candidate.monster_qi_level || {};
    if (Number(qi.required || 0) > 0) {
      const row = document.createElement('span'); row.className = qi.met ? 'met' : 'missing'; row.textContent = `${qi.met ? '✓' : '✗'} 妖气等级 ${qi.current}/${qi.required}`; checks.appendChild(row);
    }
    requirementText(candidate.requirements).forEach(check => {
      const row = document.createElement('span'); row.className = check.met ? 'met' : 'missing'; row.textContent = `${check.met ? '✓' : '✗'} ${check.text}`; checks.appendChild(row);
    });
    if (candidate.stable_continuation) { const row = document.createElement('span'); row.className = 'met'; row.textContent = '✓ 稳态延续，不会卡死存档'; checks.appendChild(row); }
    card.appendChild(checks); candidates.appendChild(card);
  });
}

$('#spirit-crossing-action').onclick = () => mutate(`/api/games/${game.id}/${$('#spirit-crossing-action').dataset.operation || 'spirit-crossing'}`, {});
$('#sense-breakthrough-action').onclick = () => mutate(`/api/games/${game.id}/sense-breakthrough`, {});
$('#cross-world-action').onclick = () => mutate(`/api/games/${game.id}/cross-world`, {destination:$('#cross-world-action').dataset.destination});
$('#cross-world-secondary-action').onclick = () => mutate(`/api/games/${game.id}/cross-world`, {destination:$('#cross-world-secondary-action').dataset.destination});
$('#breakthrough-action').onclick = () => mutate(`/api/games/${game.id}/breakthrough`, {});
$('#body-breakthrough-action').onclick = () => mutate(`/api/games/${game.id}/body-breakthrough`, {});
$('#ghost-wangsheng-action').onclick = () => mutate(`/api/games/${game.id}/ghost-wangsheng`, {});
$('#ghost-wangsheng-all-action').onclick = () => mutate(`/api/games/${game.id}/ghost-wangsheng`, {all:true});
$('#ghost-reincarnate-action').onclick = () => mutate(`/api/games/${game.id}/ghost-reincarnation-prompt`, {});
$('#world-news-debug').onclick = () => mutate(`/api/games/${game.id}/debug-world-news`, {enabled:!game.debug_world_news});
$('#tianji-debug-lv5').onclick = () => mutate(`/api/games/${game.id}/tianji-debug-reveal-all`, {});

function renderGhostPhaseTwo(system) {
  function trackAction(button, available = true) {
    button.classList.add('ghost-state-action');
    button.dataset.available = available ? '1' : '0';
    button.disabled = busy || !game.player.alive || !available;
    return button;
  }
  const enabled = !!system.enabled;
  const soulCard = $('#ghost-soul-card'), soulDock = document.querySelector('[data-panel-target="ghost-soul"]');
  const attachmentCard = $('#ghost-attachment-card'), attachmentDock = document.querySelector('[data-panel-target="ghost-attachment"]');
  soulCard.classList.toggle('hidden', !enabled); soulDock?.classList.toggle('hidden', !enabled);
  attachmentCard.classList.toggle('hidden', !enabled); attachmentDock?.classList.toggle('hidden', !enabled);
  const parade = system.parade || {};
  const paradeVisible = enabled && !!parade.status && parade.status !== 'dormant';
  const paradeCard = $('#ghost-parade-card'), paradeDock = document.querySelector('[data-panel-target="ghost-parade"]');
  paradeCard.classList.toggle('hidden', !paradeVisible); paradeDock?.classList.toggle('hidden', !paradeVisible);
  if (!enabled) {
    ['ghost-soul','ghost-attachment','ghost-parade'].forEach(name => window.UtilityPanels?.close(name));
    return;
  }
  if (!paradeVisible) window.UtilityPanels?.close('ghost-parade');
  const limit = system.possession_limit == null ? '无限' : system.possession_limit;
  $('#ghost-soul-summary').textContent = `入位 ${number((system.slots || []).filter(slot => slot.soul).length)}/10 · 拘魂 ${number((system.bound_souls || []).length)}`;
  $('#ghost-attachment-summary').textContent = system.state === 'attached' ? '当前已附灵' : system.state_name;
  $('#ghost-phase-state').textContent = `${system.state_name} · 魂压 ${Number(system.pressure || 0).toFixed(2)}（未来魂蚀增长 +${percent(system.pressure_modifier || 0)}） · 夺舍 ${number(system.possession_count)}/${limit}${system.souls_suspended ? ' · 宿身期间十魂与鬼魂核心全数沉寂' : ''}`;
  const constraints = $('#ghost-constraint-actions'); constraints.innerHTML = '';
  constraints.classList.toggle('hidden', system.state !== 'controlled');
  if (system.state === 'controlled') {
    const note = document.createElement('span'); note.textContent = `拘魂者：${system.captor?.name || '未知'} · 失败的反抗与夺舍均会魂飞魄散`;
    constraints.appendChild(note);
    [['wait','忍耐一年'],['resist','反抗拘魂者'],['possess','夺舍拘魂者']].forEach(([action,label]) => {
      const button = document.createElement('button'); button.textContent = label; button.disabled = busy || !game.player.alive;
      button.classList.add('ghost-constraint-action');
      button.onclick = () => mutate(`/api/games/${game.id}/ghost-constraint`, {action}); constraints.appendChild(trackAction(button));
    });
  }
  const hostTools = $('#ghost-host-actions'); hostTools.innerHTML = ''; hostTools.classList.toggle('hidden', system.state !== 'possessed');
  if (system.state === 'possessed') {
    const note = document.createElement('span'); note.textContent = `宿主：${system.host?.name || '未知'} · ${system.host?.path_name || ''}`;
    const leave = document.createElement('button'); leave.textContent = '主动离舍'; leave.disabled = busy;
    leave.onclick = () => window.confirm('离舍会永久毁去当前肉身，且不返还夺舍次数。确认继续？') && mutate(`/api/games/${game.id}/ghost-leave-host`, {});
    hostTools.append(note, trackAction(leave));
  }
  const paradeList = $('#ghost-parade-list'); paradeList.innerHTML = '';
  if (paradeVisible) {
    const live = parade.status === 'active';
    $('#ghost-parade-summary').textContent = live ? '正在夜行' : `${timelineText(parade.start_age)}开启`;
    $('#ghost-parade-description').textContent = live
      ? `${parade.location_name || parade.location_id}阴门洞开；${parade.at_location ? '你已抵达会场，可以参悟、结交或拘魂。' : '你尚未抵达会场，请从地图赶往标记地点。'}`
      : `阴司已在${parade.location_name || parade.location_id}留下预告。活动开启前可提前赶路，地图上已显示夜行标记。`;
    paradeDock?.classList.add('notice'); paradeDock?.classList.toggle('live', live);
    if (paradeDock) {
      paradeDock.title = live ? '百鬼夜行正在发生' : '百鬼夜行预告';
      const label = paradeDock.querySelector('small'); if (label) label.textContent = live ? '夜行中' : '预告';
    }
    const intro = document.createElement('p'); intro.className = 'muted';
    intro.textContent = `${parade.location_name || parade.location_id} · ${parade.status === 'active' ? `正在夜行，${(parade.souls || []).length} 魂仍在` : `将于${timelineText(parade.start_age)}开启`} · ${parade.at_location ? '你正在会场' : '地图已有标记'}`; paradeList.appendChild(intro);
    if (parade.status === 'active' && parade.at_location && system.state === 'free') {
      const join = document.createElement('button'); join.textContent = parade.participated ? '本次已参悟' : '参悟夜行'; join.disabled = busy || parade.participated;
      join.onclick = () => mutate(`/api/games/${game.id}/ghost-parade`, {action:'participate'}); paradeList.appendChild(trackAction(join, !parade.participated));
      (parade.souls || []).forEach(soul => {
        const row = document.createElement('div'); row.className = 'captive-row';
        row.innerHTML = htmlText`<b>${soul.name}${soul.defeated ? ' · 已击溃' : ''}</b><small>境界 ${soul.realm_index}/${soul.layer} · 战力 ${number(soul.combat_power)} · 魂压 ${Number(soul.soul_pressure).toFixed(2)} · ${soul.soul_trait?.name || '无性'}：${soul.soul_trait?.description || ''}</small>`;
        const tools = document.createElement('div'); tools.className = 'captive-tools';
        [['befriend',soul.befriended?'本次已结交':'结交'],[soul.defeated?'bind':'fight',soul.defeated?'拘魂':'交锋'],['capture','战而拘魂']].forEach(([action,label]) => { const b=document.createElement('button'); b.textContent=label; b.onclick=()=>mutate(`/api/games/${game.id}/ghost-parade`,{action,soul_id:soul.id}); tools.appendChild(trackAction(b, !(action === 'befriend' && soul.befriended))); });
        row.appendChild(tools); paradeList.appendChild(row);
      });
    }
  } else if (paradeDock) {
    paradeDock.classList.remove('notice', 'live');
  }
  const slotList = $('#ghost-soul-slots'); slotList.innerHTML = '';
  (system.slots || []).forEach(slot => {
    const row=document.createElement('div'); row.className=`captive-row ${slot.curve === 'unbounded_diminishing' ? 'three-soul' : 'seven-spirit'}`; row.innerHTML=htmlText`<b>${slot.id} · ${slot.stat_name}</b><small>${slot.soul ? `${slot.soul.name} · 当前加成 ${percent(slot.effect || 0)} · ${slot.soul.soul_trait?.name || '无性'}：${slot.soul.soul_trait?.description || '无额外规则'}` : '空位'}</small>`;
    if (slot.soul && system.state !== 'possessed') { const b=document.createElement('button'); b.textContent='卸下'; b.onclick=()=>mutate(`/api/games/${game.id}/ghost-soul`,{action:'unequip',soul_id:slot.soul.id,slot:slot.id}); row.appendChild(trackAction(b)); } slotList.appendChild(row);
  });
  const soulList=$('#ghost-bound-souls'); soulList.innerHTML='';
  (system.bound_souls || []).forEach(soul => {
    const row=document.createElement('div'); row.className='captive-row'; row.innerHTML=htmlText`<b>${soul.name}</b><small>战力 ${number(soul.combat_power)} · 魂压 ${Number(soul.soul_pressure).toFixed(2)} · ${soul.soul_trait?.name || '无性'}</small>`;
    const tools=document.createElement('div'); tools.className='captive-tools'; const select=document.createElement('select');
    (system.slots || []).forEach(slot=>{const o=document.createElement('option');o.value=slot.id;o.textContent=`${slot.id}·${slot.stat_name}${slot.soul?`（替换${slot.soul.name}）`:''}`;select.appendChild(o);});
    const equip=document.createElement('button');equip.textContent='入魂位';equip.disabled=busy||system.state==='possessed';equip.onclick=()=>mutate(`/api/games/${game.id}/ghost-soul`,{action:'equip',soul_id:soul.id,slot:select.value});
    const release=document.createElement('button');release.textContent='放归';release.onclick=()=>openGameConfirm({title:'放归拘魂',body:`确认解除${soul.name}的魂印并永久放归？该魂会同时离开魂位与拘魂册，此操作不可撤销。`,confirmText:'确认放归',onConfirm:()=>mutate(`/api/games/${game.id}/ghost-soul`,{action:'release',soul_id:soul.id})});tools.append(select,trackAction(equip, system.state !== 'possessed'),trackAction(release));row.appendChild(tools);soulList.appendChild(row);
  });
  if (!soulList.children.length) soulList.innerHTML='<p class="empty">尚未拘得真实魂魄。</p>';
  const attachment=$('#ghost-attachment-list'); attachment.innerHTML='';
  if (system.attachment) { const p=document.createElement('p');p.textContent=`${system.attachment.spirit_name} · 魂蚀增长 ×${Number(system.attachment.erosion_growth_multiplier).toFixed(2)} · 修炼效率 ×${Number(system.attachment.cultivation_efficiency_multiplier).toFixed(2)}`; const b=document.createElement('button');b.className='ghost-attachment-action';b.dataset.available='1';b.textContent='离器';b.disabled=busy;b.onclick=()=>mutate(`/api/games/${game.id}/ghost-attachment`,{action:'leave'});attachment.append(p,b); }
  else (system.attachable_items || []).forEach(item=>{const b=document.createElement('button');b.className='ghost-attachment-action';b.dataset.available=system.state==='free'?'1':'0';b.textContent=`附入 ${item.name}`;b.disabled=busy||b.dataset.available!=='1';b.onclick=()=>mutate(`/api/games/${game.id}/ghost-attachment`,{action:'attach',item_id:item.id});attachment.appendChild(b);});
  if (!attachment.children.length) attachment.innerHTML='<p class="empty">行囊中没有可附灵器物。</p>';
}

function renderExchange(system) {
  const card=$('#exchange-card'),dock=document.querySelector('[data-panel-target="exchange"]');
  card.classList.toggle('hidden',!system.available);dock.classList.toggle('hidden',!system.available);
  dock.classList.toggle('notice',!!system.available);
  dock.dataset.activityState=system.available?(system.status==='scheduled'?`${system.actions_until_open}个时间单位后开幕`:`正在举行 · 剩余${system.remaining}个时间单位`):'';
  if(!system.available){window.UtilityPanels?.close('exchange');return;}
  dock.querySelector('small').textContent=system.status==='scheduled'?`${system.actions_until_open}时后`:'交换会';
  dock.title=`${system.location_name} · 匿名交换会`;
  UtilityPanels.schedule('exchange', () => paintExchange(system));
}

function paintExchange(system) {
  $('#exchange-title').textContent=`${system.location_name} · 匿名交换会`;
  $('#exchange-description').textContent=system.status==='scheduled'?`还有 ${system.actions_until_open} 个时间单位开幕。固定会址无境界限制。`:`只收材料，不收灵石。需求清单保证成交；替代材料总值须不低于需求总值，成功率65%，多付不找零，被拒绝不扣材料。剩余 ${system.remaining} 个时间单位。`;
  const root=$('#exchange-content');root.innerHTML='';
  if(system.last_result){const message=document.createElement('p');message.textContent=system.last_result;root.append(message);}
  if(!system.at_location){const travel=document.createElement('button');travel.textContent=`前往${system.location_name}`;travel.onclick=()=>{window.UtilityPanels?.open('map');};root.append(travel);return;}
  if(system.status!=='open')return;
  const identities=document.createElement('div');identities.className='auction-identities';
  system.aliases.forEach(alias=>{const button=document.createElement('button');button.textContent=alias===system.alias?`${alias}（当前）`:alias;button.dataset.exchangeUnavailable=alias===system.alias?'1':'0';button.disabled=alias===system.alias;button.onclick=()=>mutate(`/api/games/${game.id}/exchange-action`,{action:'identity',alias});identities.append(button);});root.append(identities);
  (system.offers||[]).forEach(offer=>{
    const row=document.createElement('section');row.className='auction-lot';
    const info=document.createElement('div'),heading=document.createElement('h3'),details=document.createElement('p');
    heading.textContent=`${offer.npc_alias} · ${offer.reward.name} ×1 · 总价值 ${number(offer.reward_value)}`;
    details.textContent=`需求：${offer.demands.map(d=>`${d.name} ×${d.quantity}（单价 ${number(d.unit_value)}）`).join('、')}；总价值 ${number(offer.demand_value)}`;info.append(heading,details);row.append(info);
    if(offer.completed){const done=document.createElement('p');done.textContent='已成交';info.append(done);root.append(row);return;}
    const form=document.createElement('form'),selection=document.createElement('details'),summary=document.createElement('summary'),total=document.createElement('p');summary.textContent='选择支付材料';selection.append(summary);const inputs=[];
    (system.materials||[]).forEach(material=>{const label=document.createElement('label'),input=document.createElement('input');input.type='number';input.min='0';input.max=String(material.quantity);input.step='1';input.value='0';input.style.width='5em';label.textContent=`${material.name} · 单值 ${number(material.value)} · 持有 ${material.quantity} `;label.style.display='block';label.append(input);selection.append(label);inputs.push({material,input});input.oninput=()=>{total.textContent=`已选材料总价值 ${number(inputs.reduce((v,x)=>v+x.material.value*Number(x.input.value||0),0))}`;};});
    total.textContent='已选材料总价值 0';const submit=document.createElement('button');submit.type='submit';submit.textContent=offer.substitution_attempted?'按需求清单交换':'提交交换';submit.dataset.exchangeUnavailable=system.alias?'0':'1';submit.disabled=!system.alias;form.append(selection,total,submit);form.onsubmit=event=>{event.preventDefault();mutate(`/api/games/${game.id}/exchange-action`,{action:'trade',offer_id:offer.id,materials:inputs.filter(x=>Number(x.input.value)>0).map(x=>({id:x.material.id,quantity:Number(x.input.value)}))});};info.append(form);root.append(row);
  });
}

function bindBuildingControls() {
  const mapLocked=()=>busy||!game||!!game.pending_event||!!game.imprisonment||game?.ghost_system?.phase_two?.state==='controlled'||!game.player.alive;
  window.HomeMapModes?.bind(requestMapTravel,mapLocked);
  window.BuildingPanel?.bind(game,async payload=>{
    window.PixelHome?.closeDrawer();
    await mutate(`/api/games/${game.id}/building-action`,payload);
    if(game?.buildings?.inside)window.UtilityPanels?.close('map');
  },mapLocked);
  return mapLocked;
}

function requestMapTravel(destination) {
  const location=game?.map?.locations?.find(row=>row.id===destination);
  if(!location||location.current||busy||game.pending_event||game.imprisonment||!game.player.alive||game?.ghost_system?.phase_two?.state==='controlled'||!['ok','lethal'].includes(location.travel_status))return;
  const id=game.id,world=game.player.world,origin=game.map.current;
  const travel=()=>{
    if(game?.id!==id||game.player.world!==world||game.map.current!==origin||busy||game.pending_event||game.imprisonment||!game.player.alive)return;
    window.PixelHome?.closeDrawer();
    return mutate(`/api/games/${id}/map-travel`,{destination});
  };
  if(location.travel_status==='lethal')openGameConfirm({title:'强行前往凶地',body:`${location.warning}。抵达目的地时，角色必定死亡。`,confirmText:'仍然前往',onConfirm:travel});
  else travel();
}

function renderMap(map, auction) {
  if (!map) return;
  $('#map-title').textContent = `${map.world_name}地图`;
  $('#map-current').textContent = `当前：${map.current_name}`;
  $('#map-description').textContent = '移动按最短路线消耗时间；坊市、探宝与四种气经验获取效率均受当前地域影响。世界与 NPC 会在旅途中逐年演化。';
  const list = $('#map-locations'); list.innerHTML = '';
  let atlas=document.querySelector('#map-atlas');if(!atlas){atlas=document.createElement('section');atlas.id='map-atlas';list.before(atlas);}
  const mapLocked=bindBuildingControls();
  window.MapAtlas?.render(map,game,payload=>mutate(`/api/games/${game.id}/organization-action`,payload),mapLocked);
  const tp=map.teleport;
  for(const plan of tp?.construction||[]){
    const box=document.createElement('details');box.className='teleport-controls';
    const heading=document.createElement('summary');heading.textContent=`建立当地传送阵 · ${plan.owner_name}`;box.append(heading);
    const description=document.createElement('p');description.textContent=`府库余额 ${number(plan.balance)} 灵石；施工 ${number(plan.fee)} 灵石，含当地补购预计实付 ${number(plan.total)} 灵石。须持控制权；建阵不开放跨界或境界禁制。`;box.append(description);
    const supplies=document.createElement('p');supplies.textContent=plan.materials.map(r=>`${r.name} ×${r.quantity}（当地府库${r.stored}，补购${r.purchase}）`).join('；');box.append(supplies);
    if(!plan.stock_available){const hint=document.createElement('p');hint.textContent='当地资材不足，请先运入或等待当地补货。';box.append(hint);}
    const build=document.createElement('button');build.type='button';build.className='map-teleport';build.dataset.teleportBuild=plan.owner_id;
    build.dataset.unavailable=plan.can_build?'0':'1';build.disabled=!plan.can_build||busy||!!game.pending_event||!game.player.alive;
    build.textContent='支付势力府库与当地资材建阵';
    build.onclick=()=>openGameConfirm({title:'建立当地传送阵',body:`由${plan.owner_name}支付预计 ${number(plan.total)} 灵石并消耗所列资材。费用以提交时当地账目为准，确认建阵？`,confirmText:'确认建阵',onConfirm:()=>mutate(`/api/games/${game.id}/teleport-action`,{action:'build',owner_id:plan.owner_id})});
    box.append(build);list.append(box);
  }
  if(tp?.origin){const box=document.createElement('section');box.className='teleport-controls';const label=document.createElement('p');label.textContent=`${tp.origin.owner_name}执掌此阵；通行许可须为本门修士或声望达 ${tp.required_renown}。先选通行方式，再选择目的地。`;box.append(label);
    const action=(text,payload,disabled=false)=>{const b=document.createElement('button');b.textContent=text;b.className='map-teleport';b.dataset.unavailable=disabled?'1':'0';b.disabled=disabled||busy||!!game.pending_event||!game.player.alive;b.onclick=()=>mutate(`/api/games/${game.id}/teleport-action`,payload);box.append(b);};
    action(tp.origin.licensed?'已取得许可':'申请通行许可',{action:'request'},tp.origin.licensed||!tp.can_request);
    const permit=tp.temporary || {};
    const status=document.createElement('p');status.className='muted';status.textContent=permit.status ? `临时通行证：${({pending:'待答复',ready:'可用一次',used:'已使用',expired:'已过期'})[permit.status]} · 世界历 ${number(permit.ready_age)} 年答复，${number(permit.expires_age)} 年失效。` : `临时通行证申请后 ${number(tp.wait_years)} 年答复，再保留 ${number(tp.wait_years)} 年，过时不候。`;box.append(status);
    action(`申请临时通行证 · ${number(tp.temporary_fee)} 灵石`,{action:'request_temporary'},['pending','ready'].includes(permit.status));
    const choices=document.createElement('div');choices.className='teleport-methods';box.append(choices);
    const route=document.createElement('div');route.className='teleport-route';box.append(route);
    const methods=tp.origin.licensed?[['travel','持许可通行']]:[];
    if(permit.status==='ready') methods.push(['temporary','持临时通行证']);
    methods.push(['forge',`伪造通行证 · 制符 ${tp.talisman_level} 级 · ${Math.round(tp.forge_chance*100)}% 成功 · ${number(tp.forge_fee)} 灵石`]);
    methods.push(['bribe',`贿赂 · ${number(tp.bribe)} 灵石 · ${Math.round(tp.exposure.bribe*100)}% 暴露`],['assassinate',`暗杀 · ${Math.round(tp.exposure.assassinate*100)}% 暴露`]);
    for(const [method,title] of methods){const b=document.createElement('button');b.textContent=title;b.type='button';choices.append(b);
      b.onclick=()=>{route.replaceChildren();choices.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
        const hint=document.createElement('p');hint.className='muted';hint.textContent=['travel','temporary'].includes(method)?'凭许可瞬息传送，不消耗年龄；临时证使用后作废。':`仅本次偷渡有效。若暴露，凶名增加 ${number(tp.infamy_penalty)} 并遭执阵势力通缉。`;
        const select=document.createElement('select');select.setAttribute('aria-label','传送目的地');
        for(const dest of tp.destinations){const o=document.createElement('option');o.value=dest.id;o.textContent=dest.name;select.append(o);}
        const go=document.createElement('button');go.textContent='确认传送';go.className='map-teleport';go.dataset.unavailable=tp.destinations.length?'0':'1';go.disabled=!tp.destinations.length||busy||!!game.pending_event||!game.player.alive;
        go.onclick=()=>mutate(`/api/games/${game.id}/teleport-action`,{action:method,destination:select.value});route.append(hint,select,go);
      };
    }list.append(box);
  }
  const directoryLinks = window.MapDirectory.render(map, auction, game);
  (map.locations || []).forEach(location => {
    const row = document.createElement('article');
    row.className = `map-location${location.current ? ' current' : ''}${location.travel_status === 'lethal' ? ' lethal' : ''}`;
    const heading = document.createElement('div'); heading.className = 'map-location-heading';
    const name = document.createElement('b'); name.textContent = location.name;
    const themes = document.createElement('span'); themes.textContent = (location.themes || []).join(' · ');
    heading.append(name, themes);
    const description = document.createElement('p'); description.textContent = location.description;
    const qiNames = {spirit:'灵气', demon:'魔气', monster:'妖气', yin:'阴气'};
    const qiEfficiency = document.createElement('small');
    qiEfficiency.textContent = `气经验：${Object.entries(location.qi_gain_efficiencies || {}).map(([source, value]) => `${qiNames[source] || source} ×${Number(value).toFixed(2)}`).join(' · ')}`;
    const route = document.createElement('small');
    route.textContent = location.current
      ? '你当前身在此地'
      : `${(location.route_names || []).join(' → ')} · 预计 ${location.travel_years} 年${location.warning ? ` · ${location.warning}` : ''}`;
    const button = document.createElement('button');
    button.className = 'map-travel'; button.dataset.destination = location.id;
    button.dataset.travelStatus = location.travel_status;
    button.dataset.unavailable = location.current ? '1' : '0';
    button.textContent = location.current ? '所在地' : location.travel_status === 'lethal' ? '强行前往（必死）' : `${location.travel_progress ? '继续前往' : '前往'} · ${location.travel_years}年`;
    if (location.travel_progress) route.textContent += ` · 已走 ${location.travel_progress.completed}/${location.travel_progress.total} 年（更换目的地将放弃进度）`;
    button.disabled = busy || location.current || !!game.pending_event || !!game.imprisonment || game?.ghost_system?.phase_two?.state === 'controlled' || !game.player.alive;
    button.onclick = () => requestMapTravel(location.id);
    row.dataset.location = location.id; row.tabIndex = -1;
    row.append(heading, description);
    window.TrialSitePanel?.badge(location, row);
    const links = directoryLinks(location); if (links) row.append(links);
    row.append(qiEfficiency, route, button);
    window.BuildingPanel?.overview(row,location);
    const array=map.teleport?.arrays.find(a=>a.id===location.id);
    if(array){const badge=document.createElement('small');badge.textContent=`传送阵 · ${array.owner_name} · ${array.licensed?'已许可':'未许可'}`;row.append(badge);}
    list.appendChild(row);
  });
}

function renderMarket(market) {
  const card = $('#market-card'); card.classList.toggle('hidden', !market?.available);
  if (!market?.available) return;
  UtilityPanels.schedule('market', () => paintMarket(market));
}

function paintMarket(market) {
  $('#market-title').textContent = market.name;
  $('#market-wallet').textContent = `灵石 ${market.spirit_stones}`;
  $('#market-description').textContent = `一般坊市与阵材器料坊市各有六个货位，培养专材与傀儡能源另设分类，机关核心与外材归傀儡材料；每个坊市可锁定一项；推进到下个时间单位时，锁定货物保留原价格与品相，其余货位换货。每件一般货位有 ${percent(market.next_tier_chance)} 概率出现高一境界珍品。`;
  const renderShelf = (selector, offers) => {
    const list = $(selector); list.innerHTML = '';
    offers.forEach(offer => {
    const row = document.createElement('div'); row.className = `market-offer${offer.sold ? ' sold' : ''}`;
    if (offer.locked) row.classList.add('locked');
    const info = document.createElement('div'); const title = document.createElement('b');
    title.textContent = `${offer.kind === 'technique' ? '《' : ''}${offer.name}${offer.kind === 'technique' ? '》' : ''}`;
    const detail = document.createElement('small');
    detail.textContent = `${offer.tier_name} · ${offer.description}${offer.kind === 'technique' && offer.known ? ' · 已掌握；再次购得会收入包裹，用于升级' : ''}${offer.kind === 'technique' && !offer.compatible ? ' · 灵根不符，购得后暂不可修炼' : ''}`;
    info.append(title, detail);
    const controls = document.createElement('div'); controls.className = 'market-offer-actions';
    const lock = document.createElement('button'); lock.className = `market-lock${offer.locked ? ' active' : ''}`;
    lock.textContent = offer.locked ? '已锁定' : '锁定';
    lock.title = offer.locked ? '解除锁定' : `锁定此货位；同一${offer.market_group === 'training' ? '培养与能源' : offer.market_group === 'talisman' ? '符箓材料' : offer.market_group === 'puppet' ? '傀儡材料' : offer.market_group === 'material' ? '材料' : '一般'}坊市只能锁定一项`;
    lock.disabled = busy || offer.sold || !!game.pending_event || !game.player.alive;
    lock.onclick = () => mutate(`/api/games/${game.id}/market-lock`, {offer_id:offer.id});
    const buy = document.createElement('button'); buy.textContent = offer.sold ? '已售' : `${offer.price} 灵石`;
    buy.className = 'market-buy'; buy.dataset.offerId = offer.id;
    buy.disabled = busy || offer.sold || offer.economy_unavailable || market.spirit_stones < offer.price || !!game.pending_event || !game.player.alive;
    buy.onclick = () => mutate(`/api/games/${game.id}/market-buy`, {offer_id:offer.id});
    controls.append(lock, buy); row.append(info, controls); list.appendChild(row);
    });
    if (!list.children.length) list.innerHTML = '<p class="empty">此地暂时没有可交易的货物。</p>';
  };
  renderShelf('#market-offers', market.offers || []);
  renderShelf('#training-market-offers', market.training_material_offers || []);
  const supplyFilter=$('#training-supply-filter');
  if(supplyFilter.dataset.saveId!==game.id){supplyFilter.value='all';supplyFilter.dataset.saveId=game.id;}
  const filterSupplies=(reset=false)=>{
    const rows=market.training_material_offers||[];
    [...$('#training-market-offers').children].forEach((node,i)=>node.classList.toggle('hidden',supplyFilter.value!=='all'&&rows[i]?.training_category!==supplyFilter.value));
    window.PanelPages?.paginate($('#training-market-offers'),{label:'培养与能源',reset});
  };
  supplyFilter.onchange=()=>filterSupplies(true);
  if(supplyFilter.value!=='all')filterSupplies();
  renderShelf('#puppet-market-offers', market.puppet_material_offers || []);
  renderShelf('#talisman-market-offers', market.talisman_material_offers || []);
  const talismanSales=$('#market-talisman-sellables');talismanSales.replaceChildren();
  (market.sellable_talismans || []).forEach(row=>{const b=document.createElement('button');b.className='exploration-action';b.textContent=`出售${row.quality_name}${row.name} · ${row.uses}次 · ${number(row.price)}灵石`;b.onclick=()=>mutate(`/api/games/${game.id}/talisman-action`,{action:'sell',talisman_id:row.id});talismanSales.append(b);});
  renderShelf('#material-market-offers', market.material_offers || [
    ...(market.crafting_material_offers || []), ...(market.formation_material_offers || []),
  ]);
  const plantSection = $('#market-plant-sell-section');
  const plantSellables = $('#market-plant-sellables'); plantSellables.innerHTML = '';
  const plants = market.sellable_plants || [];
  plantSection.classList.toggle('hidden', !plants.length);
  plants.forEach(item => {
    const button = document.createElement('button');
    button.textContent = `出售${item.name} ×1/${item.quantity} · ${number(item.price)}灵石`;
    button.onclick = () => mutate(`/api/games/${game.id}/market-sell-plant`, {item_id:item.id});
    plantSellables.appendChild(button);
  });
}

function renderAuction(system) {
  const card = $('#auction-card');
  const dock = document.querySelector("[data-panel-target='auction']");
  card.classList.toggle('hidden', !system.available);
  dock?.classList.toggle('hidden', !system.available);
  dock?.classList.toggle('notice', !!system.available);
  if(dock) dock.dataset.activityState=system.available?(system.status==='scheduled'?`${system.actions_until_open}个时间单位后开幕`:system.status==='open'?'正在举行': '散场黑市 · 推进岁月后关闭'):'';
  if (!system.available) return;
  UtilityPanels.schedule('auction', () => paintAuction(system));
}

function paintAuction(system) {
  const statusNames = {scheduled:'拍卖会预告', open:'拍卖会', black_market:'散场黑市'};
  $('#auction-title').textContent = `${system.location_name}·${system.status === 'black_market' ? '' : (system.class_name || '')}${statusNames[system.status] || '交易集会'}`;
  $('#auction-wallet').textContent = `灵石 ${number(system.spirit_stones || 0)}`;
  $('#auction-description').textContent = system.status === 'scheduled'
    ? `将在 ${system.actions_until_open} 个有时间消耗的操作节点后开幕；公告期可提前赶路和寄拍。`
    : system.status === 'open'
      ? `第 ${Number(system.round || 0) + 1}/${system.max_rounds} 轮；所有会内操作均不消耗时间。单次最低加价同时受起拍价和当前价约束。`
      : `拍卖散场后立即形成的临时黑市；检索、买卖均不消耗时间，开始新的岁月行动后黑市关闭。`;
  if(system.entry_fee && system.status !== 'black_market') $('#auction-description').textContent += ` 入场费 ${number(system.entry_fee)} 灵石${system.entry_paid ? '（本场已缴）' : '（选择身份入场时缴纳）'}。`;
  const entryBlocked = system.status === 'open' && Number(system.entry_due || 0) > 0;
  const warning = $('#auction-travel-warning');
  warning.classList.toggle('hidden', system.at_location);
  warning.textContent = system.at_location ? '' : `你当前不在${system.location_name}，只能查看公告，无法交易。请从地图赶往会场；若地图有境界禁制，拍卖方不会为你解除。`;

  const identitySection = $('#auction-identity-section');
  identitySection.classList.toggle('hidden', system.status !== 'open' || !system.at_location);
  const identities = $('#auction-identities'); identities.innerHTML = '';
  (system.player_aliases || []).forEach(alias => {
    const button = document.createElement('button');
    button.textContent = entryBlocked ? `${alias} · 入场` : alias === system.player_alias ? `${alias} · 当前身份` : alias;
    button.classList.toggle('selected', alias === system.player_alias);
    button.dataset.auctionUnavailable = (entryBlocked ? system.spirit_stones < system.entry_due : alias === system.player_alias) ? '1' : '0';
    button.disabled = button.dataset.auctionUnavailable === '1';
    button.onclick = () => mutate(`/api/games/${game.id}/auction-identity`, {alias});
    identities.appendChild(button);
  });

  const consignSection = $('#auction-consign-section');
  consignSection.classList.toggle('hidden', !system.at_location || entryBlocked || !['scheduled', 'open'].includes(system.status));
  const consignSelect = $('#auction-consign-item'); consignSelect.innerHTML = '';
  (system.consignable_items || []).forEach(item => {
    const option = document.createElement('option'); option.value = item.id;
    option.textContent = `${item.name} ×${item.quantity} · 额定 ${number(item.rated_price)} · 起拍 ${number(item.minimum_start_price)}—${number(item.maximum_start_price)} · 占位费 ${number(item.listing_fee)}`;
    option.dataset.suggested = item.suggested_start_price;
    option.dataset.minimum = item.minimum_start_price;
    option.dataset.maximum = item.maximum_start_price;
    option.dataset.fee = item.listing_fee;
    consignSelect.appendChild(option);
  });
  const syncStartPrice = () => {
    const option = consignSelect.selectedOptions[0];
    if (option) {
      const input = $('#auction-start-price');
      input.value = option.dataset.suggested || 1;
      input.min = option.dataset.minimum;
      input.max = option.dataset.maximum;
      input.title = `允许 ${number(option.dataset.minimum)}—${number(option.dataset.maximum)} 灵石；上拍即付占位费 ${number(option.dataset.fee)} 灵石`;
    }
  };
  consignSelect.onchange = syncStartPrice; syncStartPrice();
  $('#auction-consign-form').onsubmit = event => {
    event.preventDefault();
    if (!consignSelect.value) return toast('没有可寄拍的物品');
    mutate(`/api/games/${game.id}/auction-consign`, {item_id:consignSelect.value, start_price:Number($('#auction-start-price').value || 0)});
  };

  const lotsSection = $('#auction-lots-section');
  lotsSection.classList.toggle('hidden', system.status !== 'open' || !system.at_location || entryBlocked);
  const lots = $('#auction-lots'); lots.innerHTML = '';
  (system.lots || []).forEach(lot => {
    const row = document.createElement('div'); row.className = 'auction-lot';
    const info = document.createElement('div');
    const title = document.createElement('b'); title.textContent = `${lot.kind === 'technique' ? '《' : ''}${lot.name}${lot.kind === 'technique' ? '》' : ''}`;
    const detail = document.createElement('small'); detail.textContent = `${lot.tier_name} · ${lot.description} · 额定 ${number(lot.rated_price)} · 当前 ${number(lot.current_bid)} 灵石（${lot.current_bidder_name}）`;
    info.append(title, detail);
    const bid = document.createElement('button'); bid.className = 'auction-bid'; bid.dataset.lotId = lot.id;
    if (lot.seller === 'player') bid.textContent = `你的寄拍 · 预计实得 ${number(Math.floor(lot.current_bid * (1 - system.commission_rate)))}灵石`;
    else if (lot.current_bidder === 'player') bid.textContent = '当前由你领拍';
    else if (lot.current_bid + lot.minimum_increment > lot.maximum_bid) bid.textContent = '已达五倍竞价上限';
    else bid.textContent = `加价至 ${number(lot.current_bid + lot.minimum_increment)}`;
    bid.dataset.auctionUnavailable = lot.seller === 'player' || lot.current_bidder === 'player' || lot.current_bid + lot.minimum_increment > lot.maximum_bid || system.spirit_stones < lot.current_bid + lot.minimum_increment ? '1' : '0';
    bid.disabled = bid.dataset.auctionUnavailable === '1';
    bid.onclick = () => mutate(`/api/games/${game.id}/auction-bid`, {lot_id:lot.id});
    row.append(info, bid); lots.appendChild(row);
  });
  const advance = $('#auction-advance-round');
  advance.textContent = Number(system.round || 0) + 1 >= Number(system.max_rounds || 1) ? '推进并完成结拍' : '推进一轮竞价';
  advance.onclick = () => mutate(`/api/games/${game.id}/auction-advance`, {});

  const attendeeSection = $('#auction-attendees-section');
  attendeeSection.classList.toggle('hidden', system.status !== 'open' || !system.at_location || entryBlocked);
  const attendees = $('#auction-attendees'); attendees.innerHTML = '';
  (system.attendees || []).forEach(npc => {
    const wrapper = document.createElement('div'); wrapper.className = 'auction-attendee-wrap';
    const row = document.createElement('div'); row.className = 'auction-attendee';
    const info = document.createElement('span'); info.textContent = `${npc.name} · ${npc.title || npc.realm_name} · 好感 ${number(npc.affinity)}`;
    const button = document.createElement('button'); button.textContent = npc.private_trade_unlocked ? '已开启私下交易' : npc.interacted ? '已交涉' : '借机交涉'; button.dataset.auctionUnavailable = npc.interacted ? '1' : '0'; button.disabled = npc.interacted;
    button.onclick = () => mutate(`/api/games/${game.id}/auction-negotiate`, {npc_id:npc.id});
    row.append(info, button); wrapper.appendChild(row);
    if (npc.private_trade_unlocked) {
      const trade = document.createElement('details'); trade.className = 'private-trade-card';
      const summary = document.createElement('summary'); summary.textContent = `与${npc.name}私下交易（可各还价一次）`; trade.appendChild(summary);
      const offers = document.createElement('div'); offers.className = 'private-trade-offers';
      (npc.trade_offers || []).forEach(offer => {
        const offerRow = document.createElement('div'); offerRow.className = 'auction-lot';
        const text = document.createElement('div'); text.innerHTML = htmlText`<b>${offer.name}</b><small>${offer.description}</small>`;
        const tools = document.createElement('span'); tools.className = 'private-trade-tools';
        const haggle = document.createElement('button'); haggle.textContent = offer.bargained ? '已还价' : '讨价'; haggle.disabled = offer.bargained || offer.sold;
        haggle.dataset.auctionUnavailable = offer.bargained || offer.sold ? '1' : '0';
        haggle.onclick = () => mutate(`/api/games/${game.id}/auction-private-bargain`, {npc_id:npc.id, side:'buy', asset_id:offer.id});
        const buy = document.createElement('button'); buy.textContent = offer.sold ? '已售' : `${number(offer.price)} 灵石`; buy.disabled = offer.sold || system.spirit_stones < offer.price;
        buy.dataset.auctionUnavailable = offer.sold || system.spirit_stones < offer.price ? '1' : '0';
        buy.onclick = () => mutate(`/api/games/${game.id}/auction-private-buy`, {npc_id:npc.id, offer_id:offer.id});
        tools.append(haggle, buy); offerRow.append(text, tools); offers.appendChild(offerRow);
      });
      trade.appendChild(offers);
      const sellForm = document.createElement('div'); sellForm.className = 'private-trade-sell';
      const select = document.createElement('select');
      (system.private_sellable_items || []).forEach(item => {
        const option = document.createElement('option'); option.value = item.id;
        const multiplier = Number(npc.sell_bargains?.[item.id] || 1);
        option.textContent = `${item.name} ×${item.quantity} · 约 ${number(Math.round(item.private_base_price * multiplier))}灵石`;
        select.appendChild(option);
      });
      const sellHaggle = document.createElement('button'); sellHaggle.textContent = '抬价';
      sellHaggle.onclick = () => select.value && mutate(`/api/games/${game.id}/auction-private-bargain`, {npc_id:npc.id, side:'sell', asset_id:select.value});
      const sell = document.createElement('button'); sell.textContent = '卖给对方';
      sell.onclick = () => select.value && mutate(`/api/games/${game.id}/auction-private-sell`, {npc_id:npc.id, item_id:select.value});
      if (!select.options.length) { sellHaggle.disabled = true; sell.disabled = true; sellHaggle.dataset.auctionUnavailable = '1'; sell.dataset.auctionUnavailable = '1'; }
      sellForm.append(select, sellHaggle, sell); trade.appendChild(sellForm);
      wrapper.appendChild(trade);
    }
    attendees.appendChild(wrapper);
  });

  const logSection = $('#auction-log-section');
  logSection.classList.toggle('hidden', system.status !== 'open' || !system.at_location);
  const logs = $('#auction-bid-logs'); logs.innerHTML = '';
  (system.bid_logs || []).slice().reverse().forEach(message => {
    const line = document.createElement('p'); line.textContent = message; logs.appendChild(line);
  });

  const black = $('#black-market-section');
  black.classList.toggle('hidden', system.status !== 'black_market' || !system.at_location);
  $('#black-market-search-form').onsubmit = event => {
    event.preventDefault();
    mutate(`/api/games/${game.id}/black-market-search`, {pattern:$('#black-market-pattern').value});
  };
  const results = $('#black-market-results'); results.innerHTML = '';
  (system.black_market_results || []).forEach(result => {
    const row = document.createElement('div'); row.className = 'auction-lot';
    const info = document.createElement('div');
    const title = document.createElement('b'); title.textContent = `${result.kind === 'technique' ? '《' : ''}${result.name}${result.kind === 'technique' ? '》' : ''}`;
    const detail = document.createElement('small'); detail.textContent = `${result.tier_name} · ${result.description}`; info.append(title, detail);
    const buy = document.createElement('button'); buy.textContent = `${number(result.price)} 灵石`; buy.dataset.auctionUnavailable = system.spirit_stones < result.price ? '1' : '0'; buy.disabled = buy.dataset.auctionUnavailable === '1';
    const quantity = document.createElement('input'); quantity.type='number'; quantity.min='1'; quantity.max='999'; quantity.step='1'; quantity.value='1'; quantity.setAttribute('aria-label',`${result.name}购买数量`); quantity.style.width='5em';
    const updatePrice=()=>{const count=Number(quantity.value);const valid=Number.isInteger(count)&&count>=1&&count<=999;buy.textContent=`购买 · ${number(result.price*(valid?count:0))} 灵石`;buy.dataset.auctionUnavailable=valid&&system.spirit_stones>=result.price*count?'0':'1';buy.disabled=buy.dataset.auctionUnavailable==='1';};quantity.oninput=updatePrice;updatePrice();
    buy.onclick = () => mutate(`/api/games/${game.id}/black-market-buy`, {result_id:result.id,quantity:Number(quantity.value)});
    row.append(info, quantity, buy); results.appendChild(row);
  });
  const sellables = $('#black-market-sellables'); sellables.innerHTML = '';
  [...(system.black_market_sellable_items || []).map(item => ({...item, kind:'item'})), ...(system.black_market_sellable_puppets || []).map(item => ({...item, kind:'puppet'})), ...(system.black_market_sellable_talismans || []).map(item=>({...item,kind:'talisman',black_market_price:item.price}))].forEach(asset => {
    const button = document.createElement('button');
    button.textContent = `出手${asset.name}${asset.quantity ? ` ×1/${asset.quantity}` : ''}${asset.black_market_price ? ` · ${number(asset.black_market_price)}灵石` : ''}`;
    button.onclick = () => mutate(`/api/games/${game.id}/black-market-sell`, {kind:asset.kind, asset_id:asset.id});
    sellables.appendChild(button);
  });
  $('#black-market-leave').onclick = () => mutate(`/api/games/${game.id}/black-market-leave`, {});
}

function meter(id, value, maximum, intrinsic) {
  const current = Math.max(0, Number(value));
  if (intrinsic) {
    const bar = document.querySelector(`#${id}-bar`);
    bar.style.setProperty('--intrinsic-share', `${intrinsic.share * 100}%`);
    bar.title = `本源 ${number(intrinsic.current)} / ${number(intrinsic.maximum)}；深色段为本源`;
  }
  $(`#${id}-text`).textContent = `${number(current)} / ${number(maximum)}`;
  $(`#${id}-bar`).style.width = `${Math.min(100, current / maximum * 100)}%`;
}

function renderQiMastery(masteries, efficiencies) {
  const list = $('#qi-mastery'); list.innerHTML = '';
  masteries.forEach(entry => {
    const row = document.createElement('div'); row.className = 'qi-mastery-item'; row.dataset.source = entry.source;
    const heading = document.createElement('div');
    const name = document.createElement('b'); name.textContent = `${entry.name} Lv.${entry.level}`;
    const progress = document.createElement('span'); progress.textContent = `${number(entry.level_experience)} / ${number(entry.next_level_experience)}`;
    const meter = document.createElement('div'); meter.className = 'qi-mini-meter';
    const fill = document.createElement('i'); fill.style.width = `${Math.min(100, entry.level_experience / Math.max(1, entry.next_level_experience) * 100)}%`;
    meter.appendChild(fill); heading.append(name, progress); row.append(heading, meter);
    row.title = `累计经验 ${number(entry.experience)}；当前地图获取效率 ×${Number(efficiencies[entry.source] || 0).toFixed(2)}`;
    list.appendChild(row);
  });
}

function renderArtSkills(skills) {
  const list = $('#art-mastery'); list.innerHTML = '';
  skills.forEach(skill => {
    const row = document.createElement('div'); row.className = 'art-mastery-item';
    const heading = document.createElement('div');
    const name = document.createElement('b'); name.textContent = `${skill.name} Lv.${skill.level}`;
    const progress = document.createElement('span'); progress.textContent = `${number(skill.level_experience)} / ${number(skill.next_level_experience)}`;
    const meter = document.createElement('div'); meter.className = 'qi-mini-meter';
    const fill = document.createElement('i'); fill.style.width = `${Math.min(100, skill.level_experience / Math.max(1, skill.next_level_experience) * 100)}%`;
    meter.appendChild(fill); heading.append(name, progress); row.append(heading, meter);
    row.title = `累计${skill.name}经验 ${number(skill.experience)}`;
    list.appendChild(row);
  });
}

function renderSpiritField(field) {
  $('#spirit-field-summary').textContent = `${number(field.reclaimed_qing || 0)}/${number(field.max_qing || 0)} 顷`;
  $('#spirit-field-note').textContent = field.reclaimed_qing
    ? `已有 ${field.free_qing} 顷空闲。按数量级向下取整：201 年记作 200 年，2,001 年记作 2,000 年；品质依灵田、作物与养护条件结算。`
    : '尚未开垦。开垦只消耗灵石，视为瞬间完成，不推进任何时间单位。';
  if (field.local_available === false) $('#spirit-field-note').textContent = '灵田留在原界面或空间实例，返回后可继续操持。';
  const plots = $('#spirit-field-plots'); plots.innerHTML = '';
  for (let index = 0; index < Number(field.max_qing || 0); index += 1) {
    const crop = (field.plots || []).find(entry => Number(entry.slot) === index);
    const row = document.createElement('div'); row.className = `spirit-crop-tile${crop?.best ? ' best' : ''}${index >= field.reclaimed_qing ? ' locked' : ''}`;
    const tileNo = document.createElement('i'); tileNo.textContent = `${index + 1}`; row.appendChild(tileNo);
    if (index >= field.reclaimed_qing) {
      const locked = document.createElement('b'); locked.textContent = '荒地'; row.appendChild(locked);
      const detail = document.createElement('small'); detail.textContent = index === field.reclaimed_qing && field.can_reclaim ? `${number(field.reclaim_cost)} 灵石 · 瞬间完成` : '须依次开垦'; row.appendChild(detail);
      if (index === field.reclaimed_qing && field.can_reclaim) {
        const reclaim = document.createElement('button'); reclaim.textContent = '开垦此顷';
        reclaim.disabled = field.spirit_stones < field.reclaim_cost; reclaim.dataset.actionUnavailable = reclaim.disabled ? '1' : '0';
        reclaim.onclick = () => mutate(`/api/games/${game.id}/spirit-field-reclaim`, {}); row.appendChild(reclaim);
      }
      plots.appendChild(row); continue;
    }
    if (!crop) {
      const empty = document.createElement('b'); empty.textContent = '空闲沃土'; row.appendChild(empty);
      const seed = document.createElement('select');
      (field.seeds || []).forEach(entry => {
        const option = document.createElement('option'); option.value = entry.plant_id; option.textContent = `${entry.name}种 ×${entry.quantity}`; seed.appendChild(option);
      });
      const plant = document.createElement('button'); plant.textContent = '播种'; plant.disabled = !seed.options.length;
      plant.dataset.actionUnavailable = plant.disabled ? '1' : '0';
      plant.onclick = () => seed.value && mutate(`/api/games/${game.id}/spirit-field-plant`, {plant_id:seed.value, slot:index});
      row.append(seed, plant); plots.appendChild(row); continue;
    }
    const info = document.createElement('div');
    const title = document.createElement('b'); title.textContent = crop.name;
    const detail = document.createElement('small'); detail.textContent = `实龄 ${number(crop.growth_years)} 年 → 采收记 ${number(crop.display_years)} 年 · 品质 ${percent(crop.quality)} · 最佳 ${number(crop.optimal_years)} 年${crop.best ? ' · 正当药龄' : ''}`;
    info.append(title, detail);
    const tools = document.createElement('div'); tools.className = 'spirit-crop-tools';
    const amount = document.createElement('input'); amount.type = 'number'; amount.min = Math.ceil(field.irrigation_min_mp); amount.max = Math.floor(Math.min(field.irrigation_max_mp, field.mp)); amount.value = Math.max(Number(amount.min), Math.min(Number(amount.max), Math.round(field.max_mp * .12))); amount.title = `投入越多催熟越快；本境界投入全部最大 MP 约等效 ${number(field.irrigation_years_at_full_mp)} 年`;
    const booster = document.createElement('select');
    const noBooster = document.createElement('option'); noBooster.value = ''; noBooster.textContent = crop.requires_booster && !crop.booster_unlocked ? '须选造化灵液' : '不使用培育物'; booster.appendChild(noBooster);
    (field.boosters || []).forEach(entry => { const option = document.createElement('option'); option.value = entry.id; option.textContent = `${entry.name} ×${entry.quantity}`; booster.appendChild(option); });
    const water = document.createElement('button'); water.textContent = '灌溉催熟'; water.disabled = field.mp < field.irrigation_min_mp || (crop.requires_booster && !crop.booster_unlocked && !(field.boosters || []).length);
    water.dataset.actionUnavailable = water.disabled ? '1' : '0';
    water.onclick = () => mutate(`/api/games/${game.id}/spirit-field-irrigate`, {plot_id:crop.id, mp_amount:Number(amount.value), booster_id:booster.value});
    const harvest = document.createElement('button'); harvest.textContent = '采收'; harvest.disabled = !crop.can_harvest;
    harvest.dataset.actionUnavailable = harvest.disabled ? '1' : '0';
    harvest.onclick = () => mutate(`/api/games/${game.id}/spirit-field-harvest`, {plot_id:crop.id});
    tools.append(amount, booster, water, harvest); row.append(info, tools); plots.appendChild(row);
  }
  if (field.local_available === false) plots.querySelectorAll('button, input, select').forEach(control => {
    control.disabled = true; control.dataset.actionUnavailable = '1';
  });
  const alchemy = field.alchemy || {};
  const target = $('#alchemy-target'); const previousTarget = target.value; target.innerHTML = '';
  (alchemy.targets || []).forEach(entry => { const option = document.createElement('option'); option.value = entry.id; option.textContent = `${entry.tier}阶 · ${entry.name}`; target.appendChild(option); });
  if ([...target.options].some(option => option.value === previousTarget)) target.value = previousTarget;
  const materials = $('#alchemy-materials'); materials.innerHTML = '';
  (alchemy.materials || []).forEach(item => {
    const label = document.createElement('label'); label.textContent = `${item.name}（品质 ${percent(item.quality)}，有 ${item.quantity}）`;
    const input = document.createElement('input'); input.type = 'number'; input.min = '0'; input.max = item.quantity; input.value = '0'; input.dataset.itemId = item.id;
    label.appendChild(input); materials.appendChild(label);
  });
  let recipeHint = $('#alchemy-recipe-hint');
  if (!recipeHint) { recipeHint = document.createElement('p'); recipeHint.id = 'alchemy-recipe-hint'; target.after(recipeHint); }
  const showRecipe = () => {
    const entry = (alchemy.targets || []).find(row => row.id === target.value);
    recipeHint.textContent = entry?.input_names ? `同阶配方：${entry.input_names}。须完整投入。` : '普通旧丹方可选药材，品质与数量影响成功率。';
  };
  target.onchange = showRecipe; showRecipe();
  const refine = $('#alchemy-refine'); refine.disabled = !target.options.length || !(alchemy.materials || []).length;
  refine.dataset.actionUnavailable = refine.disabled ? '1' : '0';
  refine.onclick = () => {
    const selected = [...materials.querySelectorAll('input')].map(input => ({item_id:input.dataset.itemId, quantity:Number(input.value || 0)})).filter(row => row.quantity > 0);
    if (!selected.length) return toast('至少投入一株药材');
    mutate(`/api/games/${game.id}/alchemy`, {target_item_id:target.value, materials:selected});
  };
}

function renderInventory(items) {
  window.PixelInventory?.reset();
  const list = $('#inventory-list'); list.innerHTML = '';
  if (!items.length) { list.innerHTML = '<p class="empty">袖中空空，唯有清风。</p>'; window.PixelInventory?.render(game); return; }
  const definitions = [
    ['功法传承玉简', item => item.tags?.some(tag=>['technique_manual','universal_manual','dungeon_manual'].includes(tag)) || !!item.technique_id],
    ['丹药与突破材料', item => item.breakthrough_bonus > 0 || item.tags?.includes('pill') || item.tags?.includes('breakthrough')],
    ['灵植与种子', item => item.tags?.includes('spirit_plant') || item.tags?.includes('seed')],
    ['灵根法门', item => item.tags?.includes('root_manual')],
    ['秘法传承', item => item.tags?.includes('secret_art_manual')],
    ['法宝与装备', item => item.combat_bonus > 0 || item.tags?.includes('artifact') || item.tags?.includes('equipment')],
    ['灵石与货币', item => item.tags?.includes('currency')],
    ['剧情信物', item => item.tags?.some(tag => ['story', 'key', 'contract'].includes(tag))],
    ['材料与杂物', () => true],
  ];
  const groups = new Map(definitions.map(([name]) => [name, []]));
  items.forEach(item => groups.get(definitions.find(([, match]) => match(item))[0]).push(item));
  groups.forEach((groupItems, categoryName) => {
    if (!groupItems.length) return;
    const section = document.createElement('section'); section.className = 'inventory-category';
    const heading = document.createElement('h3'); heading.textContent = `${categoryName} · ${groupItems.length}`; section.appendChild(heading);
    groupItems.forEach(item => {
    const artifact = item.crafted_artifact_id
      ? (game?.crafting_system?.artifacts || []).find(entry => entry.id === item.crafted_artifact_id)
      : null;
    const row = document.createElement('div'); row.className = `item${item.is_natal_artifact ? ' natal-artifact-item' : ''}${artifact ? ' crafted-artifact-item' : ''}`;
    row.dataset.itemId = item.id;
    const text = document.createElement('span');
    const name = document.createElement('b'); name.textContent = `${item.is_natal_artifact || artifact?.is_natal ? '本命 · ' : ''}${item.name} × ${item.quantity}`;
    const effect = document.createElement('small'); effect.textContent = (item.description || '可用于特定事件。') + (item.damage_profile ? ' · 攻击属性 '+damageText(item.damage_profile) : '');
    if (artifact?.tianji) {
      const limit = artifact.world_combat_power_cap == null ? '当前界面完全解放' : `当前界面单件上限 ${number(artifact.world_combat_power_cap)}`;
      effect.textContent += ` 原始战力 ${number(artifact.raw_combat_power)}；${limit}，实际生效 ${number(artifact.effective_combat_power)}。Buff 与其他属性不受此战力上限影响。`;
    }
    text.append(name, effect); row.appendChild(text);
    if (item.tags?.includes('universal_manual') && Number(item.technique_level || 1) < 9) {
      const level=Number(item.technique_level || 1), merge=document.createElement('button');
      merge.className='technique-merge';merge.textContent=`合成 Lv.${level+1}（2→1）`;
      merge.dataset.available=item.quantity>=2?'1':'0';
      merge.disabled=busy||item.quantity<2||!!game.pending_event||!game.player.alive;
      merge.title=`消耗两份 Lv.${level} 万能玉简`;
      merge.onclick=()=>mutate(`/api/games/${game.id}/technique-manual-merge`,{technique_id:item.id,level});
      row.appendChild(merge);
    }
    if (item.technique_id) {
      const known = (game?.player?.known_techniques || []).find(art => art.id === item.technique_id);
      const manualLevel = Number(item.technique_level || 1);
      const levelMatches = Boolean(known && known.level === manualLevel);
      const upgrade = document.createElement('button'); upgrade.className = 'technique-upgrade';
      const upgradeAvailable = Boolean(known && levelMatches && known.level < known.max_level);
      upgrade.textContent = known?.level >= known?.max_level ? '功法已满级' : levelMatches ? `升级至 Lv.${manualLevel + 1}` : '等级不符';
      upgrade.dataset.available = upgradeAvailable ? '1' : '0';
      upgrade.disabled = busy || !upgradeAvailable || !!game.pending_event || !game.player.alive;
      upgrade.title = !known ? '尚未掌握这部功法' : levelMatches ? `消耗一份同名 Lv.${manualLevel} 玉简` : `当前功法为 Lv.${known.level}，需要同名 Lv.${known.level} 玉简`;
      upgrade.onclick = () => mutate(`/api/games/${game.id}/technique-upgrade`, {technique_id:item.technique_id});
      row.appendChild(upgrade);
      if (manualLevel < 9) {
        const merge = document.createElement('button'); merge.className = 'technique-merge';
        merge.textContent = `二合一 → Lv.${manualLevel + 1}`;
        merge.dataset.available = item.quantity >= 2 ? '1' : '0';
        merge.disabled = busy || merge.dataset.available !== '1' || !!game.pending_event || !game.player.alive;
        merge.title = item.quantity < 2 ? `还需 ${2 - item.quantity} 份同名同级玉简` : `消耗两份 Lv.${manualLevel} 玉简`;
        merge.onclick = () => mutate(`/api/games/${game.id}/technique-manual-merge`, {technique_id:item.technique_id, level:manualLevel});
        row.appendChild(merge);
      }
    }
    if (artifact) {
      const tools = document.createElement('div'); tools.className = 'crafted-artifact-tools';
      const natal = document.createElement('button'); natal.textContent = artifact.is_natal ? '解除本命' : '炼为本命';
      const natalOccupied = Boolean(game?.natal_artifact?.bound && !artifact.is_natal);
      const natalUnavailable = natalOccupied || game?.natal_artifact?.operation_available === false;
      natal.disabled = natalUnavailable; natal.dataset.craftingUnavailable = natalUnavailable ? '1' : '0';
      if (!natalOccupied && natalUnavailable) natal.title = '结丹期且无待处理事件或监禁时方可操作本命法宝';
      if (natalOccupied) natal.title = `已有本命法宝“${game.natal_artifact.name}”，不能重复认主`;
      natal.onclick = () => openGameConfirm({title:artifact.is_natal ? '解除本命' : '本命认主', body:artifact.is_natal ? `确认解除“${artifact.name}”的本命关系？法宝仍会留在包裹并继续生效，已镶材料会全部退回，温养等级清除；损耗本源，下次修为突破概率降低10个百分点（重复移除累加）。` : `确认将“${artifact.name}”纳入本命法宝系统？认主后可在“本命”界面温养升级并镶嵌材料。`, confirmText:'确认', onConfirm:()=>mutate(`/api/games/${game.id}/crafted-artifact`, {artifact_id:artifact.id, action:artifact.is_natal ? 'unbind_natal' : 'natal'})});
      tools.appendChild(natal);
      if (artifact.tianji) {
        const active=document.createElement('button'); active.textContent=artifact.equipped?'卸下神机位':'设为当前神机';
        active.onclick=()=>mutate(`/api/games/${game.id}/crafted-artifact`,{artifact_id:artifact.id,action:artifact.equipped?'unequip':'equip'});
        tools.appendChild(active);
      } else {
        const sell = document.createElement('button'); sell.textContent = `坊市出售 · ${number(Math.round(artifact.anchor_value * .55))}`;
        sell.disabled = Boolean(artifact.is_natal) || game?.crafting_system?.market_available === false;
        sell.dataset.marketSale = '1'; sell.dataset.craftingUnavailable = sell.disabled ? '1' : '0';
        sell.onclick = () => openGameConfirm({title:'出售唯一法宝实例', body:`确认出售“${artifact.name}”？成交后该实例将永久离开包裹，不能赎回。`, confirmText:'确认出售', onConfirm:()=>mutate(`/api/games/${game.id}/crafted-artifact`, {artifact_id:artifact.id, action:'sell'})});
        tools.appendChild(sell);
      }
      if (!artifact.tianji && game?.crafting_system?.auction_available && !artifact.is_natal) {
        const start = document.createElement('input'); start.type = 'number'; start.min = String(Math.ceil(artifact.anchor_value * .25)); start.max = String(Math.floor(artifact.anchor_value * 5)); start.value = String(Math.round(artifact.anchor_value * .8)); start.title = '寄拍起拍价';
        const consign = document.createElement('button'); consign.textContent = '寄拍'; consign.onclick = () => mutate(`/api/games/${game.id}/crafted-artifact`, {artifact_id:artifact.id, action:'consign', start_price:Number(start.value || 0)});
        tools.append(start, consign);
      }
      row.appendChild(tools);
    }
    const trialRecovery = (item.trial_restore_hp > 0 || item.trial_restore_mp > 0) && game.trial?.active;
    const specialPlantUse = (item.plant_id === 'mystic_heaven_vine' && item.plant_years >= 10000) || (item.plant_id === 'nebula_manjushaka' && item.plant_years >= 5000);
    const guixuUse = item.tags?.includes('guixu_consumable') || (item.tags?.includes('guixu_tide') && item.tags?.includes('spirit_plant'));
    const economicMedicine = (item.tags || []).some(tag => ['economic_use:healing','economic_use:cultivation','economic_use:longevity'].includes(tag));
    const economicCore = item.tags?.includes('economic_raw') && (item.tags || []).some(t=>t.startsWith('economic_role:core_'));
    const economicTalisman = item.tags?.includes('economic_use:talisman');
    const normalUse = item.tags?.includes('dungeon_medicine') || item.tags?.includes('dungeon_restorative') || economicMedicine || economicCore || economicTalisman || item.id === 'qilin_blessing_elixir' || item.id === 'healing_pill' || !!item.root_grant || item.breakthrough_bonus > 0 || item.conception_bonus > 0 || item.permanent_intrinsic_hp_bonus > 0 || item.permanent_intrinsic_mp_bonus > 0 || specialPlantUse || guixuUse;
    if (item.tags?.includes('secret_art_manual')) {
      const browse=document.createElement('button');browse.textContent='参阅秘法';
      browse.onclick=()=>{window.SecretArtPanel?.select(item.tags.find(t=>t.startsWith('secret_art:')).slice(11));window.UtilityPanels?.open('secret-art');};
      row.appendChild(browse);
    }
    if (item.tags?.includes('dungeon_manual')) {
      const manual=game.dungeons?.manuals.find(m=>'MANUAL_DUNGEON_'+m.id===item.id);
      if(manual){
        effect.textContent=`${manual.grade} · ${manual.fused?'合练真传':'功法传承'} · Lv.${manual.level}。${manual.description}`;
        const learn=document.createElement('button');learn.textContent='研习传承';learn.className='dungeon-manual-learn';
        learn.dataset.dungeonAction='learn';learn.dataset.enabled=String(manual.can_learn);
        learn.disabled=busy||!manual.can_learn;learn.title=manual.learn_reason||'研习行囊中的传承原件';
        learn.onclick=()=>mutate(`/api/games/${game.id}/dungeon-action`,{action:'learn',manual_id:manual.id});row.appendChild(learn);
      }
      const browse=document.createElement('button');browse.textContent='参阅所得传承';
      browse.onclick=()=>window.UtilityPanels.open('dungeon');row.appendChild(browse);
    }
    if (!artifact && (trialRecovery || (normalUse && !game.pending_event)) && game.player.alive) {
      const use = document.createElement('button'); use.className = 'item-use'; use.textContent = '服用';
      if (economicTalisman) use.textContent = '收入符箓';
      if (item.tags?.includes('guixu_tide') && item.tags?.includes('spirit_plant')) use.textContent = '炼化';
      if (item.root_grant) use.textContent = '参悟';
      if (specialPlantUse) { use.textContent = '使用'; use.dataset.fieldOperation = '1'; use.onclick = () => mutate(`/api/games/${game.id}/spirit-plant-use`, {item_id:item.id}); }
      const ghostBreakthroughPill = Boolean(game.ghost_system?.available && item.breakthrough_bonus > 0);
      if (ghostBreakthroughPill) {
        use.textContent = '鬼修不可用';
        use.disabled = true;
        use.dataset.itemUnavailable = '1';
        use.title = '阴魂不受血肉丹火重塑；鬼修只能通过轮回经验提高正常修为突破率';
      }
      use.dataset.allowDuringTrial = trialRecovery ? '1' : '0';
      if (!specialPlantUse && !ghostBreakthroughPill) use.onclick = () => mutate(`/api/games/${game.id}/use-item`, {item_id:item.id});
      row.appendChild(use);
    }
      section.appendChild(row);
    });
    list.appendChild(section);
  });
  window.PixelInventory?.render(game);
}

function renderDemonicSystem(system) {
  $('#puppet-capacity').textContent = `神识容量 ${system.used || 0}/${system.capacity || 0}`;
  $('#devour-bonus').textContent = `当前吞噬突破加成 ${percent(system.breakthrough_bonus || 0)}`;
  $('#puppet-time-note').textContent = system.time_behavior || '';
  const captiveList = $('#captive-list'); captiveList.innerHTML = '';
  (system.prisoners || []).forEach(person => {
    const row = document.createElement('div'); row.className = 'captive-row';
    row.innerHTML = htmlText`<b>${person.name}</b><small>${person.gender_name || '性别未明'} · ${person.realm_name || `境界 ${person.realm_index}`} · ${person.path_name || person.path} · 战力 ${number(person.combat_power)} · 好感 ${number(person.affinity || 0)}</small>`;
    const tools = document.createElement('div'); tools.className = 'captive-tools';
    const actions = [['release','释放'],['torture','拷打']];
    if (game?.soul?.mode === '神游') actions.push(['possess','夺舍']);
    if (system.is_demonic) actions.push(['corpse','直接炼化'],['living','种下标记']);
    if (person.can_recruit_concubine) actions.push(['concubine','纳为侍妾']);
    actions.forEach(([action,label]) => {
      const button = document.createElement('button'); button.textContent = label; button.className = action === 'corpse' ? 'danger' : '';
      if (action === 'possess') { button.dataset.unavailable = person.can_possess ? '0' : '1'; button.disabled = busy || !person.can_possess; button.title = person.possession_reason || '夺舍失败将魂飞魄散'; }
      button.onclick = () => mutate(`/api/games/${game.id}/${action === 'concubine' ? 'concubine-action' : 'captive-action'}`, {target_id:person.id, action:action === 'concubine' ? 'recruit' : action}); tools.appendChild(button);
    });
    tools.appendChild(violenceButton("captive", person, "处死"));
    row.appendChild(tools); appendTraining(row, person, 'prisoner'); if(person.portrait)window.NpcArt?.avatar(row,person.portrait,true); else window.NpcArt?.traits(row,person); captiveList.appendChild(row);
  });
  if (!captiveList.children.length) captiveList.innerHTML = '<p class="empty">尚未生擒任何修士。</p>';

  const puppetList = $('#puppet-list'); puppetList.innerHTML = '';
  (system.puppets || []).forEach(puppet => {
    const row = document.createElement('div'); row.className = 'puppet-row';
    const available = puppet.usable !== false;
    const control = puppet.type === 'living' ? ` · 控制度 ${number(puppet.control)}%` : '';
    const contribution = puppet.type === 'clone' ? '独立参战，不计入本体与组队战力；不占队友名额' : `${puppet.battle_contribution_mode || '战力贡献'} ${number(puppet.battle_contribution || 0)}（${percent(puppet.battle_contribution_ratio || 0)}）`;
    row.innerHTML = htmlText`<b>${puppet.type_name} · ${puppet.name}</b><small>${puppet.realm_name} · 自身战力 ${number(puppet.combat_power)} · ${contribution} · ${puppet.main_technique_name ? `主修《${puppet.main_technique_name}》` : "主修未明"}${control}</small><small>能源耐久 ${number(puppet.operating_energy || 0)}/100 · 在培养窗口更换能源；能源阶差决定消耗，仙阶能源不能用于凡阶傀儡；玩家垫付受战斗设置控制。</small><small>下次培养机缘减免 ${percent(puppet.breakthrough_bonus || 0)}${puppet.annual_opportunity ? ` · 每年机缘 +${Number(puppet.annual_opportunity).toFixed(1)}` : ''}</small>`;
    const tools = document.createElement('div'); tools.className = 'puppet-tools';

    if (!available) { const status=document.createElement('small');status.textContent='已毁坏或陨落 · 可解除';row.appendChild(status); }
    if (available && (system.pill_options || []).length && puppet.type !== 'mechanical') {
      const select = optionSelect(system.pill_options); tools.append(select, puppetButton('喂丹', puppet.id, 'pill', select));
    }
    if (available && ['living','clone'].includes(puppet.type) && (system.technique_options || []).length) {
      const select = optionSelect(system.technique_options); tools.append(select, puppetButton('更换功法', puppet.id, 'technique', select));
    }
    if (available && system.is_demonic && puppet.type === 'living') tools.appendChild(puppetButton(`加固控制（${number(system.control_mp_cost || 0)} MP）`, puppet.id, 'reinforce_control'));
    if (available && system.is_demonic && ['corpse','living'].includes(puppet.type)) tools.appendChild(puppetButton('吞噬', puppet.id, 'devour'));
    tools.appendChild(puppetButton('解除', puppet.id, 'dismiss'));
    const dimensions=document.createElement('small');dimensions.textContent=`${puppet.form_name ? puppet.form_name+' · ' : ''}普通炼体 ${puppet.body_training||0}/100层 · 高阶肉身 ${puppet.immortal_body_level||0}层 · 神识 ${puppet.divine_sense_rank||0}阶`;row.append(dimensions);
    row.appendChild(tools); if (available) appendTraining(row, puppet, 'puppet'); if(puppet.portrait)window.NpcArt?.avatar(row,puppet.portrait,true); else if(puppet.type==='living')window.NpcArt?.traits(row,puppet); puppetList.appendChild(row);
  });
  if (!puppetList.children.length) puppetList.innerHTML = '<p class="empty">尚无受控傀儡。</p>';

  const soulList = $('#foreign-soul-list'); soulList.innerHTML = '';
  const souls = system.foreign_souls || [];
  const activeSouls = souls.filter(soul => !soul.refined);
  const refinedSouls = souls.filter(soul => soul.refined);
  const appendSoul = (parent, soul, compact = false) => {
    const row = document.createElement('div'); row.className = 'soul-row';
    row.innerHTML = compact
      ? htmlText`<b>${soul.name}之元神</b><small>强度 ${number(soul.strength)} · 已炼化</small>`
      : htmlText`<b>${soul.name}之元神</b><small>强度 ${number(soul.strength)} · 炼化 ${number(soul.progress)}/${number(soul.required)} · 待释放突破潜力 ${percent(soul.remaining_bonus || 0)}</small>`;
    if (compact && game.asura?.available) {
      const button = document.createElement('button'); button.textContent = '提纯为精魂';
      button.onclick = () => mutate(`/api/games/${game.id}/asura`, {action:'purify', target_id:soul.id});
      row.append(button);
    }
    parent.appendChild(row);
  };
  activeSouls.forEach(soul => appendSoul(soulList, soul));
  if (refinedSouls.length) {
    const archive = document.createElement('details'); archive.className = 'soul-archive'; archive.open = true;
    const summary = document.createElement('summary'); summary.textContent = `已炼化元神 ${refinedSouls.length} 道（展开归档）`;
    const archiveList = document.createElement('div'); archiveList.className = 'soul-archive-list';
    refinedSouls.forEach(soul => appendSoul(archiveList, soul, true));
    archive.append(summary, archiveList); soulList.appendChild(archive);
  }
  if (!souls.length) soulList.innerHTML = '<p class="empty">识海中没有外来元神。</p>';
  if (system.is_demonic && system.soul_refinement_risk) {
    const risk=system.soul_refinement_risk, hint=document.createElement('p');hint.id='soul-refinement-risk';
    hint.textContent=`安全炼化名额 ${risk.safe_capacity} · 未炼化 ${risk.pending} · 超额 ${risk.excess} · 每年反噬概率 ${precisePercent(risk.annual_chance)}。已炼化元神不占名额；超额部分按指数增加风险。`;
    soulList.prepend(hint);
  }
  window.PuppetWorkshop.render(game, payload=>api(`/api/games/${game.id}/puppet-preview`, {method:'POST',body:JSON.stringify(payload)}), payload=>mutate(`/api/games/${game.id}/craft-puppet`, payload));
  $('#refine-souls').onclick = () => mutate(`/api/games/${game.id}/refine-souls`, {});
  const secludedRefine = $('#secluded-refine-souls');
  secludedRefine.classList.toggle('hidden', !system.is_demonic);
  secludedRefine.textContent = `闭关炼化（预计 ${number(system.secluded_refine_years || 0)} 年）`;
  secludedRefine.title = `一次炼化全部未净元神，不消耗机缘与 MP；耗时为正常炼化的 ${percent(system.secluded_refine_multiplier || 1.2)}。`;
  secludedRefine.onclick = () => mutate(`/api/games/${game.id}/secluded-refine-souls`, {});

  function appendTraining(parent, target, kind) {
    window.NpcDevelopment?.link(parent, target.id, kind);
  }

  function optionSelect(options) {
    const select = document.createElement('select');
    options.forEach(option => { const node = document.createElement('option'); node.value = option.id; node.textContent = option.name; select.appendChild(node); });
    return select;
  }
  function puppetButton(label, puppetId, action, select = null) {
    const button = document.createElement('button'); button.textContent = label;
    if (action === 'devour') button.className = 'danger';
    button.onclick = () => mutate(`/api/games/${game.id}/puppet-action`, {puppet_id:puppetId, action, content_id:select?.value || ''});
    return button;
  }
}

function appendTechniqueRules(parent, text) {
  if (!text) return;
  const details = document.createElement('details'); details.className = 'technique-rules';
  const summary = document.createElement('summary'); summary.textContent = '功法说明与斗法规则';
  const body = document.createElement('small'); body.textContent = text;
  details.append(summary, body); parent.append(details);
}

function renderTechniques(slots) {
  renderDuelTechniques();
  const list = $('#technique-list'); list.innerHTML = '';
  const transformationAllowed = game?.player?.path !== 'monster';
  const equippedCount = [slots.main, slots.support, slots.body, slots.divine_sense, ...(transformationAllowed ? [slots.transformation] : []), ...(slots.combat || [])].filter(Boolean).length;
  $('#equipped-technique-count').textContent = `（${equippedCount}）`;
  const add = (role, technique, activeText) => {
    if (!technique) return;
    const row = document.createElement('div'); row.className = 'technique-row';
    const name = document.createElement('b'); name.textContent = `${role} · ${technique.name} Lv.${technique.level} · ${technique.growth_name || "均衡"}倾向`;
    const effect = document.createElement('small'); effect.textContent = technique.root_requirement_met === false
      ? `灵根不符 · ${technique.affinity_requirement_display} · 当前失效` : activeText(technique);
    row.append(name, effect); list.appendChild(row);
    appendTechniqueRules(row, technique.special_effect_description);
  };
  const source = art => `${art.source_display || '灵源'}${art.environment_multiplier == null ? '' : ` · 环境 ×${Number(art.environment_multiplier).toFixed(3)}`}`;
  add('主修', slots.main, art => `${source(art)} · 启用机缘 +${percent(art.opportunity_bonus)}${art.effective_karma_multiplier !== 1 ? `，因果倍率 ×${Number(art.effective_karma_multiplier).toFixed(3)}` : ''}`);
  add('辅修', slots.support, art => `${source(art)} · 启用 HP +${percent(art.hp_bonus)}，MP +${percent(art.mp_bonus)}`);
  add('炼体', slots.body, art => `${source(art)} · 炼体突破 +${percent(art.body_breakthrough_bonus)}（适用至 ${art.body_bonus_max_layer} 层）`);
  add('神识', slots.divine_sense, art => `${source(art)} · 神识修炼 +${percent(art.divine_sense_bonus)}`);
  if (transformationAllowed) add('变身', slots.transformation, art => `容量 ${art.transformation_capacity} · 空间 ${art.transformation_space} · 战斗开始后由预案自动启用`);
  slots.combat.forEach(art => add('战斗', art, value => `${source(value)} · 门槛 ${value.combat_requirement_display}${value.combat_requirement_met ? '' : ' · 当前失效'} · 独立战斗力 +${number(value.combat_bonus)}（气环境不参与）`));
  if (!slots.main) addEmpty('主修');
  if (!slots.support) addEmpty('辅修');
  if (!slots.body) addEmpty('炼体');
  if (!slots.divine_sense) addEmpty('神识');
  if (transformationAllowed && !slots.transformation) addEmpty('变身');
  if (!slots.combat.length) addEmpty('战斗');
  function addEmpty(role) {
    const row = document.createElement('div'); row.className = 'technique-row';
    row.innerHTML = htmlText`<b>${role} · 空</b><small>需要通过事件与机缘获得功法</small>`;
    list.appendChild(row);
  }
}

function renderDuelTechniques() {
  const panel = $('#duel-technique-panel'); panel.replaceChildren();
  const state = game?.player?.duel_techniques || {limit:7, selected:[], candidates:[]};
  const title = document.createElement('div'); title.className = 'duel-heading';
  const label = document.createElement('b'); label.textContent = '斗法功法';
  const count = document.createElement('span'); count.textContent = `${state.selected.length} / ${state.limit}`;
  title.append(label, count);
  const hint = document.createElement('small'); hint.textContent = '在「已悟功法」中装备战斗功法，再选入斗法栏。';
  const grid = document.createElement('div'); grid.className = 'duel-slots';
  const disabled = () => busy || state.can_configure === false;
  state.selected.forEach((id, index) => {
    const art = state.candidates.find(row => row.id === id);
    const button = document.createElement('button'); button.className = 'duel-slot duel-control';
    button.dataset.duelRemove = id; button.dataset.unavailable = '0';
    button.textContent = `${index + 1} · ${art?.name || '失效功法'} ×`;
    button.title = `${art?.description || '暂无额外斗法效果'}${art?.reason ? '\n' + art.reason : ''}\n点击移出斗法`;
    button.setAttribute('aria-label', `移出斗法：${art?.name || id}`);
    button.disabled = disabled();
    button.onclick = () => mutate(`/api/games/${game.id}/equip-technique`, {technique_id:id, slot:'duel_remove'});
    grid.appendChild(button);
  });
  for (let index = state.selected.length; index < state.limit; index++) {
    const empty = document.createElement('span'); empty.className = 'duel-slot duel-empty';
    empty.textContent = `${index + 1} · 待配置`; grid.appendChild(empty);
  }
  const controls = document.createElement('div'); controls.className = 'duel-picker';
  const select = document.createElement('select'); select.id = 'duel-technique-select'; select.className = 'duel-control';
  select.setAttribute('aria-label', '从已装备战斗功法选择斗法功法');
  const placeholder = document.createElement('option'); placeholder.value = ''; placeholder.textContent = '选择已装备的战斗功法'; select.appendChild(placeholder);
  state.candidates.filter(row => !row.selected).forEach(row => {
    const option = document.createElement('option'); option.value = row.id;
    option.textContent = `${row.name} Lv.${row.level}${row.reason ? ' · ' + row.reason : ''}`;
    option.disabled = !row.active; select.appendChild(option);
  });
  const full = state.selected.length >= state.limit;
  select.dataset.unavailable = full ? '1' : '0'; select.disabled = disabled() || full;
  const add = document.createElement('button'); add.id = 'duel-technique-add'; add.className = 'duel-control';
  add.textContent = full ? '已满七部' : '选入斗法'; add.dataset.unavailable = '1'; add.disabled = true;
  const preview = document.createElement('small'); preview.className = 'duel-preview';
  select.onchange = () => {
    const art = state.candidates.find(row => row.id === select.value);
    add.dataset.unavailable = full || !art?.active ? '1' : '0';
    add.disabled = disabled() || add.dataset.unavailable === '1';
    preview.textContent = art ? (art.description || '仅提供属性加成。') : '';
  };
  add.onclick = () => mutate(`/api/games/${game.id}/equip-technique`, {technique_id:select.value, slot:'duel'});
  controls.append(select, add); panel.append(title, hint, grid, controls, preview);
}

const damageNames = {physical:'物理',metal:'金',wood:'木',water:'水',fire:'火',earth:'土',yin:'阴',yang:'阳',wind:'风',thunder:'雷'};
function damageText(profile) {
  return Object.entries(profile || {}).map(([key,share]) => damageNames[key] + ' ' + percent(share)).join('、');
}
function renderPersonalTraits(p, data) {
  const host = document.querySelector('#personal-traits');
  if (!host) return;
  host.replaceChildren();
  const info = p.attribute_setup || {};
  window.PersonPages.combat(p, damageNames, percent);
  const wards = document.querySelector('#profile-wards');
  wards.replaceChildren();
  const post = (action,key) => mutate('/api/games/'+data.id+'/trait-config',{action,key,expected_revision:data.updated_at});
  const disabled = !!(data.pending_event || data.active_trial || !p.alive || p.imprisonment || p.ghost_captor);
  const button = (target,text,fn) => {
    const b=document.createElement('button'); b.textContent=text; b.disabled=disabled; b.onclick=fn; target.append(b);
  };
  const sourceName = key => p.artifact_source_names?.[key] || (p.known_techniques || []).find(b=>b.id===key)?.name || ({'light:kan':'坎道玄光','light:li':'离上朱光','light:qian':'乾古素光'}[key]) || (key === '先天' ? '先天' : '传承');
  if (!(p.traits || []).length) host.append('暂无特质');
  for (const t of p.traits || []) {
    const row=document.createElement('div');
    const name=document.createElement('strong'); name.textContent=t.rarity+' · '+t.name+' Lv.'+t.level;
    name.textContent+=' · '+t.family;
    name.className='trait-grade-'+({'绿':'green','蓝':'blue','紫':'purple','橙':'orange'}[t.rarity]);
    row.className='profile-trait';
    const effect=document.createElement('p'); effect.textContent=t.effect;
    const sources=document.createElement('small'); sources.textContent='来源 · '+t.sources.map(sourceName).join('、');
    row.append(name,effect,sources); row.title=sources.textContent;
    button(row,'洗去',()=>{if(window.confirm('洗去「'+t.name+'」？'+(t.sources.includes('先天')?'先天来源无法重抽。':'功法大成可重炼，法宝来源须再次持有参悟。'))) post('wash',t.id);});
    host.append(row);
  }
  for (const source of p.refinable_sources || []) {
    const name=sourceName(source);
    button(host,'重炼 · '+name,()=>post('refine',source));
  }
  GameUi.traitStudy(host, p.trait_study, disabled, key => post('study',key));
  function selector(action,title,values,current) {
    if (!values?.length) return;
    const label=document.createElement('label'), select=document.createElement('select');
    label.append(title,select); select.disabled=disabled;
    for (const key of values) select.add(new Option(damageNames[key],key));
    select.value=current; select.onchange=()=>post(action,select.value); wards.append(label);
  }
  selector('ward','护身属性',info.wards,info.ward);
  if (info.traits?.includes('five_flame')) selector('flame','五行之焰',['metal','wood','water','fire','earth'],info.flame);
}

function renderKnownTechniques(techniques) {
  const list = $('#known-technique-list'); list.innerHTML = '';
  $('#known-technique-count').textContent = `（${techniques.length}）`;
  if (!techniques.length) { list.innerHTML = '<p class="empty">尚无可配置功法。</p>'; return; }
  techniques.forEach(art => {
    const row = document.createElement('div'); row.className = 'known-technique';
    const info = document.createElement('div'); const name = document.createElement('b'); name.textContent = `${art.name} Lv.${art.level} · ${art.growth_name || "均衡"}倾向 · ${art.category_name || '修仙'} · 灵根要求 ${art.element_name}`;
    const sourceText = art.source_display || '灵源';
    const detail = document.createElement('small'); detail.textContent = art.category === 'body'
      ? `${sourceText} · 炼体突破 +${percent(art.body_breakthrough_bonus)}（至 ${art.body_bonus_max_layer} 层） · 炼体栏修习`
      : art.category === 'divine_sense'
        ? `${sourceText} · 神识修炼 +${percent(art.divine_sense_bonus)} · 当前环境倍率参与神识经验计算`
      : art.category === 'transformation'
        ? `变身容量 ${art.transformation_capacity} · 战斗空间 ${art.transformation_space} · 形态由真灵素材独立解锁`
      : `${sourceText} · 战斗门槛 ${art.combat_requirement_display}${art.required_body_training ? ` · 炼体门槛 ${art.required_body_training} 层${art.body_requirement_met ? '' : '（未满足）'}` : ''}${art.requires_immortal_power ? ` · 仙灵力消耗 ${percent(art.immortal_power_cost)}` : ''} · 机缘 +${percent(art.opportunity_bonus)} · HP +${percent(art.hp_bonus)} · MP +${percent(art.mp_bonus)} · 战力 +${number(art.combat_bonus)}`;
    detail.textContent += " · 攻击属性 " + damageText(art.damage_profile);
    if (art.mastery_preview) detail.textContent += " · " + art.mastery_preview;
    info.append(name, detail);
    appendTechniqueRules(info, art.special_effect_description);
    if (art.next_level_gains) {
      const gains = art.next_level_gains;
      const growth = document.createElement('small'); growth.className = 'technique-growth';
      const common = `机缘 +${percent(gains.opportunity_bonus)} · HP +${percent(gains.hp_bonus)} · MP +${percent(gains.mp_bonus)} · 战力 +${number(gains.combat_bonus)}`;
      const specialty = art.category === 'body' ? `炼体突破 +${percent(gains.body_breakthrough_bonus)}`
        : art.category === 'divine_sense' ? `神识修炼 +${percent(gains.divine_sense_bonus)}`
        : art.category === 'transformation' ? `容量 +${gains.transformation_capacity} · 空间 +${gains.transformation_space}` : common;
      growth.textContent = `下一级增益：${specialty}`; info.append(growth);
    }
    row.appendChild(info);
    const buttons = document.createElement('div'); buttons.className = 'technique-equip-buttons';
    const slotChoices = art.category === 'body' ? [['body','体']] : art.category === 'divine_sense' ? [['divine_sense','识']] : art.category === 'transformation' ? (game.player.path === 'monster' ? [] : [['transformation','变']]) : [['main','主'],['support','辅'],['combat','战']];
    slotChoices.forEach(([slot,label]) => {
      const button = document.createElement('button'); button.className = 'technique-equip'; button.textContent = label;
      if (slot === 'main' && art.id === game.tutorial?.guide.art?.id) button.dataset.guideEquip = art.id;
      const eligible = art.compatible && (slot !== 'combat' || art.combat_requirement_met);
      button.dataset.compatible = eligible ? '1' : '0';
      button.title = art.requires_immortal_power && !art.immortal_power_met
        ? '尚未完成仙灵力转化'
        : art.required_body_training && !art.body_requirement_met ? `肉身不足：需要炼体${art.required_body_training}层`
        : slot === 'combat' && !art.combat_requirement_met ? `气等级不足：${art.combat_requirement_display}` : '';
      button.disabled = busy || !eligible || !!game.pending_event || !!game.trial?.active || !game.player.alive;
      button.onclick = () => mutate(`/api/games/${game.id}/equip-technique`, {technique_id:art.id, slot});
      buttons.appendChild(button);
    });
    const upgrade = document.createElement('button'); upgrade.className = 'technique-upgrade';
    upgrade.textContent = art.level >= art.max_level ? '已满级' : `升级 · ${art.upgrade_copies ? "传承玉简" : "万能玉简"}`;
    if(art.doctrine_fusion && art.level < art.max_level)upgrade.textContent='前往道统参悟';
    upgrade.dataset.available = art.can_upgrade ? '1' : '0';
    upgrade.disabled = busy || !art.can_upgrade || !!game.pending_event || !game.player.alive || game.dungeons?.manuals.some(m=>m.id===art.id&&m.study);
    upgrade.title = art.level >= art.max_level
      ? `最高等级 Lv.${art.max_level}`
      : art.upgrade_copies ? `消耗一份《${art.name}》Lv.${art.level} 传承玉简，提升至 Lv.${art.level + 1}` : `消耗 ${art.universal_name} ×${art.universal_cost}（持有 ${art.universal_copies || 0}），或同名 Lv.${art.level} 传承玉简 ×1`;
    upgrade.onclick = () => mutate(`/api/games/${game.id}/technique-upgrade`, {technique_id:art.id});
    if(art.doctrine_fusion && art.level < art.max_level){
      upgrade.disabled=busy||!!game.pending_event||!game.player.alive||game.player.world!=='celestial';
      upgrade.title='在道统界面使用仙痕参悟，无需同名玉简';
      upgrade.onclick=()=>UtilityPanels.open('doctrine');
    }
    const materials=document.createElement('small');materials.className='technique-growth';materials.textContent=`升级材料：同名 Lv.${art.level} 玉简 ${art.upgrade_copies||0} / 1 · ${art.universal_name} ${art.universal_copies||0} / ${art.universal_cost}`;if(art.level<art.max_level&&!art.doctrine_fusion)info.append(materials);
    buttons.appendChild(upgrade);
    row.appendChild(buttons); list.appendChild(row);
  });
}

function renderTransformationSystem(system) {
  UtilityPanels.schedule('transformation', () => paintTransformationSystem(system));
}

function paintTransformationSystem(system) {
  const technique = system.technique;
  $('#transformation-summary').textContent = technique
    ? `${technique.name} · ${system.stored?.length || 0}/${system.capacity} · 启用 ${system.active?.length || 0}/${system.space}`
    : '尚未配置变身功法';
  $('#transformation-note').textContent = technique
    ? `功法只提供容量与战斗空间，不再预设形态。启用顺序决定权重：${(system.stored || []).filter(form => form.active).map(form => `${form.name} ${percent(form.weight)}`).join('、') || '尚未启用'}。开战后全程自动。`
    : `先炼化真灵之血、精魄或元神解锁形态；配置变身功法后才能存放并加入自动战斗预案。${system.acquisition_hint || ''}`;
  const combined = $('#transformation-combined'); combined.innerHTML = '';
  (system.combined_stats || []).forEach(stat => {
    const row = document.createElement('div'); row.className = 'transformation-stat';
    row.innerHTML = htmlText`<span>${stat.name}</span><b>×${Number(stat.multiplier).toFixed(3)}</b>`;
    combined.appendChild(row);
  });
  const materials = $('#transformation-materials'); materials.innerHTML = '';
  (system.materials || []).forEach(material => {
    const row = document.createElement('div'); row.className = 'transformation-form transformation-material';
    const title = document.createElement('b'); title.textContent = `${material.name} ×${material.quantity}`;
    const detail = document.createElement('small');
    detail.textContent = `${material.form_name} · ${material.source_type} · 原纯度 ${finePercent(material.purity)} · 直接培养 +${finePercent(material.direct_gain)} · 两份提纯后 +${finePercent(material.purified_gain)}${material.batch_pair_bonus_active ? ` · 一键合炼每组 +${finePercent(material.batch_pair_gain)}（额外 30%）` : ''}`;
    const target = document.createElement('select'); target.setAttribute('aria-label', '选择培养属性');
    const statNames = {might:'威能', guard:'防护', mobility:'身法', sense:'神识', sustain:'续航', breach:'破法'};
    Object.entries(statNames).forEach(([id, name]) => {
      const option = document.createElement('option'); option.value = id;
      const progress = Number(material.stat_progress?.[id] || 0);
      option.textContent = `培养${name}（${percent(progress)}${progress >= 1 ? '·已圆满' : ''}）`;
      option.disabled = progress >= 1; target.appendChild(option);
    });
    const tools = document.createElement('div'); tools.className = 'transformation-form-tools';
    const absorb = document.createElement('button'); absorb.textContent = '炼化'; absorb.dataset.available = material.can_improve ? '1' : '0';
    absorb.disabled = !material.can_improve || busy || !!game.pending_event || !game.player.alive;
    absorb.onclick = () => mutate(`/api/games/${game.id}/transformation-absorb`, {item_id:material.id, stat_id:target.value});
    const purify = document.createElement('button'); purify.textContent = '两份合炼提纯'; purify.dataset.available = material.can_purify ? '1' : '0';
    purify.disabled = !material.can_purify || busy || !!game.pending_event || !game.player.alive;
    purify.onclick = () => mutate(`/api/games/${game.id}/transformation-purify`, {item_id:material.id, stat_id:target.value});
    const batchAbsorb = document.createElement('button'); batchAbsorb.textContent = '一键炼化'; batchAbsorb.dataset.available = material.can_batch_absorb ? '1' : '0';
    batchAbsorb.disabled = !material.can_batch_absorb || busy || !!game.pending_event || !game.player.alive;
    batchAbsorb.onclick = () => mutate(`/api/games/${game.id}/transformation-batch`, {item_id:material.id, stat_id:target.value, mode:'direct'});
    const batchPurify = document.createElement('button'); batchPurify.textContent = '一键合炼'; batchPurify.dataset.available = material.can_batch_purify ? '1' : '0';
    batchPurify.disabled = !material.can_batch_purify || busy || !!game.pending_event || !game.player.alive;
    batchPurify.onclick = () => mutate(`/api/games/${game.id}/transformation-batch`, {item_id:material.id, stat_id:target.value, mode:'purified'});
    tools.append(absorb, purify, batchAbsorb, batchPurify); row.append(title, detail, target, tools); materials.appendChild(row);
  });
  if (!materials.children.length) materials.innerHTML = '<p class="empty">行囊中没有真灵之血、精魄或元神。</p>';
  const stored = $('#transformation-stored'); stored.innerHTML = '';
  (system.stored || []).forEach(form => stored.appendChild(transformationFormCard(form, system, true)));
  if (!stored.children.length) stored.innerHTML = '<p class="empty">当前功法尚未存入任何变身。</p>';
  const known = $('#transformation-known'); known.innerHTML = '';
  (system.known || []).forEach(form => known.appendChild(transformationFormCard(form, system, false)));
  if (!known.children.length) known.innerHTML = '<p class="empty">没有等待存入的已悟变身。</p>';
}

function transformationFormCard(form, system, isStored) {
  const row = document.createElement('div'); row.className = `transformation-form${form.active ? ' active' : ''}`;
  const title = document.createElement('b');
  title.textContent = `${form.name} · ${form.realm_name} · 属性圆满度 ${percent(form.completion)} · 距离满属性 ${percent(form.remaining)}${form.active ? ` · 权重 ${percent(form.weight)}` : ''}`;
  const progress = document.createElement('div'); progress.className = 'transformation-progress'; progress.title = `距离满属性还有 ${percent(form.remaining)}`;
  const progressFill = document.createElement('i'); progressFill.style.width = `${Math.max(0, Math.min(100, Number(form.completion) * 100))}%`; progress.appendChild(progressFill);
  const detail = document.createElement('small'); detail.textContent = form.description;
  const statGrid = document.createElement('div'); statGrid.className = 'transformation-stat-bars';
  (form.stats || []).forEach(stat => {
    const statRow = document.createElement('div'); statRow.className = 'transformation-stat-bar';
    statRow.dataset.stat = stat.id;
    const statHead = document.createElement('div');
    const statName = document.createElement('span'); statName.textContent = stat.name;
    const statValue = document.createElement('b');
    statValue.textContent = `${percent(stat.progress)} · ×${Number(stat.multiplier).toFixed(2)} / 上限 ${Number(stat.cap).toFixed(2)}`;
    const statTrack = document.createElement('div'); statTrack.className = 'transformation-stat-track';
    const statFill = document.createElement('i');
    statFill.style.width = `${Math.max(0, Math.min(100, Number(stat.progress) * 100))}%`;
    statTrack.appendChild(statFill); statHead.append(statName, statValue); statRow.append(statHead, statTrack);
    statGrid.appendChild(statRow);
  });
  const traits = document.createElement('small'); traits.textContent = (form.traits || []).length
    ? `特质：${form.traits.map(trait => `${trait.unlocked ? '已解锁' : `需${percent(trait.required_purity)}`}·${trait.name}`).join('；')}` : '无独立特质';
  const tools = document.createElement('div'); tools.className = 'transformation-form-tools';
  const addButton = (label, action, disabled = false) => {
    const button = document.createElement('button'); button.textContent = label;
    button.dataset.available = disabled ? '0' : '1';
    button.disabled = disabled || busy || !!game.pending_event || !game.player.alive;
    button.onclick = () => mutate(`/api/games/${game.id}/transformation`, {form_id:form.id, action});
    tools.appendChild(button);
  };
  if (!isStored) {
    addButton('存入', 'store', (system.stored?.length || 0) >= system.capacity);
  } else if (form.active) {
    addButton('提高权重', 'promote', form.active_order <= 1);
    addButton('降低权重', 'demote', form.active_order >= (system.active?.length || 0));
    addButton('停用', 'deactivate');
    addButton('移除', 'remove');
  } else {
    addButton('启用', 'activate', (system.active?.length || 0) >= system.space);
    addButton('移除', 'remove');
  }
  row.append(title, progress, detail, statGrid, traits, tools);
  return row;
}

function renderSettings(settings) {
  $('#setting-economy-trust').checked=!!settings.economy_trust;
  $("#setting-silent-events").checked=!!settings.silent_events;
  $('#setting-court-election').checked=settings.court_election_popup===false;
  $('#setting-manual-combat-plan').value=settings.manual_combat_plan?'manual':'auto';
  $('#setting-puppet-supply').checked=settings.puppet_supply!==false;
  const popup = $('#setting-combat-popup');
  const achievementPopup = $('#setting-achievement-popup');
  const guixuPopup = $('#setting-guixu-popup');
  const guixuPopupRow = $('#setting-guixu-popup-row');
  const autoWar = $('#setting-auto-war');
  if (popup) popup.checked = settings.combat_popup === false;
  if (achievementPopup) achievementPopup.checked = settings.achievement_popup === false;
  if (guixuPopup) guixuPopup.checked = settings.guixu_event_popup === false;
  if (guixuPopupRow) guixuPopupRow.classList.toggle('hidden', !game?.guixu_tide?.available);
  if (autoWar) autoWar.checked = !!settings.auto_advance_player_wars;
}

function isFreeRelationship(person) {
  return person?.alive !== false && (person?.roster_state || 'active') === 'active';
}

function relationshipStateLabel(person) {
  if (person.alive === false) return '（已故）';
  if (person.roster_state === 'held') return '（受控）';
  if (person.roster_state === 'retired') return '（已离册）';
  return '';
}

function renderSocialPanels(data) {
  // Other panels can link directly to a person before this panel is first opened.
  window.NpcContacts?.update(data, payload => mutate(`/api/games/${data.id}/npc-contact`, payload));
  UtilityPanels.schedule('relationship', () => {
    const p = data.player;
    renderRelationships(p.master, p.disciples || [], p.disciple_requests || [], p.inventory || [], p.known_techniques || []);
    renderDaoCompanion(data.dao_companion, p.inventory || [], p.known_techniques || [], Number(p.next_companion_conception_bonus || 0));
    renderDaoFriends(data.dao_friends || []);
    renderPersonalRelations(data.personal_relations || {high:[],low:[]});
    renderConcubines(data.concubine_system || {});
    renderParty(data.party || []);
    window.NpcContacts?.render(data, payload => mutate(`/api/games/${data.id}/npc-contact`, payload));
  });
}

function renderRelationships(master, disciples, requests, inventory, techniques) {
  const list = $('#relationship-list'); list.innerHTML = '';
  const append = (role, person) => {
    const row = document.createElement('div'); row.className = 'relationship-row';
    if (!person.alive) row.classList.add('fallen');
    const name = document.createElement('b'); name.textContent = `${role} · ${person.name}${relationshipStateLabel(person)}`;
    const detail = document.createElement('small');
    detail.textContent = `${person.gender_name || '性别未明'} · ${person.realm_name} · ${person.path_name || '道统未明'} · ${person.spirit_root_name || '灵根未明'} · ${person.age} 岁 / 寿元 ${person.lifespan == null ? '无尽' : person.lifespan} · ${person.source === 'event' ? '游历结缘' : '宗门结缘'}`;
    row.append(name, detail);
    window.NpcArt?.avatar(row,person);
    if (role === '师父' && isFreeRelationship(person)) row.appendChild(masterActions(person));
    if (role === '弟子' && isFreeRelationship(person)) row.appendChild(discipleActions(person));
    list.appendChild(row);
  };
  if (master) append('师父', master);
  disciples.forEach(person => append('弟子', person));
  requests.forEach(person => {
    const row = document.createElement('div'); row.className = 'relationship-row pending-request';
    const name = document.createElement('b'); name.textContent = `待决拜师帖 · ${person.name}`;
    const detail = document.createElement('small'); detail.textContent = `${person.realm_name} · ${person.spirit_root_name || '灵根未明'} · ${person.age} 岁 / 寿元 ${person.lifespan}${person.accept_reason ? ` · ${person.accept_reason}` : ''}`;
    const actions = document.createElement('div'); actions.className = 'relationship-tools';
    actions.append(
      interactionButton('收入门下', person.can_accept ? '1' : '0', () => mutate(`/api/games/${game.id}/disciple-request`, {request_id:person.id, accept:true})),
      interactionButton('婉拒', '1', () => mutate(`/api/games/${game.id}/disciple-request`, {request_id:person.id, accept:false})),
    );
    row.append(name, detail, actions); window.NpcArt?.avatar(row,person); list.appendChild(row);
  });
  if (!master && !disciples.length && !requests.length) list.innerHTML = '<p class="empty">尚无师徒缘分；可通过事件或宗门名单结缘。</p>';
  window.Mentorship?.render(list,game,mutate);

  function masterActions(person) {
    const actions = document.createElement('div'); actions.className = 'relationship-tools';
    const requested = person.last_requests || {};
    const school = game.mentorship?.master;
    if (school && (school.rank === 'registered' || school.reason || school.support_remaining <= 0)) {
      person = {...person, can_interact:false};
      const note=document.createElement('small');note.textContent=school.reason || (school.rank==='registered'?'记名弟子无师门福利，请先申请晋位。':'本周期师门指导额度已用尽。');actions.append(note);
    }
    actions.append(
      interactionButton('请教修行', !person.can_interact || requested.consult === worldClock() ? '0' : '1', () => mutate(`/api/games/${game.id}/master-request`, {kind:'consult'})),
      interactionButton('索要物品', !person.can_interact || requested.item === worldClock() ? '0' : '1', () => mutate(`/api/games/${game.id}/master-request`, {kind:'item'})),
      interactionButton('请教功法', !person.can_interact || requested.technique === worldClock() ? '0' : '1', () => mutate(`/api/games/${game.id}/master-request`, {kind:'technique'})),
    );
    if (person.can_invite_faction) actions.appendChild(interactionButton('引荐入宗', '1', () => mutate(`/api/games/${game.id}/relationship-faction`, {npc_id:person.id})));
    if (person.can_invite_guest) actions.appendChild(interactionButton('邀请客卿', '1', () => mutate(`/api/games/${game.id}/intrigue-guest`, {kind:'sect', action:'invite', npc_id:person.id})));
    if (game.player.path === 'demonic') actions.appendChild(interactionButton('尝试生擒师父', '1', () => mutate(`/api/games/${game.id}/relationship-capture`, {kind:'master'}), 'danger'));
    if (person.can_recruit_concubine) actions.appendChild(interactionButton('纳为侍妾', '1', () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:person.id, action:'recruit'})));
    actions.appendChild(violenceButton('master', person, '截杀师父'));
    actions.appendChild(interactionButton('脱离师门', '1', () => mutate(`/api/games/${game.id}/relationship-exit`, {kind:'master', npc_id:person.id}), 'danger'));
    return actions;
  }

  function discipleActions(person) {
    const tools = document.createElement('div'); tools.className = 'disciple-gifts';
    const itemSelect = optionSelect(inventory.filter(item => item.quantity > 0), item => item.id, item => `${item.name} ×${item.quantity}`, '无物可赠');
    const itemButton = interactionButton('赠物', person.can_interact ? itemSelect.dataset.available : '0', () => mutate(`/api/games/${game.id}/disciple-gift`, {disciple_id:person.id, kind:'item', content_id:itemSelect.value}));
    const taught = new Set(person.techniques || []);
    const availableTechniques = techniques.filter(art => !taught.has(art.id));
    const techniqueSelect = optionSelect(availableTechniques, art => art.id, art => art.name, '无新法可传');
    const techniqueButton = interactionButton('传功', person.can_interact ? techniqueSelect.dataset.available : '0', () => mutate(`/api/games/${game.id}/disciple-gift`, {disciple_id:person.id, kind:'technique', content_id:techniqueSelect.value}));
    tools.append(itemSelect, itemButton, techniqueSelect, techniqueButton);
    window.NpcDevelopment?.link(tools,person.id);
    if (game.player.path === 'demonic') {
      tools.append(
        interactionButton('炼为尸傀', '1', () => mutate(`/api/games/${game.id}/captive-action`, {target_id:person.id, action:'corpse'}), 'danger'),
        interactionButton('种下傀印', '1', () => mutate(`/api/games/${game.id}/captive-action`, {target_id:person.id, action:'living'})),
      );
    }
    if (person.can_recruit_concubine) tools.appendChild(interactionButton('纳为侍妾', '1', () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:person.id, action:'recruit'})));
    if (person.can_invite_guest) tools.appendChild(interactionButton('邀请客卿', '1', () => mutate(`/api/games/${game.id}/intrigue-guest`, {kind:'sect', action:'invite', npc_id:person.id})));
    tools.appendChild(violenceButton('disciple', person, '处死'));
    tools.appendChild(interactionButton('逐出门下', '1', () => mutate(`/api/games/${game.id}/relationship-exit`, {kind:'disciple', npc_id:person.id}), 'danger'));
    return tools;
  }

  function optionSelect(values, getValue, getLabel, emptyLabel) {
    const select = document.createElement('select'); select.className = 'relationship-select';
    select.dataset.available = values.length ? '1' : '0'; select.disabled = !values.length;
    if (!values.length) {
      const option = document.createElement('option'); option.textContent = emptyLabel; select.appendChild(option);
    } else values.forEach(value => {
      const option = document.createElement('option'); option.value = getValue(value); option.textContent = getLabel(value); select.appendChild(option);
    });
    return select;
  }

  function interactionButton(label, available, handler, tone = '') {
    const button = document.createElement('button'); button.className = 'relationship-interaction';
    if (tone) button.classList.add(tone);
    button.textContent = label; button.dataset.available = available; button.disabled = available !== '1'; button.onclick = handler;
    return button;
  }
}

function renderDaoCompanion(companion, inventory, techniques, conceptionBonus = 0) {
  const list = $('#dao-companion-list'); list.innerHTML = '';
  if (!companion) {
    list.innerHTML = '<p class="empty">尚无道侣；可在事件、宗门名单或世界人物中结缘。</p>';
    return;
  }
  const row = document.createElement('div'); row.className = `companion-row${companion.alive ? '' : ' fallen'}`;
  const same = companion.same_cultivation ? ` · 同法同境，突破 +${percent(companion.breakthrough_bonus)}` : '';
  row.innerHTML = htmlText`<b>${companion.name}${relationshipStateLabel(companion)}</b><small>${companion.gender_name || '性别未明'} · ${companion.realm_name} · ${companion.spirit_root_name} · ${companion.age} 岁 / 寿元 ${companion.lifespan == null ? '无尽' : companion.lifespan}</small><small>战力 ${number(companion.combat_power || 0)} · ${companion.main_technique_name ? `主修《${companion.main_technique_name}》` : "主修未明"} · 好感 ${number(companion.affinity || 0)}${same}</small>`;
  window.NpcArt?.avatar(row,companion);
  if (game?.player?.guaranteed_progeny) {
    const medicine = document.createElement('p'); medicine.className = 'section-note';
    medicine.textContent = '英姿神武药力：下一次有效缠绵100%有后代，必为单灵根或变异灵根，无视境界不育。';
    list.appendChild(medicine);
  }
  if (conceptionBonus > 0) {
    const medicine = document.createElement('small'); medicine.className = 'positive';
    medicine.textContent = `孕育药力：下一次缠绵的后代概率 +${percent(conceptionBonus)}`;
    row.appendChild(medicine);
  }
  if (isFreeRelationship(companion) && companion.world === game.player.world) {
    const actions = document.createElement('div'); actions.className = 'companion-tools';
    const last = companion.last_interactions || {};
    actions.append(
      companionButton(companion.in_party ? '暂离队伍' : '邀请同行', companion.in_party || companion.can_invite_party ? '1' : '0', {party_action:companion.in_party ? 'leave' : 'invite'}),
      companionButton('亲密交谈', last.intimacy === worldClock() ? '0' : '1', {action:'intimacy'}),
      companionButton('缠绵共参', last.entwine === worldClock() ? '0' : '1', {action:'entwine'}),
      companionButton('索要物品', last.request_item === worldClock() ? '0' : '1', {action:'request_item'}),
      companionButton('索要功法', last.request_technique === worldClock() ? '0' : '1', {action:'request_technique'}),
    );
    if (companion.can_invite_faction) actions.appendChild(companionButton('引荐入宗', '1', {faction_invite:true}));
    if (companion.can_invite_guest) actions.appendChild(companionButton('邀请客卿', '1', {guest_invite:true}));
    if (companion.can_recruit_concubine) {
      const concubine = companionButton('纳为侍妾', '1', null);
      concubine.onclick = () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:companion.id, action:'recruit'});
      actions.appendChild(concubine);
    }
    if (game.player.path === 'demonic') {
      const capture = companionButton('尝试生擒道侣', '1', null, 'danger');
      capture.onclick = () => mutate(`/api/games/${game.id}/relationship-capture`, {kind:'companion'}); actions.appendChild(capture);
    }
    actions.appendChild(violenceButton('companion', companion, '截杀道侣'));
    actions.appendChild(companionButton('解除道侣', '1', {relationship_exit:'companion'}, 'danger'));
    const giftSelect = companionSelect(inventory.filter(item => item.quantity > 0), item => item.id, item => `${item.name} ×${item.quantity}`, '无物可赠');
    const gift = companionButton('赠送物品', giftSelect.dataset.available, null);
    gift.onclick = () => mutate(`/api/games/${game.id}/dao-companion`, {action:'gift_item', content_id:giftSelect.value});
    const techniqueSelect = companionSelect(techniques, art => art.id, art => art.name, '无功法可传');
    const teach = companionButton('替换其主修', techniqueSelect.dataset.available, null);
    teach.onclick = () => mutate(`/api/games/${game.id}/dao-companion`, {action:'teach_technique', content_id:techniqueSelect.value});
    actions.append(giftSelect, gift, techniqueSelect, teach);
    window.NpcDevelopment?.link(actions,companion.id); row.appendChild(actions);
  }
  list.appendChild(row);

  function companionButton(label, available, payload, tone = '') {
    const button = document.createElement('button'); button.className = 'companion-action'; button.textContent = label;
    if (tone) button.classList.add(tone);
    button.dataset.available = available; button.disabled = available !== '1';
    if (payload?.party_action) button.onclick = () => mutate(`/api/games/${game.id}/party`, {npc_id:companion.id, action:payload.party_action});
    else if (payload?.faction_invite) button.onclick = () => mutate(`/api/games/${game.id}/relationship-faction`, {npc_id:companion.id});
    else if (payload?.guest_invite) button.onclick = () => mutate(`/api/games/${game.id}/intrigue-guest`, {kind:'sect', action:'invite', npc_id:companion.id});
    else if (payload?.relationship_exit) button.onclick = () => mutate(`/api/games/${game.id}/relationship-exit`, {kind:payload.relationship_exit, npc_id:companion.id});
    else if (payload) button.onclick = () => mutate(`/api/games/${game.id}/dao-companion`, payload);
    return button;
  }
  function companionSelect(values, getValue, getLabel, emptyLabel) {
    const select = document.createElement('select'); select.className = 'companion-select';
    select.dataset.available = values.length ? '1' : '0'; select.disabled = !values.length;
    if (!values.length) {
      const option = document.createElement('option'); option.textContent = emptyLabel; select.appendChild(option);
    } else values.forEach(value => {
      const option = document.createElement('option'); option.value = getValue(value); option.textContent = getLabel(value); select.appendChild(option);
    });
    return select;
  }
}

function renderDaoFriends(friends) {
  const list = $('#dao-friend-list'); list.innerHTML = '';
  if (!friends.length) { list.innerHTML = '<p class="empty">尚无道友；与高好感修士结交后可切磋论道。</p>'; return; }
  friends.forEach(friend => {
    const row = document.createElement('div'); row.className = `friend-row${friend.alive ? '' : ' fallen'}`;
    const status = friend.alive ? (friend.world === game.player.world ? '' : ` · 身在${friend.world === 'spirit' ? '灵界' : '人界'}`) : ` · ${friend.death_reason || '已经陨落'}`;
    row.innerHTML = htmlText`<b>${friend.name}${relationshipStateLabel(friend)}</b><small>${friend.gender_name || '性别未明'} · ${friend.realm_name} · ${friend.spirit_root_name || '灵根未明'} · ${friend.age} 岁 / 寿元 ${friend.lifespan == null ? '无尽' : friend.lifespan}${status}</small><small>战力 ${number(friend.combat_power)} · ${friend.main_technique_name ? `主修《${friend.main_technique_name}》` : "主修未明"} · 好感 ${number(friend.affinity || 0)}</small>`;
    window.NpcArt?.avatar(row,friend);
    if (isFreeRelationship(friend) && friend.world === game.player.world) {
      const tools = document.createElement('div'); tools.className = 'friend-tools';
      const last = friend.last_interactions || {};
      const add = (label, action, available = true) => {
        const button = document.createElement('button'); button.className = 'friend-action'; button.textContent = label; button.dataset.available = available ? '1' : '0';
        button.onclick = () => action === 'party'
          ? mutate(`/api/games/${game.id}/party`, {npc_id:friend.id, action:friend.in_party ? 'leave' : 'invite'})
          : action === 'faction' ? mutate(`/api/games/${game.id}/relationship-faction`, {npc_id:friend.id})
          : action === 'guest' ? mutate(`/api/games/${game.id}/intrigue-guest`, {kind:'sect', action:'invite', npc_id:friend.id})
          : action === 'exit' ? mutate(`/api/games/${game.id}/relationship-exit`, {kind:'friend', npc_id:friend.id})
          : mutate(`/api/games/${game.id}/dao-friend`, {npc_id:friend.id, action});
        tools.appendChild(button);
      };
      add(friend.in_party ? '暂离队伍' : '邀请同行', 'party', friend.in_party || friend.can_invite_party);
      add('点到切磋', 'spar', last.spar !== worldClock());
      add('交流心得', 'discuss', last.discuss !== worldClock());
      if (friend.can_invite_faction) add('引荐入宗', 'faction');
      if (friend.can_invite_guest) add('邀请客卿', 'guest');
      if (friend.can_recruit_concubine) {
        const concubine = document.createElement('button'); concubine.className = 'friend-action'; concubine.textContent = '纳为侍妾';
        concubine.onclick = () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:friend.id, action:'recruit'});
        tools.appendChild(concubine);
      }
      if (game.player.path === 'demonic') {
        const capture = document.createElement('button'); capture.className = 'friend-action danger'; capture.textContent = '尝试生擒';
        capture.dataset.available = last.capture_attempt === worldClock() ? '0' : '1';
        capture.onclick = () => mutate(`/api/games/${game.id}/relationship-capture`, {kind:'friend', target_id:friend.id});
        tools.appendChild(capture);
      }
      add('解除道友', 'exit');
      row.appendChild(tools);
    }
    list.appendChild(row);
  });
}

function renderPersonalRelations(relations) {
  const renderList = (selector, people, emptyText) => {
    const list = $(selector); list.innerHTML = '';
    if (!people.length) { const empty = document.createElement('p'); empty.className = 'empty'; empty.textContent = emptyText; list.appendChild(empty); return; }
    people.forEach(person => {
      const row = document.createElement('div'); row.className = `affinity-row ${person.affinity < 0 ? 'hostile' : 'friendly'}`;
      const name = document.createElement('b'); name.textContent = `${person.name} · ${person.relationship}`;
      const detail = document.createElement('small'); detail.textContent = `${person.gender_name || '性别未明'} · ${person.realm_name} · 好感 ${number(person.affinity)} / ${person.attitude}${person.faction_name ? ` · ${person.faction_name}` : ''}`;
      row.append(name,detail);
      window.NpcArt?.avatar(row,person);
      if (person.can_recruit_concubine) {
        const button = document.createElement('button'); button.className = 'relationship-interaction'; button.textContent = '纳为侍妾';
        button.onclick = () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:person.id, action:'recruit'});
        row.appendChild(button);
      }
      if (person.can_invite_guest) {
        const button = document.createElement('button'); button.className = 'relationship-interaction'; button.textContent = '邀请客卿';
        button.onclick = () => mutate(`/api/games/${game.id}/intrigue-guest`, {kind:'sect', action:'invite', npc_id:person.id});
        row.appendChild(button);
      }
      list.appendChild(row);
    });
  };
  renderList('#high-affinity-list', relations.high || [], '暂无达到“颇有好感”的人物。');
  renderList('#low-affinity-list', relations.low || [], '暂无明确敌视你的人物。');
}

function renderConcubines(system) {
  const statusNode = $('#concubine-status');
  const list = $('#concubine-list');
  statusNode.innerHTML = ''; list.innerHTML = '';
  if (system.status) {
    const status = document.createElement('div'); status.className = 'concubine-status active';
    const bonus = system.status.breakthrough_bonus_active ? ' · 低于对方境界时基础突破 +2%' : '';
    const relation = system.status.dependent ? ' · 已主动依附' : '';
    const anger = system.status.angered ? ' · 正主震怒' : '';
    status.innerHTML = htmlText`<b>你是${system.status.owner_name}的侍妾</b><small>${system.status.owner_realm_name} · 机缘获取效率 ×0.8${bonus}${relation}${anger}</small>`;
    window.NpcArt?.traits(status,system.status);
    const tools = document.createElement('div'); tools.className = 'relationship-tools';
    const statusAction = (label, action, available = true, danger = false) => {
      const button = document.createElement('button'); button.className = `concubine-owner-action${danger ? ' danger' : ''}`;
      button.textContent = label; button.dataset.available = available ? '1' : '0';
      button.onclick = () => mutate(`/api/games/${game.id}/concubine-status`, {action});
      tools.appendChild(button);
    };
    statusAction('谋求脱身', 'escape', true, true);
    statusAction(system.status.dependent ? '已经依附' : '主动依附', 'depend', !system.status.dependent);
    statusAction(system.status.request_available?.technique ? '索要功法' : '本期已索功法', 'request_technique', system.status.request_available?.technique);
    statusAction(system.status.request_available?.stones ? '索要灵石' : '本期已索灵石', 'request_stones', system.status.request_available?.stones);
    statusAction(system.status.request_available?.equipment ? '索要装备' : '本期已索装备', 'request_equipment', system.status.request_available?.equipment);
    status.appendChild(tools);
    statusNode.appendChild(status);
  } else {
    statusNode.innerHTML = '<p class="empty">你当前不受任何高阶修士的侍妾名分约束。</p>';
  }
  if (system.escape_reputation > 0) {
    const reputation = document.createElement('p'); reputation.className = 'hint';
    reputation.textContent = `脱身名声 ${number(system.escape_reputation)}：高阶修士强取提议概率降至原来的 ${percent(system.future_proposal_multiplier)}。`;
    statusNode.appendChild(reputation);
  }
  (system.concubines || []).forEach(person => {
    const row = document.createElement('div'); row.className = 'concubine-row';
    const life = person.lifespan == null ? '无尽' : person.lifespan;
    const whereabouts = !person.alive ? ` · ${person.death_reason || '已经陨落'}` : person.same_world ? '' : ' · 身处其他界面';
    row.innerHTML = htmlText`<b>${person.name}${relationshipStateLabel(person)}</b><small>${person.gender_name || '女'} · ${person.realm_name} · ${person.path_name || '道统未明'} · ${person.race_name || '种族未明'}${whereabouts}</small><small>${person.spirit_root_name || '灵根未明'} · ${number(person.age)} 岁 / 寿元 ${life} · 战力 ${number(person.combat_power)} · 炉鼎次数 ${number(person.cauldron_uses || 0)}</small>`;
    window.NpcArt?.avatar(row,person);
    const tools = document.createElement('div'); tools.className = 'relationship-tools';
    const cauldron = document.createElement('button'); cauldron.textContent = person.can_use_cauldron ? '当作炉鼎' : '本期已用'; cauldron.disabled = !person.can_use_cauldron;
    cauldron.onclick = () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:person.id, action:'cauldron'});
    tools.appendChild(cauldron);
    if (person.alive && person.same_world) tools.appendChild(violenceButton("concubine", person, "处死"));
    if (game.player.path === 'demonic') {
      const corpse = document.createElement('button'); corpse.className = 'danger'; corpse.textContent = '炼尸';
      corpse.disabled = !person.alive || !person.same_world;
      corpse.onclick = () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:person.id, action:'corpse'}); tools.appendChild(corpse);
    }
    const dismiss = document.createElement('button'); dismiss.textContent = '遣散'; dismiss.className = 'danger';
    dismiss.onclick = () => mutate(`/api/games/${game.id}/concubine-action`, {target_id:person.id, action:'dismiss'}); tools.appendChild(dismiss);
    row.appendChild(tools); list.appendChild(row);
  });
  if (!(system.concubines || []).length) list.innerHTML = '<p class="empty">侍妾名册为空；可从女性俘虏、低阶修士或可互动人物中招纳，数量不限。</p>';
}

function renderHistory(history) {
  const list = $('#history-list'); list.innerHTML = '';
  history.forEach(record => {
    const tags = new Set(record.tags || []);
    const categories = [];
    if (tags.has('dao_companion') || tags.has('companion')) categories.push('companion');
    if (tags.has('friend')) categories.push('friend');
    if (tags.has('master') || tags.has('disciple')) categories.push('mentor');
    if (tags.has('faction')) categories.push('faction');
    if (tags.has('race')) categories.push('race');
    if (!categories.length && (tags.has('npc') || tags.has('world_npc') || tags.has('duel') || tags.has('diplomacy') || tags.has('revenge') || tags.has('personal_affinity'))) categories.push('other');
    if (!categories.length) categories.push('self');
    const priority = ['companion', 'friend', 'mentor', 'faction', 'race', 'other', 'self'];
    const primary = priority.find(category => categories.includes(category)) || 'self';
    if (!historyFilters.has(primary)) return;
    const row = document.createElement('div'); row.className = `record record-${primary}`;
    const year = document.createElement('div'); year.className = 'year'; year.textContent = timelineText(record.age);
    const story = document.createElement('div'); story.className = 'story';
    const title = document.createElement('h3'); title.textContent = record.title;
    const summary = document.createElement('p'); summary.textContent = record.summary;
    story.append(title, summary); row.append(year, story); list.appendChild(row);
  });
  if (!list.children.length) list.innerHTML = '<p class="empty">当前筛选下暂无可见纪事。</p>';
}

function renderBattleReport(report) {
  const card = $('#battle-report-card');
  card.classList.toggle('hidden', !report);
  if (!report) {
    window.CombatReplay?.sync(null,false);
    if (battlePlaybackKey === null) battlePlaybackKey = 'none';
    return;
  }
  const reportKey = JSON.stringify([game.id, report]);
  const previousReportKey = battlePlaybackKey;
  const shouldPlay = battlePlaybackKey !== null && battlePlaybackKey !== reportKey;
  battlePlaybackKey = reportKey;
  if (shouldPlay) battleReportOpen = game?.settings?.combat_popup !== false;
  card.classList.toggle('report-closed', !battleReportOpen);
  const objectiveNames = {kill:'击杀', capture:'生擒', repel:'击退', survive:'存活五轮'};
  const resultNames = {killed:'目标击杀', captured:'目标生擒', victory:'目标达成', victory_escape:'敌方逃脱', defeat:'未达目标', defeat_survived:'涅槃生还', dead:'身死', ongoing:'交战未歇，继续迎战', stalemate:'僵持', controlled:'受制', defeat_trapped:'受困'};
  $('#battle-report-title').textContent = report.title || '最近战报';
  $('#battle-report-grade').textContent = [...new Set([report.result_grade, resultNames[report.result] || report.result].filter(Boolean))].join(' · ') || '结算';
  const natural = report.natural_terrain || report.battlefield_tags?.[0] || '开阔';
  const hasFields = (report.rounds || []).some(row => row.voisinage?.fields?.length || row.voisinage?.animation?.fields?.length);
  const displayMode = !hasFields && (report.rounds || []).some(row => row.ordinary_exchange)
    ? (report.mode || '标准自动战斗').replace('邻域战斗', '普通交锋') : (report.mode || '标准自动战斗');
  const artificial = report.artificial_conditions?.length
    ? report.artificial_conditions.join('、') : '无';
  const formationSummary = [
    report.formation_profile?.name ? `你方阵法 ${report.formation_profile.name}（终局完整度 ${percent(report.formation_integrity_end || 0)}）` : '',
    report.enemy_formation_profile?.name ? `敌方阵法 ${report.enemy_formation_profile.name}（终局完整度 ${percent(report.enemy_formation_integrity_end || 0)}）` : '',
  ].filter(Boolean).join(' · ');
  if (reportKey !== previousReportKey) {
    card.querySelectorAll('.battle-inspect').forEach(section => { section.open = false; });
    card.scrollTop = 0;
  }
  $('#battle-report-summary').textContent = `${displayMode} · ${objectiveNames[report.objective] || report.objective} · 共 ${report.total_rounds || report.rounds?.length || 0} 轮`;
  $('#battle-report-terrain').textContent = `战前判断 ${report.assessment || '未知'} · 地势 ${natural} · 人工条件 ${artificial}${formationSummary ? ' · '+formationSummary : ''}。开战后由预案执行。${report.total_rounds > report.rounds.length ? '战报保留最近 72 轮。' : ''}`;
  const rosters = $('#battle-rosters'); rosters.innerHTML = '';
  [
    ['你方参战', report.player_roster || []],
    ['敌方参战', report.enemy_roster || []],
  ].forEach(([label, units]) => {
    const group = document.createElement('section');
    const heading = document.createElement('b'); heading.textContent = label; group.appendChild(heading);
    units.forEach(unit => {
      const chip = document.createElement('span');
      const committed = Number(unit.engaged_power ?? unit.power);
      const full = Number(unit.power);
      const partial = committed + 0.5 < full;
      chip.textContent = `${unit.name} · ${unit.kind_name || '战斗单位'} · 总战力 ${number(full)}${partial ? ` · 本线投入 ${percent(unit.commitment)}` : ''}`;
      chip.title = partial
        ? `${unit.name}完整战斗力 ${number(full)}；因牵制其他敌人、维持阵法或承受别处攻势，本战线实际投入 ${number(committed)}`
        : `${unit.name}以完整战斗力 ${number(full)} 参与本战线`;
      group.appendChild(chip);
    });
    rosters.appendChild(group);
  });
  const animated = window.CombatReplay?.sync(report,battleReportOpen);
  renderBattleRoundProgress(report, shouldPlay && !animated);

  const keyList = $('#battle-key-events'); keyList.innerHTML = '';
  (report.key_events || []).forEach(text => {
    const row = document.createElement('p'); row.textContent = text; keyList.appendChild(row);
  });

  const overview = $('#battle-voisinage-overview'); overview.replaceChildren();
  const openingVoisinageRound = (report.rounds || []).find(round => round.voisinage?.fields?.length);
  if (openingVoisinageRound) {
    const view = window.DoctrinePanel?.battleRound(openingVoisinageRound);
    if (view) { view.querySelector('h4').textContent = `第 ${openingVoisinageRound.round} 轮 · 领域展开`; overview.appendChild(view); }
  }
  const stats = $('#battle-stat-grid'); stats.innerHTML = '';
  (report.stat_comparison || []).forEach(stat => {
    const row = document.createElement('div');
    const name = document.createElement('b'); name.textContent = stat.name;
    const values = document.createElement('span'); values.textContent = `你 ${number(stat.player)} / 敌 ${number(stat.enemy)}`;
    const meter = document.createElement('i');
    const share = Number(stat.player) / Math.max(1, Number(stat.player) + Number(stat.enemy));
    meter.style.setProperty('--battle-share', `${Math.max(5, Math.min(95, share * 100))}%`);
    row.append(name, values, meter); stats.appendChild(row);
  });

  const rounds = $('#battle-round-list'); rounds.innerHTML = '';
  (report.rounds || []).forEach(round => {
    const block = document.createElement('section');
    const title = document.createElement('b'); title.textContent = `第 ${round.round} 轮 · ${round.initiative === 'voisinage' ? '领域阶段' : round.initiative === 'player' ? '你方先手' : '敌方先手'}`;
    block.appendChild(title);
    const voisinageView = window.DoctrinePanel?.battleRound(round); if (voisinageView) block.appendChild(voisinageView);
    const hits = round.attribute_hits || round.voisinage?.attribute_hits || [];
    if (hits.length) {
      const details=document.createElement('details'), title=document.createElement('summary');
      title.textContent='属性伤害明细'; details.append(title);
      for (const hit of hits) {
        const line=document.createElement('p');
        const parts=Object.entries(hit.components).map(([k,v])=>damageNames[k]+' '+percent(v.share)+'，伤害 ×'+(1+v.bonus).toFixed(2)+'，克制 ×'+v.relation.toFixed(2)+'，抗性 '+percent(v.resistance));
        line.textContent=hit.source+' → '+hit.target+' · '+hit.name+' · '+parts.join('；')+' · 护盾前 '+percent(hit.base)+' → '+percent(hit.adjusted);
        details.append(line);
      }
      block.append(details);
    }
    (round.events || []).forEach(text => { const event = document.createElement('p'); event.textContent = text; block.appendChild(event); });
    const state = document.createElement('small');
    state.textContent = `你方战斗态势 ${number(round.player_combat_state)}/${number(round.player_combat_state_max)} · 敌方 ${number(round.enemy_combat_state)}/${number(round.enemy_combat_state_max)} · MP ${percent(round.player_mp_ratio)} · 双方战意 ${number(round.player_morale)}/${number(round.enemy_morale)}`;
    block.appendChild(state); rounds.appendChild(block);
  });
}

function renderBattleRoundProgress(report, shouldPlay) {
  if (battlePlaybackTimer) { clearInterval(battlePlaybackTimer); battlePlaybackTimer = null; }
  const container = $('#battle-round-progress'); container.innerHTML = '';
  const rounds = report.rounds || [];
  // Only draw rounds that actually belong to this battle.  Quick resolutions
  // often end in one round; placeholder circles made a finished fight look stuck.
  const nodeCount = Math.max(1, Math.min(8, rounds.length));
  const nodes = [];
  const sampled = Array.from({length:nodeCount},(_,i)=>nodeCount<=1?0:Math.round(i*(rounds.length-1)/(nodeCount-1)));
  for (let index = 0; index < nodeCount; index += 1) {
    if (index) { const line = document.createElement('i'); line.textContent = '—'; container.appendChild(line); }
    const node = document.createElement('span');
    node.dataset.round = String(rounds[sampled[index]]?.round ?? index+1);
    node.setAttribute('role', 'img'); node.setAttribute('tabindex', '0');
    container.appendChild(node); nodes.push(node);
  }
  const advantage = report.assessment === '碾压' || report.assessment === '优势'
    ? '你方' : report.assessment === '劣势' || report.assessment === '绝境' ? '敌方' : '双方均有机会';
  const paint = current => nodes.forEach((node, index) => {
    const offset=sampled[index],round = rounds[offset],number=round?.round??offset+1;
    const finished = offset < current;
    const active = offset === current && current < rounds.length;
    node.className = finished ? 'complete' : active ? 'active' : 'future';
    node.textContent = finished ? '●' : active ? '◎' : '○';
    node.title = finished && round
      ? `第 ${number} 轮：${round.events?.join(' ') || '该轮已经结束'}${offset === rounds.length - 1 ? ' 战斗于本轮结束。' : ''}`
      : active ? `当前第 ${number} 轮正在发生，预计${advantage}取得优势`
      : '当前阶段尚未发生';
    node.setAttribute('aria-label', node.title);
  });
  if (!shouldPlay) { paint(rounds.length); return; }
  let current = 0; paint(current);
  battlePlaybackTimer = setInterval(() => {
    current += 1; paint(current);
    if (current >= rounds.length) { clearInterval(battlePlaybackTimer); battlePlaybackTimer = null; }
  }, 520);
}

function renderEvent() {
  window.EventScenes?.render(game);
  const event = game.pending_event || game.tutorial?.guide.event;
  window.NpcArt?.event(event);
  const postBattlePossession = event?.id === 'SYS_POST_BATTLE_POSSESSION';
  $('#event-card').classList.toggle('hidden', !event || postBattlePossession);
  $('#action-card').classList.toggle('hidden', !!event || !game.player.alive);
  const choices = $('#event-choices'); choices.innerHTML = '';
  if (!event || postBattlePossession) return;
  $('#event-title').textContent = event.title;
  $('#event-body').textContent = `${event.body}${game.trial?.active ? `（当前第 ${game.trial.step}/${game.trial.total_steps} 关）` : ''}`;
  event.choices.forEach(choice => {
    const button = document.createElement('button');
    button.textContent = choice.enabled === false ? `${choice.text}（${choice.disabled_reason || '条件不满足'}）` : choice.text;
    button.disabled = choice.enabled === false;
    if (event.id === 'SYS_TUTORIAL_GUIDED_MENTOR') {
      button.dataset.guideChoice = choice.id;
      button.onclick = () => mutate(`/api/games/${game.id}/tutorial`, {action:choice.id, step:'mentor_choice'});
    } else button.onclick = () => mutate(`/api/games/${game.id}/choice`, {choice_id:choice.id, event_id:event.id, vanguard_id:event.vanguard_id});
    choices.appendChild(button);
  });
}

function renderButtons() {
  document.querySelectorAll('[data-divine-light-train]').forEach(button=>{
    button.disabled=busy||button.dataset.unavailable==='1'||!game?.player?.alive||!!game?.pending_event||!!game?.trial?.active||!!game?.imprisonment;
  });
  window.HomeMapModes?.syncBusy();
  window.StrategicWarPanel?.syncBusy();
  window.MapAtlas?.syncBusy();
  window.BuildingPanel?.syncBusy();
  window.TrialSitePanel?.syncBusy();
  document.querySelectorAll('.exploration-action').forEach(b=>b.disabled=busy||!game?.player?.alive||!!game?.pending_event||!!game?.trial?.active||!!game?.imprisonment||b.dataset.unavailable==='1');
  document.querySelectorAll('[data-action]').forEach(button => {
    const guixuSession = game?.guixu_tide?.session;
    const trappedInGuixu = !!guixuSession?.trapped;
    const trappedTraining = ['cultivate', 'body_train', 'sense_train', 'rest'].includes(button.dataset.action);
    const blockedByGuixu = !!guixuSession && !(trappedInGuixu && trappedTraining);
    const generatedUnavailable = button.dataset.action === 'generated_explore' && (!!game?.trial?.active || game?.generated_event?.pending);
      const localSage = game?.player.world==='lost' && ['sage_preach','sage_teach','sage_answer'].includes(button.dataset.action);
      const blockedBySpatial = !!game?.spatial?.inside && !trappedTraining && !localSage;
    const instantUnavailable = game?.instant_actions?.[button.dataset.action] === false;
    if (game?.instant_actions && button.dataset.action in game.instant_actions) {
      button.title = instantUnavailable ? '本次已完成，推进至少一年后恢复' : '即时交互 · 不消耗年份 · 当年限一次';
      button.classList.toggle('action-completed', instantUnavailable);
    }
    const mortalCommission = ['commission', 'generated_explore'].includes(button.dataset.action) && game?.player?.realm_index === 0;
    const mortalCombat = ['hunt_beast', 'spar', 'slay', 'capture'].includes(button.dataset.action) && game?.player?.realm_index === 0;
    const adaptingToImmortalPower = game?.player?.world === 'celestial' && !game?.player?.immortal_power?.converted;
    const blockedDuringAdaptation = adaptingToImmortalPower && !['cultivate', 'rest', 'commission'].includes(button.dataset.action);
    const controlledGhost = game?.ghost_system?.phase_two?.state === 'controlled' && !['cultivate', 'rest'].includes(button.dataset.action);
    const cultivationSuppressed = !!game?.secret_arts?.suppression?.active && button.dataset.action === 'cultivate' && !trappedInGuixu;
      button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || instantUnavailable || mortalCommission || mortalCombat || blockedDuringAdaptation || controlledGhost || cultivationSuppressed || blockedByGuixu || blockedBySpatial || generatedUnavailable || !!game?.trial_site?.active;
  });
  document.querySelectorAll('#event-choices button').forEach(button => {
    const index = [...button.parentNode.children].indexOf(button);
    const choice = (game?.pending_event || game?.tutorial?.guide.event)?.choices?.[index];
    button.disabled = busy || !choice || choice.enabled === false;
  });
  $('#new-game-button').disabled = busy;
  document.querySelectorAll('.reward-choice').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !game?.faction?.fixed_reward_unlocked;
  });
  document.querySelectorAll('[data-dispatch]').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || game?.faction?.dispatch_used || (game?.faction?.contribution || 0) < (game?.faction?.dispatch_cost || 0);
  });
  document.querySelectorAll('.market-buy').forEach(button => {
    const offer = [...(game?.market?.offers || []), ...(game?.market?.training_material_offers || []), ...(game?.market?.crafting_material_offers || []), ...(game?.market?.formation_material_offers || []), ...(game?.market?.puppet_material_offers || []), ...(game?.market?.talisman_material_offers || [])].find(entry => entry.id === button.dataset.offerId);
    button.disabled = busy || !game?.player?.alive || !!game?.pending_event || !offer || offer.sold || offer.economy_unavailable || game.market.spirit_stones < offer.price;
  });
  document.querySelectorAll('.market-lock').forEach(button => {
    button.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment;
  });
  window.LocalEconomy?.setBusy(busy);
  window.CustomStart?.setBusy(busy);
  window.EnterprisePanel?.setBusy(busy);
  $('#setting-economy-trust').disabled=busy;
  document.querySelectorAll('[data-org-business]').forEach(b=>b.disabled=busy||b.dataset.unavailable==='1');
  document.querySelectorAll('#merchant-card button, #merchant-card input, #merchant-card select').forEach(control=>{if(control.id!=='merchant-toggle')control.disabled=busy||!game?.player?.alive||!!game?.pending_event||!!game?.imprisonment||!!game?.guixu_tide?.session||control.dataset.merchantUnavailable==='1';});
  document.querySelectorAll('#exchange-card button, #exchange-card input').forEach(control=>{if(control.id!=='exchange-toggle')control.disabled=busy||!game?.player?.alive||!!game?.pending_event||!!game?.imprisonment||!!game?.guixu_tide?.session||control.dataset.exchangeUnavailable==='1';});
  document.querySelectorAll('#auction-card button, #auction-card input, #auction-card select').forEach(control => {
    if (control.id !== 'auction-toggle') control.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || control.dataset.auctionUnavailable === '1';
  });
  document.querySelectorAll('#spirit-field-card button, #spirit-field-card select, #market-plant-sellables button').forEach(control => {
    if (control.id !== 'spirit-field-toggle') control.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || game?.spirit_field?.operation_available === false || (control.closest('#market-plant-sellables') && game?.crafting_system?.market_available === false) || control.dataset.actionUnavailable === '1';
  });
  document.querySelectorAll('.technique-equip').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.trial?.active || button.dataset.compatible !== '1';
  });
  document.querySelectorAll('.duel-control').forEach(control => {
    control.disabled = busy || game?.player?.duel_techniques?.can_configure === false || control.dataset.unavailable === '1';
  });
  document.querySelectorAll('.technique-upgrade, .technique-merge').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || button.dataset.available !== '1';
  });
  document.querySelectorAll('.transformation-form-tools button').forEach(button => {
    button.disabled = button.dataset.available === '0' || busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment;
  });
  document.querySelectorAll('.bloodline-evolve').forEach(button => {
    button.disabled = button.dataset.available !== '1' || busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment;
  });
  document.querySelectorAll('.item-use').forEach(button => {
    button.disabled = button.dataset.itemUnavailable === '1' || busy || !game?.player.alive || (!!game?.pending_event && button.dataset.allowDuringTrial !== '1') || (button.dataset.fieldOperation === '1' && game?.spirit_field?.operation_available === false);
  });
  document.querySelectorAll('[data-market-sale]').forEach(button => {
    button.disabled = busy || button.dataset.craftingUnavailable === '1' || game?.crafting_system?.market_available === false;
  });
  document.querySelectorAll('.relationship-action').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event;
  });
  document.querySelectorAll('.contact-action').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.active_trial || !!game?.imprisonment || button.dataset.available !== '1';
  });
  document.querySelectorAll('.sage-inner-outer-action').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || button.dataset.available !== '1';
  });
  document.querySelectorAll('.relationship-exit').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment;
  });
  document.querySelectorAll('.party-action').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || button.dataset.available === '0';
  });
  document.querySelectorAll('.companion-action').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || button.dataset.available === '0';
  });
  document.querySelectorAll('.friend-action').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || button.dataset.available === '0';
  });
  document.querySelectorAll('.companion-select').forEach(select => {
    select.disabled = busy || !game?.player.alive || !!game?.pending_event || select.dataset.available !== '1';
  });
  ['#prison-endure', '#prison-wait', '#prison-cultivate', '#prison-escape'].forEach(selector => {
    $(selector).disabled = busy || !game?.player.alive || !game?.imprisonment || !!game?.pending_event;
  });
  document.querySelectorAll('.relationship-interaction').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || button.dataset.available !== '1';
  });
  document.querySelectorAll('.concubine-owner-action').forEach(button => {
    button.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || button.dataset.available !== '1';
  });
  document.querySelectorAll('.relationship-select').forEach(select => {
    select.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || select.dataset.available !== '1';
  });
  document.querySelectorAll('.governance-form input, .governance-form select, .governance-form button').forEach(control => {
    control.disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || control.dataset.councilUnavailable === '1';
  });
  document.querySelectorAll('#intrigue-card button, #intrigue-card select, #intrigue-card input').forEach(control => {
    if (control.id !== 'intrigue-toggle') control.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || control.dataset.intrigueUnavailable === '1';
  });
  document.querySelectorAll('#heavenly-court-card button, #heavenly-court-card select, #heavenly-court-card input').forEach(control => {
    if (control.id !== 'heavenly-court-toggle') control.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || control.dataset.courtUnavailable === '1';
  });
  document.querySelectorAll('#natal-artifact-card button').forEach(control => {
    if (control.id !== 'natal-artifact-toggle') control.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || control.dataset.natalUnavailable === '1';
  });
  document.querySelectorAll('#crafting-card button, #crafting-card input, #crafting-card select').forEach(control => {
    if(control.closest('.panel-page-tabs,.list-pagination'))return;
    if (control.id !== 'crafting-toggle') control.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || control.dataset.craftingUnavailable === '1';
  });
  document.querySelectorAll('#formation-card button, #formation-card input, #formation-card select').forEach(control => {
    if(control.closest('.panel-page-tabs,.list-pagination'))return;
    if (control.id !== 'formation-toggle') control.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || game?.formation_system?.operation_available === false || control.dataset.formationUnavailable === '1';
  });
  document.querySelectorAll('#secret-art-card button, #secret-art-card select').forEach(control => {
    if (control.id === 'secret-art-toggle') return;
    if (control.closest('.secret-directory,.secret-library-tools,.secret-library-tabs') || control.id === 'secret-art-back') return;
    const cancelling = control.id.endsWith('-cancel');
    control.disabled = busy || !game?.player?.alive || control.dataset.available === '0'
      || (!cancelling && (!!game?.pending_event || !!game?.imprisonment || !!game?.trial?.active));
  });
  const guixuSession = game?.guixu_tide?.session;
  const trappedInGuixu = !!guixuSession?.trapped;
  $('#spirit-crossing-action').disabled = busy || !game?.player.alive || !!game?.pending_event || !!guixuSession;
  $('#cross-world-action').disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || !!guixuSession;
  $('#cross-world-secondary-action').disabled = busy || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment || !!guixuSession;
  $('#breakthrough-action').disabled = busy || !game?.breakthrough?.enabled || !!game?.pending_event || !!game?.imprisonment || (!!guixuSession && !trappedInGuixu);
  $('#body-breakthrough-action').disabled = busy || !game?.body_cultivation?.ready || !!game?.pending_event || !!game?.imprisonment || (!!guixuSession && !trappedInGuixu);
  $('#ghost-wangsheng-action').disabled = busy || !game?.ghost_system?.can_spend_wangsheng;
  $('#ghost-wangsheng-all-action').disabled = busy || !game?.ghost_system?.can_spend_wangsheng;
  $('#ghost-reincarnate-action').disabled = busy || !game?.ghost_system?.can_reincarnate;
  document.querySelectorAll('[data-immortal-refine], .map-travel, .map-teleport').forEach(button => {
    button.disabled = busy || button.dataset.unavailable === '1' || !game?.player.alive || !!game?.pending_event || !!game?.imprisonment;
  });
  const bodyTrain = $('#body-train-action');
  if (bodyTrain) bodyTrain.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || (!!guixuSession && !trappedInGuixu) || (!trappedInGuixu && (!game?.body_cultivation?.technique || game?.body_cultivation?.ready || game?.body_cultivation?.layer >= game?.body_cultivation?.max_layer));
  const senseTrain = $('#sense-train-action');
  if (senseTrain) senseTrain.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || (!!guixuSession && !trappedInGuixu) || (!trappedInGuixu && !game?.player?.divine_sense?.technique);
  const senseBreakthrough = $('#sense-breakthrough-action');
  if (senseBreakthrough) senseBreakthrough.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || (!!guixuSession && !trappedInGuixu) || !game?.player?.divine_sense?.breakthrough_ready;
  document.querySelectorAll('.captive-tools button, .puppet-tools button').forEach(button => {
    button.disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || button.dataset.unavailable === '1';
  });
  document.querySelectorAll('.owned-training-action').forEach(button => {
    button.disabled=busy||button.dataset.available!=='1'||!game?.player?.alive||!!game?.pending_event||!!game?.trial?.active||!!game?.imprisonment||!!game?.player?.sealed_cultivation||!!game?.player?.cultivation_suppression;
  });
  document.querySelectorAll('[data-inheritance-action]').forEach(button => {
    button.disabled = busy || button.dataset.available !== '1' || !game?.player?.alive || !!game.pending_event || !!game.trial?.active;
  });
  document.querySelectorAll('.ghost-attachment-action').forEach(button => {
    button.disabled = busy || !game?.player?.alive || button.dataset.available !== '1';
  });
  document.querySelectorAll('.ghost-state-action').forEach(button => {
    button.disabled = busy || !game?.player?.alive || button.dataset.available !== '1';
  });
  document.querySelectorAll('.ghost-constraint-action').forEach(button => {
    button.disabled = busy || !game?.player?.alive || button.dataset.available !== '1' || !!game?.pending_event || !!game?.trial?.active;
  });
  const demonic = game?.demonic_system || {};
  if ($('#craft-puppet')) $('#craft-puppet').disabled = $('#craft-puppet').dataset.unavailable !== '0' || busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || (demonic.used || 0) >= (demonic.capacity || 0);
  $('#refine-souls').disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || !demonic.is_demonic || !(demonic.foreign_souls || []).some(soul => !soul.refined);
  $('#secluded-refine-souls').disabled = busy || !game?.player?.alive || !!game?.pending_event || !!game?.imprisonment || !demonic.is_demonic || !(demonic.foreign_souls || []).some(soul => !soul.refined);
  $('#world-news-debug').disabled = busy || !game;
  document.querySelectorAll('.strategy-dock button, .utility-panel .panel-heading button, #faction-toggle, #market-toggle').forEach(button => button.disabled = busy);
  $('#restart-button').disabled = busy;
  document.querySelectorAll('.post-battle-possession-choice').forEach(button => button.disabled = busy);
  document.querySelectorAll('#new-game-form button, #save-list button, .quick-start-button').forEach(button => {
    const preset = configData?.quick_starts?.find(entry => entry.id === button.dataset.presetId);
    const speciesMissing = preset?.path === 'monster' && !button.parentElement.querySelector('select')?.value;
    const selectedPath = button.parentElement.querySelector('[data-quick-path]')?.value;
    const choiceMissing = preset?.select_path && (!selectedPath || (selectedPath === 'monster' && !button.parentElement.querySelector('[data-quick-species]')?.value));
    button.disabled = busy || (preset ? !preset.enabled || speciesMissing || choiceMissing : false);
  });
  if (game?.dungeons?.active) {
    document.querySelectorAll('[data-action], .map-travel, .map-teleport, .market-buy, .market-lock, .relationship-action, .contact-action, .party-action, .technique-upgrade, .technique-merge, #breakthrough-action, #body-breakthrough-action, #sense-breakthrough-action, #spirit-crossing-action, #cross-world-action, #cross-world-secondary-action').forEach(button => { button.disabled = true; });
  }
  const dungeonEntry = document.querySelector('[data-action="treasure"]');
  if (dungeonEntry) dungeonEntry.disabled = busy || !game;
  window.DungeonPanel?.lock();
  if (game?.trial_site?.active) {
    document.querySelectorAll('[data-immortal-refine], .map-travel, .map-teleport, .market-buy, .market-lock, .relationship-action, .contact-action, .party-action, .companion-action, .friend-action, .relationship-exit, .technique-upgrade, .technique-merge, .bloodline-evolve, #body-train-action, #sense-train-action, #breakthrough-action, #body-breakthrough-action, #sense-breakthrough-action, #spirit-crossing-action, #cross-world-action, #cross-world-secondary-action').forEach(button => { button.disabled = true; });
  }
  // Both dungeon sessions reject these legacy personal commands on the server.
  // Keep the read-only NPC development shortcut available for its explanation.
  if (guixuSession || game?.trial_site?.active || game?.dungeons?.active) {
    document.querySelectorAll('.relationship-interaction, .companion-action, [data-family], .captive-tools button, .puppet-tools button, .concubine-owner-action, .owned-training-action').forEach(button => { button.disabled = true; });
  }
}

function number(value) { return Math.round(Number(value)).toLocaleString('zh-CN'); }
function formatDecimal(value) { return Number(value || 0).toLocaleString('zh-CN', {maximumFractionDigits: 2}); }
function percent(value) { return `${Math.round(Number(value) * 100)}%`; }
function precisePercent(value) { return `${(Number(value || 0) * 100).toFixed(2)}%`; }
function finePercent(value) {
  const amount = Number(value) * 100;
  return `${amount < 1 ? amount.toFixed(2) : amount.toFixed(1)}%`;
}

$('#setting-silent-events').onchange=event=>mutate(`/api/games/${game.id}/settings`,{setting:'silent_events',enabled:event.target.checked});
$('#setting-economy-trust').onchange=event=>mutate(`/api/games/${game.id}/settings`,{setting:'economy_trust',enabled:event.target.checked});
$('#setting-combat-popup').onchange = event => mutate(`/api/games/${game.id}/settings`, {
  setting:'combat_popup', enabled:!event.target.checked,
});
$('#setting-court-election').onchange=event=>mutate(`/api/games/${game.id}/settings`,{setting:'court_election_popup',enabled:!event.target.checked});
$('#setting-manual-combat-plan').onchange=event=>mutate(`/api/games/${game.id}/settings`,{setting:'manual_combat_plan',enabled:event.target.value==='manual'});
$('#setting-puppet-supply').onchange=event=>mutate(`/api/games/${game.id}/settings`,{setting:'puppet_supply',enabled:event.target.checked});
$('#setting-achievement-popup').onchange = event => mutate(`/api/games/${game.id}/settings`, {
  setting:'achievement_popup', enabled:!event.target.checked,
});
$('#setting-guixu-popup').onchange = event => mutate(`/api/games/${game.id}/settings`, {
  setting:'guixu_event_popup', enabled:!event.target.checked,
});
$('#setting-auto-war').onchange = event => mutate(`/api/games/${game.id}/settings`, {
  setting:'auto_advance_player_wars', enabled:event.target.checked,
});

function selectedSecretArtTarget(selector) {
  const [realmIndex, layer] = $(selector).value.split(':').map(Number);
  return {realm_index:realmIndex, layer};
}

$('#secret-conceal-activate').onclick = () => mutate(`/api/games/${game.id}/secret-art`, {
  art:'conceal', action:'activate', ...selectedSecretArtTarget('#secret-conceal-realm'),
});
$('#secret-conceal-cancel').onclick = () => mutate(`/api/games/${game.id}/secret-art`, {
  art:'conceal', action:'cancel',
});
$('#secret-suppress-activate').onclick = () => mutate(`/api/games/${game.id}/secret-art`, {
  art:'suppress', action:'activate', ...selectedSecretArtTarget('#secret-suppress-realm'),
});
$('#secret-suppress-cancel').onclick = () => mutate(`/api/games/${game.id}/secret-art`, {
  art:'suppress', action:'cancel',
});

$('#battle-report-toggle').onclick = () => {
  window.CombatReplay?.close();
  battleReportOpen = false;
  $('#battle-report-card').classList.add('report-closed');
};
$('#battle-report-open').onclick = () => {
  if (!game?.last_combat_report) { toast('尚无战报'); return; }
  battleReportOpen = true;
  $('#battle-report-card').classList.remove('report-closed');
  window.CombatReplay?.sync(game.last_combat_report,true);
};
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !document.querySelector('.appearance-dialog[open]')) {
    battleReportOpen = false;
    window.CombatReplay?.close();
    $('#battle-report-card').classList.add('report-closed');
  }
});

function refreshVisualPanels(event){
  if(game?.natal_artifact)renderNatalArtifact(game.natal_artifact);
  if(game?.map){
    const data=game;
    UtilityPanels.schedule('map',()=>{renderMap(data.map,data.auction_system);window.ExplorationPanel?.renderMap(data,mutate);});
  }
  if(game){
    window.NpcArt?.close();
    // Roster avatars already finish loading on their original connected rows.
    // Replacing the roster here can detach a subpage control during a click.
    if(event?.type!=='game:visual-ready')renderFaction(game.faction);
    renderWorldNpcs(game.world_npcs||[]);
    renderSocialPanels(game);
    renderEvent();
    window.PanelPages?.refresh(game.id);
  }
  renderButtons();
}
window.addEventListener('game:theme-change',refreshVisualPanels);
window.addEventListener('game:visual-ready',refreshVisualPanels);
boot().catch(error => toast(error.message));

function violenceButton(kind, person, label) {
  const button = document.createElement('button'); button.type = 'button'; button.className = 'danger relationship-interaction'; button.textContent = label;
  button.dataset.available = person.alive === false ? '0' : '1';
  button.disabled = busy || !game.player.alive || !!game.pending_event || !!game.trial?.active || !!game.imprisonment || person.alive === false;
  button.onclick = async () => {
    if (busy || button.disabled) return;
    const battle = !['captive', 'concubine'].includes(kind);
    const warning = battle ? '动手后，对方可能逃走，也可能杀了你。此举还会影响交情和队伍。' : '对方将直接死亡，此操作无法撤销。';
    if (!confirm(`${label}：${person.name}？\n${warning}`)) return;
    await mutate(`/api/games/${game.id}/relationship-violence`, {kind, target_id:person.id});
  };
  return button;
}


function cultivationIdentity(actor) {
  return [actor.path_name || '道统未明', actor.monster_species_name, actor.asura_route_name].filter(Boolean).join(' · ');
}

function renderAsura() {
  window.AsuraPanel.render(game, payload => mutate(`/api/games/${game.id}/asura`, payload),
    () => mutate(`/api/games/${game.id}/breakthrough`, {}));
}
