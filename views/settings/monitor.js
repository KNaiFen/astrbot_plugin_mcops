import { button, node, options, styleSettings } from './controls.js';

const fieldsFor = {
  add_external: ['name', 'host'],
  bind_managed: ['instance_id', 'name', 'host'],
  upgrade_to_managed: ['identifier', 'instance_id'],
  unbind_managed: ['identifier', 'host'],
  update: ['identifier', 'name', 'host'],
  delete: ['identifier'],
  purge: ['identifier'],
};
const actionLabels = {
  add_external: '添加外置服',
  bind_managed: '绑定 B 实例',
  upgrade_to_managed: '原地升级为托管服',
  unbind_managed: '解绑为外置服',
  update: '编辑服务器',
  delete: '归档服务器',
  purge: '彻底删除服务器',
};
const split = value => value.split(/[\s,，]+/).filter(Boolean);
const formatTime = seconds => seconds == null ? '—' : new Date(seconds * 1000).toLocaleString();

function parseScope(scope) {
  const clean = scope.replace(/^session:/, '');
  const parts = clean.split(':');
  if (parts.length === 3 && (parts[1] === 'GroupMessage' || parts[1] === 'group')) {
    return { title: `群 ${parts[2]}`, subtitle: parts[0], full: scope };
  }
  return { title: scope, subtitle: '', full: scope };
}

