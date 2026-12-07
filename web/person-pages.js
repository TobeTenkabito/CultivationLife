/* Presentation only. Each page retains the original game controls. */
window.PersonPages = (() => {
  const root = document.querySelector('#player-details-dialog');
  const nav = root.querySelector('#profile-nav');
  function select(key) {
    for (const button of nav.children) {
      const selected = key === button.dataset.profilePage;
      button.setAttribute('aria-pressed', String(selected));
      document.getElementById(button.getAttribute('aria-controls')).hidden = !selected;
    }
    root.scrollTop = 0;
  }
  nav.addEventListener('click', event => {
    const button = event.target.closest('[data-profile-page]');
    if (button) select(button.dataset.profilePage);
  });
  root.addEventListener('close', () => select('overview'));
  const points = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 1});
  function rangeLabel(low, high) {
    const first = points.format(low), last = points.format(high);
    return first === last ? first : first+'–'+last;
  }
  function metric(text, low, high, scale, kind) {
    const {element} = GameUi;
    const cell = element('td'), wrap = element('div', undefined, 'attribute-metric '+kind);
    const track = element('span', undefined, 'attribute-track');
    track.setAttribute('aria-hidden', 'true');
    track.style.setProperty('--low', (100*low/scale)+'%');
    track.style.setProperty('--high', (100*high/scale)+'%');
    wrap.append(track, element('span', text, 'attribute-value'));
    cell.append(wrap);
    return cell;
  }
  function attributeSummary(player, labels, percent) {
    const {element} = GameUi;
    const attacks = player.attack_preview.map(source => Object.fromEntries(source.elements.map(part => {
      // Earlier neutral-target previews already contain the share and its final bonus.
      const multiplier = part.multiplier ?? part.share * (1 + part.bonus);
      return [part.element, 100*multiplier];
    })));
    const totals = attacks.map(attack => Object.values(attack).reduce((sum, damage) => sum+damage, 0));
    document.getElementById('profile-damage-total').textContent = rangeLabel(Math.min(...totals), Math.max(...totals))+' 点';
    document.getElementById('profile-damage-basis').textContent =
      '以 100 点基础伤害计，对手无护身、无抗性。'+(attacks.length>1?'区间取各出手的最低与最高值。':'');
    const rows = Object.entries(labels).map(([key, label]) => {
      const values = attacks.map(attack => attack[key] ?? 0);
      return {key, label, low: Math.min(...values), high: Math.max(...values), resist: player.attribute_resistances[key] ?? 0};
    });
    const scale = Math.max(100, ...rows.map(row => row.high));
    const body = document.getElementById('profile-attributes');
    body.replaceChildren();
    const active = rows.filter(row => row.high || row.resist).sort((a,b) => b.high-a.high || b.resist-a.resist);
    body.style.setProperty('--damage-digits', Math.max(1, ...active.map(row => rangeLabel(row.low,row.high).length))+'ch');
    for (const row of active) {
      const tr = element('tr'), label = element('th', row.label);
      tr.dataset.attribute = row.key;
      label.scope = 'row';
      tr.append(label, metric(rangeLabel(row.low, row.high), row.low, row.high, scale, 'damage'),
        metric(percent(row.resist), row.resist, row.resist, 1, 'resist'));
      body.append(tr);
    }
    const zero = document.getElementById('profile-zero-attributes');
    zero.hidden = active.length === rows.length;
    zero.textContent = zero.hidden ? '' : '其余 '+(rows.length-active.length)+' 项伤害与抵抗均为 0';
  }
  function combat(player, labels, percent) {
    attributeSummary(player, labels, percent);
    const attacks = document.querySelector('#profile-attacks');
    attacks.replaceChildren();
    const {element} = GameUi;
    const kinds = {technique:'功法', artifact:'法宝', body:'肉身'};
    for (const source of player.attack_preview) {
      const row = element('div', undefined, 'profile-attack');
      row.append(element('small', kinds[source.kind]), element('b', source.name));
      for (const part of source.elements) {
        const line = element('div', undefined, 'profile-damage-line');
        line.append(element('span', labels[part.element]+' '+percent(part.share)));
        if (part.bonus) line.append(element('strong', '伤害 +'+percent(part.bonus)));
        row.append(line);
      }
      attacks.append(row);
    }
  }
  return {select, combat, reveal(target) {
    const page = target?.closest('.profile-page');
    if (page?.hidden) select(page.id.slice('profile-'.length));
  }};
})();