export function setupMonitor({ api, action, show }) {
  const $ = selector => document.querySelector(selector);
  const form = $('#monitor-server-form'), settings = $('#monitor-settings-form');
  const formTitle = $('#monitor-server-title');
  const fields = form.elements;
  const shares = $('#monitor-shares'), extras = $('#monitor-extras');
  const refresh = $('#monitor-refresh');

  function changeAction() {
    const current = fields.action.value;
    const visible = fieldsFor[current];
    for (const key of ['identifier', 'instance_id', 'name', 'host']) {
      const control = fields[key];
      control.disabled = !visible.includes(key);
      control.closest('label').hidden = control.disabled;
      control.required = !control.disabled && (
        key === 'identifier' || key === 'instance_id' || current === 'add_external'
      );
    }
  }
  fields.action.onchange = () => {
    formTitle.textContent = actionLabels[fields.action.value] || '添加或管理服务器';
    changeAction();
  };
  changeAction();

  function resetForm(scope = '') {
    form.reset();
    if (scope) fields.scope_id.value = scope;
    formTitle.textContent = '添加或管理服务器';
    changeAction();
  }

  function edit(scope, row, next) {
    form.reset();
    fields.scope_id.value = scope;
    fields.action.value = next;
    fields.identifier.value = row.id;
    if (next === 'update') {
      fields.name.value = row.name;
      fields.host.value = row.host;
    }
    formTitle.textContent = `${actionLabels[next] || '编辑服务器'}：#${row.id} ${row.name}`;
    changeAction();
    form.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    (next === 'upgrade_to_managed' ? fields.instance_id : next === 'unbind_managed' ? fields.host : fields.name).focus();
  }

  function quickServerAction(trigger, scope, row, kind, confirmText, doneText) {
    if (!window.confirm(confirmText)) return;
    action(trigger, async () => {
      await api('POST', 'monitor/servers', { scope_id: scope, action: kind, identifier: String(row.id) });
      await load({ config: false });
      show(doneText);
    });
  }

  function syncRulePlaceholders() {
    for (const [parent, text] of [
      [shares, '尚未配置群共享关系。'],
      [extras, '尚未配置玩家进出通报规则。'],
    ]) {
      const cards = parent.querySelectorAll('.monitor-rule-card');
      const empty = parent.querySelector('.monitor-empty-hint');
      if (!cards.length) {
        if (!empty) parent.append(node('p', text, 'hint monitor-empty-hint'));
      } else {
        empty?.remove();
        const prefix = parent === shares ? '共享规则' : '通报规则';
        cards.forEach((card, index) => {
          card.querySelector('.monitor-rule-label').textContent = `${prefix} #${index + 1}`;
        });
      }
    }
  }

  function rule(parent, row = {}) {
    parent.querySelector('.monitor-empty-hint')?.remove();
    const isShare = parent === shares;
    const card = node('div', null, 'rule-card monitor-rule-card');
    const head = node('div', null, 'monitor-rule-head');
    head.append(
      node('strong', isShare ? '共享规则' : '通报规则', 'monitor-rule-label'),
      button('移除', () => { card.remove(); syncRulePlaceholders(); }, 'quiet'),
    );
    const wrap = node('div', null, 'setting-group');
    function field(key, title, value = '', placeholder = '') {
      const label = node('label', title);
      const input = node('input');
      input.name = key;
      if (typeof value === 'boolean') {
        input.type = 'checkbox';
        input.checked = value;
      } else {
        input.value = value;
        if (placeholder) input.placeholder = placeholder;
        input.required = key === 'main_group_id';
      }
      label.append(input);
      wrap.append(label);
    }
    field('main_group_id', '主群', row.main_group_id ?? '', '平台ID:GroupMessage:群号 或 纯群号');
    field('enabled', '启用规则', row.enabled ?? true);
    if (isShare) {
      field('child_group_ids', '共享子群', row.child_group_ids?.join(' ') ?? '', '多个群号用空格分隔');
    } else {
      field('notify_player_changes_enabled', '发送玩家进出通报', row.notify_player_changes_enabled ?? true);
      field('notification_group_ids', '通报目标群', row.notification_group_ids?.join(' ') ?? '', '主群或共享子群群号');
      field('notification_server_ids', '通报服务器 ID', row.notification_server_ids?.join(' ') ?? '', '如 1 2 26');
    }
    card.append(head, wrap);
    parent.append(card);
    styleSettings(wrap);
    syncRulePlaceholders();
  }

  function ruleValues(parent) {
    return Array.from(parent.querySelectorAll('.monitor-rule-card'), card => Object.fromEntries(
      Array.from(card.querySelectorAll('input'), input => [
        input.name, input.type === 'checkbox' ? input.checked
          : input.name.endsWith('_ids') ? split(input.value) : input.value.trim(),
      ]),
    ));
  }

  function renderActiveServer(scope, row) {
    const item = node('article', null, 'data-item monitor-server-item');
    const head = node('div', null, 'monitor-row-head');
    const title = node('div', null, 'monitor-row-title');
    title.append(
      node('span', `#${row.id}`, 'badge monitor-id'),
      node('strong', row.name, 'monitor-server-name'),
      node(
        'span',
        row.source_kind === 'managed' ? `托管 · ${row.managed_instance}` : '外置公网',
        `instance-state${row.source_kind === 'managed' ? ' running' : ''}`,
      ),
    );
    head.append(title);
    const actions = node('div', null, 'data-actions');
    actions.append(
      button('编辑', () => edit(scope, row, 'update'), 'secondary'),
      row.source_kind === 'managed'
        ? button('解绑', () => edit(scope, row, 'unbind_managed'), 'secondary')
        : button('升级为托管服', () => edit(scope, row, 'upgrade_to_managed'), 'secondary'),
    );
    const archiveBtn = button('归档', () => quickServerAction(
      archiveBtn, scope, row, 'delete',
      `确定归档 #${row.id} ${row.name}？历史趋势将保留，服务器会移至页面底部「已归档服务器」。`,
      `已归档 #${row.id} ${row.name}。`,
    ), 'quiet');
    actions.append(archiveBtn);
    head.append(actions);
    item.append(head);
    const meta = row.host ? `公开地址：${row.host}` : '未设置公开地址';
    item.append(node('p', meta, 'hint monitor-row-meta'));
    return item;
  }

  function renderArchivedServer(scope, row, sharedMain) {
    const info = parseScope(scope);
    const item = node('article', null, 'data-item monitor-server-item is-archived');
    const head = node('div', null, 'monitor-row-head');
    const title = node('div', null, 'monitor-row-title');
    title.append(
      node('span', `#${row.id}`, 'badge monitor-id'),
      node('strong', row.name, 'monitor-server-name'),
      node('span', '已归档', 'instance-state'),
    );
    if (sharedMain) title.append(node('span', '共享子群（已暂停独立采样）', 'badge'));
    const actions = node('div', null, 'data-actions');
    const purgeBtn = button('彻底删除', () => quickServerAction(
      purgeBtn, scope, row, 'purge',
      `彻底删除 #${row.id} ${row.name} 后将永久清除全部历史趋势且编号不复用，确定继续？`,
      `已彻底删除 #${row.id} ${row.name}。`,
    ), 'quiet');
    actions.append(purgeBtn);
    head.append(title, actions);
    item.append(head);
    const scopeLabel = info.subtitle ? `${info.title}（${info.subtitle}）` : info.title;
    const sourceLabel = row.source_kind === 'managed' ? `原托管 · ${row.managed_instance}` : '原外置公网';
    const hostLabel = row.host || '无公开地址';
    item.append(node('p', `所属群：${scopeLabel} · ${sourceLabel} · ${hostLabel} · 归档于 ${formatTime(row.deleted_time)}`, 'hint monitor-row-meta'));
    if (sharedMain) item.append(node('p', `这是共享前的历史记录，不会出现在共享列表中。维护共享列表请操作主群 ${sharedMain}。`, 'hint'));
    return item;
  }

  async function load({ config = true } = {}) {
    const data = await api('GET', 'monitor/overview');
    const shared = new Map(Object.entries(data.shared_child_scopes));
    $('#monitor-b-status').textContent = data.b_error
      ? `B 端未连接：${data.b_error}`
      : `B 端已连接 · 发现 ${data.b_instances.length} 台托管实例`;
    const select = fields.instance_id;
    options(select, [['', '请选择 B 实例'], ...data.b_instances.map(row => [
      row.instance, row.instance + (row.is_test ? '（测试服）' : ''),
    ])]);

    const suggestions = new Set(Object.keys(data.scopes));
    for (const main of shared.values()) suggestions.add(main);
    for (const platform of data.platforms) suggestions.add(platform.id + ':GroupMessage:');
    $('#monitor-scope-options').replaceChildren(...Array.from(suggestions, value => {
      const item = node('option');
      item.value = value;
      return item;
    }));

    const scopesEl = $('#monitor-scopes');
    scopesEl.replaceChildren();
    const archivedEntries = [];
    let activeScopeCount = 0;

    for (const [scope, rows] of Object.entries(data.scopes)) {
      const activeRows = rows.filter(row => row.deleted_time == null);
      const deletedRows = rows.filter(row => row.deleted_time != null);
      for (const row of deletedRows) archivedEntries.push([scope, row]);
      if (!activeRows.length) continue;
      activeScopeCount += 1;

      const sharedMain = shared.get(scope);
      const info = parseScope(scope);
      const block = node('div', null, 'instance monitor-scope');
      const heading = node('div', null, 'instance-heading');
      const identity = node('div', null, 'instance-identity');
      identity.title = info.full;
      identity.append(node('span', info.title, 'instance-title'));
      if (info.subtitle) identity.append(node('span', info.subtitle, 'hint'));
      identity.append(node('span', `${activeRows.length} 台${sharedMain ? '历史记录' : '在用'}`, 'instance-state running'));
      if (sharedMain) identity.append(node('span', '共享子群（已暂停独立采样）', 'badge'));
      heading.append(identity);
      const addHere = button(sharedMain ? '添加到主群' : '添加到此群', () => {
        resetForm(sharedMain || scope);
        form.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        fields.action.focus();
      }, 'secondary');
      heading.append(node('div', null, 'actions'));
      heading.lastElementChild.append(addHere);

      const body = node('div', null, 'instance-body');
      if (sharedMain) body.append(node('p', `以下为共享前的历史记录，不会出现在共享列表中。维护共享列表请操作主群 ${sharedMain}。`, 'hint'));
      const list = node('div', null, 'data-list');
      for (const row of activeRows) list.append(renderActiveServer(scope, row));
      body.append(list);
      block.append(heading, body);
      scopesEl.append(block);
    }

    if (!activeScopeCount) {
      scopesEl.append(node('p', '尚无在用服务器，可在下方「添加或管理服务器」新增外置服或绑定 B 实例。', 'hint'));
    }

    const archivedSummary = $('#monitor-archived-summary');
    const archivedList = $('#monitor-archived-list');
    archivedSummary.textContent = `已归档服务器（${archivedEntries.length} 台）`;
    archivedList.replaceChildren();
    if (!archivedEntries.length) {
      archivedList.append(node('p', '当前没有已归档服务器。', 'hint'));
    } else {
      for (const [scope, row] of archivedEntries) {
        archivedList.append(renderArchivedServer(scope, row, shared.get(scope)));
      }
    }

    if (config) {
      shares.replaceChildren();
      extras.replaceChildren();
      for (const row of data.config.monitor_group_shares) rule(shares, row);
      for (const row of data.config.monitor_group_extras) rule(extras, row);
      syncRulePlaceholders();
    }
  }

  form.onsubmit = event => {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(form));
    if (body.action === 'purge' && !window.confirm('彻底删除后无法恢复历史趋势，确定继续？')) return;
    if (body.action === 'unbind_managed' && !body.host) delete body.host;
    action(event.submitter, async () => {
      await api('POST', 'monitor/servers', body);
      await load({ config: false });
      resetForm(body.scope_id.trim());
      show('服务器设置已更新。');
    });
  };
  settings.onsubmit = event => {
    event.preventDefault();
    action(event.submitter, async () => {
      await api('POST', 'monitor/settings', {
        monitor_group_shares: ruleValues(shares),
        monitor_group_extras: ruleValues(extras),
      });
      await load();
      show('监控设置已保存。');
    });
  };
  $('#monitor-open-add').onclick = () => {
    resetForm();
    form.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    fields.scope_id.focus();
  };
  $('#monitor-server-reset').onclick = () => resetForm();
  $('#monitor-add-share').onclick = () => rule(shares);
  $('#monitor-add-extra').onclick = () => rule(extras);
  refresh.onclick = () => action(refresh, () => load());
  function open() {
    if (location.hash === '#monitor') action(refresh, () => load());
  }
  window.addEventListener('hashchange', open);
  open();
}
