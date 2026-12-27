'use strict';

const $ = id => document.getElementById(id);
const modules = {quotation:'报价单', pi:'PI', cipl:'CI&PL', acquisition:'新客开发', private_dev:'私域开发', email:'邮件生成'};
const endpoints = {
  summary: ['总览', 'summary', '区分独立成果与操作次数，按六个业务模块展开。'],
  employees: ['员工统计', 'employees', '按日期查看授权范围内的员工及工作量。'],
  employeeSummary: ['员工汇总', 'employees/{id}/summary', '查看指定员工的成果、操作和月度汇总。'],
  activities: ['员工动态', 'employees/{id}/activities', '查看操作时间、来源和事件明细。'],
  records: ['模块记录', 'modules/{module}/records', '分页查看业务成果及原始记录。'],
  trends: ['趋势', 'trends', '按日或月查看成果与操作次数。'],
  metrics: ['指标定义', 'metrics', '查看各模块的统计口径和当前值。'],
  health: ['采集健康', 'health', '查看统计库、待补偿事件和同步状态。'],
};
const outcomes = {
  quotation:'record_count', pi:'record_count', cipl:'record_count',
  acquisition:'discovered_count', private_dev:'customer_count', email:'independent_work_count',
};
const labels = {
  record_count:'单据数', discovered_count:'发现客户', customer_count:'客户数',
  independent_work_count:'独立邮件', independent_outcome_count:'独立成果',
  operation_event_count:'操作次数', realtime_outcome_count:'实时成果', backfill_outcome_count:'历史回填成果',
  realtime_event_count:'实时操作', backfill_event_count:'历史回填操作',
  create:'新建', update:'修改', convert_to_pi:'转 PI', generate:'正式生成', archive:'归档结果',
  discover:'发现', analyze:'分析', review:'核实', confirm:'人工确认', draft:'草稿',
  followup_sync:'跟进同步', html_copy:'HTML 复制', eml_export:'EML 导出', png_export:'PNG 导出',
  pending_spool_events:'待补偿事件', replayed_spool_events:'本次补偿', journal_mode:'日志模式',
  checked_at:'检查时间', database_ok:'数据库可用', status:'状态', analyzed_count:'已分析',
  reviewed_count:'已核实', draft_count:'草稿数', total_amount:'金额合计',
  record_id:'记录编号', doc_no:'单据编号', customer_name:'客户名称', company_name:'公司名称',
  archive_status:'归档结果', succeeded:'成功', failed:'失败', local:'本地', server:'服务器',
  realtime:'服务端采集', client_report:'客户端上报', backfill:'历史回填',
  healthy:'正常', degraded:'有待补偿事件', unavailable:'不可用', unknown:'日期不明',
};
const state = {view:'summary', token:'', user:null, page:1, module:'quotation', employee:'', granularity:'day', request:null};
const prefix = '/api/work-analytics/';
const num = new Intl.NumberFormat('zh-CN', {maximumFractionDigits:2});

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}
function button(text, action, className) {
  const element = node('button', text, className);
  element.type = 'button';
  element.addEventListener('click', action);
  return element;
}
function display(value) {
  if (value == null || value === '') return '—';
  if (typeof value === 'number') return num.format(value);
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (typeof value === 'string') return labels[value] || value;
  return JSON.stringify(value);
}
function descriptionList(values) {
  const list = node('dl');
  for (const [key, value] of Object.entries(values || {})) {
    list.append(node('dt', labels[key] || key), node('dd', display(value)));
  }
  return list;
}
function stats(data) {
  const grid = node('div', null, 'kpis');
  for (const key of ['independent_outcome_count', 'operation_event_count', 'realtime_outcome_count', 'backfill_outcome_count']) {
    const card = node('article', null, 'card');
    card.append(node('div', labels[key]), node('strong', display(data?.totals?.[key])));
    grid.append(card);
  }
  const detail = node('div', null, 'modules');
  for (const [key, title] of Object.entries(modules)) {
    const value = data?.modules?.[key];
    if (!value) continue;
    const card = node('article', null, 'card');
    card.append(node('h3', title),
      descriptionList({independent_outcome_count:value.independent_outcomes?.[outcomes[key]],
        operation_event_count:value.operation_events?.total_events, ...value.operation_events?.actions}),
      button('查看记录', () => {state.module = key; selectView('records');}));
    detail.append(card);
  }
  return [grid, detail];
}
function table(columns, rows) {
  if (!rows?.length) return node('p', '当前范围内暂无记录。');
  const wrap = node('div', null, 'scroll');
  const grid = node('table');
  const header = grid.createTHead().insertRow();
  columns.forEach(([title]) => header.append(node('th', title)));
  const body = grid.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const [, read] of columns) {
      const td = tr.insertCell();
      const value = read(row);
      if (value instanceof HTMLElement) td.append(value);
      else td.textContent = display(value);
    }
  }
  wrap.append(grid);
  return wrap;
}
function recordDetails(row) {
  const detail = node('details');
  detail.append(node('summary', '查看'), node('pre', JSON.stringify(row, null, 2)));
  return detail;
}
function trendTable(rows, dateKey) {
  const max = Math.max(1, ...rows.map(row => Number(row.operation_event_count) || 0));
  return table([
    ['时间', row => row[dateKey]], ['独立成果', row => row.independent_outcome_count],
    ['操作次数', row => {
      const cell = node('span');
      const bar = node('progress');
      bar.max = max;
      bar.value = Number(row.operation_event_count) || 0;
      bar.setAttribute('aria-label', '操作次数');
      cell.append(bar, document.createTextNode(display(row.operation_event_count)));
      return cell;
    }],
  ], rows);
}
function show(data, view) {
  const content = $('content');
  if (view === 'summary') content.append(...stats(data));
  if (view === 'employees') content.append(table([
    ['员工', row => row.employee_name || row.employee_id], ['部门', row => row.department_name],
    ['区域', row => row.region], ['成果', row => row.independent_outcome_count], ['操作', row => row.operation_event_count],
    ['查看', row => {
      const tools = node('span');
      const jump = target => {state.employee = row.employee_id; selectView(target);};
      tools.append(button('汇总', () => jump('employeeSummary')), ' ', button('动态', () => jump('activities')));
      return tools;
    }],
  ], data.items));
  if (view === 'employeeSummary') content.append(...stats(data.summary || data),
    node('h3', '月度汇总（全部来源）'), trendTable(data.monthly_breakdown || [], 'month'));
  if (view === 'activities') content.append(table([
    ['操作时间', row => row.occurred_at], ['模块', row => modules[row.module] || row.module],
    ['操作', row => row.action], ['来源', row => row.source_type],
    ['归档结果', row => row.payload?.archive_status], ['明细', recordDetails],
  ], data.items));
  if (view === 'records') content.append(table([
    ['日期', row => row.record_date], ['员工', row => row.employee_name || row.employee_id],
    ['编号或主题', row => row.doc_no || row.subject || row.lead_id || row.customer_id || row.record_id],
    ['客户', row => row.customer_name || row.company_name || row.customer_company],
    ['来源', row => row.source_type], ['明细', recordDetails],
  ], data.items));
  if (view === 'trends') content.append(trendTable(data.series || [], 'period'));
  if (view === 'metrics') {
    const cards = node('div', null, 'modules');
    for (const [key, definitions] of Object.entries(data.definitions?.modules || data.definitions || {})) {
      const card = node('article', null, 'card');
      card.append(node('h3', modules[key] || key), node('p', typeof definitions === 'string' ? definitions :
        Object.values(definitions || {}).map(value => typeof value === 'string' ? value : JSON.stringify(value)).join(' ')));
      cards.append(card);
    }
    content.append(cards);
  }
  if (view === 'health') content.append(descriptionList(Object.fromEntries(
    ['status', 'database_ok', 'journal_mode', 'pending_spool_events', 'replayed_spool_events', 'checked_at']
      .filter(key => key in data).map(key => [key, data[key]])
  )));
}
async function request(path, {body, signal, token = state.token} = {}) {
  const headers = {Accept:'application/json'};
  if (token) headers.Authorization = 'Bearer ' + token;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, {method:body === undefined ? 'GET' : 'POST', headers, signal,
    body:body === undefined ? undefined : JSON.stringify(body), cache:'no-store', redirect:'error'});
  const result = await response.json();
  if (!response.ok || !result.ok) {
    const error = new Error(result.message || `请求失败（${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return {payload:result.data ?? result.result, raw:result, status:response.status};
}
function setStatus(message, error = false) {
  $('status').textContent = message;
  $('status').classList.toggle('error', error);
}
function endpoint(view) {
  return prefix + endpoints[view][1].replace('{id}', encodeURIComponent(state.employee)).replace('{module}', state.module);
}
function renderOptions() {
  $('options').replaceChildren();
  if (['activities', 'employeeSummary'].includes(state.view)) {
    const field = node('label', '员工账号');
    const input = node('input');
    input.value = state.employee;
    input.required = true;
    input.readOnly = state.user.role !== 'admin';
    input.addEventListener('change', () => {state.employee = input.value.trim(); state.page = 1; load();});
    field.append(input);
    $('options').append(field);
  }
  const option = state.view === 'records' ? ['业务模块', 'module', modules] :
    state.view === 'trends' ? ['汇总粒度', 'granularity', {day:'按日', month:'按月'}] : null;
  if (option) {
    const [title, key, choices] = option;
    const field = node('label', title);
    const select = node('select');
    for (const [value, caption] of Object.entries(choices)) {
      const item = node('option', caption);
      item.value = value;
      select.append(item);
    }
    select.value = state[key];
    select.addEventListener('change', () => {state[key] = select.value; state.page = 1; load();});
    field.append(select);
    $('options').append(field);
  }
}
function selectView(view) {
  state.view = view;
  state.page = 1;
  if (!state.token) {$('login').elements.username.focus(); return;}
  for (const tab of $('tabs').children) {
    if (tab.dataset.view === view) tab.setAttribute('aria-current', 'page');
    else tab.removeAttribute('aria-current');
  }
  $('view-title').textContent = endpoints[view][0];
  $('view-description').textContent = endpoints[view][2] +
    (['employees','trends'].includes(view) ? ' 此接口按全部来源汇总。' : '');
  renderOptions();
  load();
}
function clearResults() {
  $('content').replaceChildren();
  $('raw').textContent = '';
  $('request-url').textContent = '';
  $('raw-panel').hidden = true;
  $('raw-panel').open = false;
  $('pagination').hidden = true;
}
async function load() {
  if (!state.token) return;
  state.request?.abort();
  const controller = new AbortController();
  state.request = controller;
  const view = state.view;
  const params = new URLSearchParams();
  if (view !== 'health') {
    const filters = $('filters').elements;
    for (const key of ['start_date','end_date','source_type']) {
      if (key === 'source_type' && ['employees','trends'].includes(view)) continue;
      if (filters[key].value) params.set(key, filters[key].value);
    }
    params.set('include_unknown_date', filters.include_unknown_date.checked);
  }
  if (['employees','activities','records'].includes(view)) {
    params.set('page', state.page);
    params.set('page_size', 25);
  }
  if (view === 'trends') params.set('granularity', state.granularity);
  clearResults();
  if (['employeeSummary','activities'].includes(view) && !state.employee) {
    setStatus('请输入员工账号。', true);
    return;
  }
  setStatus('正在查询…');
  const path = endpoint(view) + (params.size ? '?' + params : '');
  try {
    const {payload, raw, status} = await request(path, {signal:controller.signal});
    if (controller.signal.aborted) return;
    show(payload, view);
    $('raw').textContent = JSON.stringify(raw, null, 2);
    $('request-url').textContent = `GET ${path} · HTTP ${status}`;
    $('raw-panel').hidden = false;
    setStatus('查询成功');
    if (payload.pagination) {
      const {page, page_size, total} = payload.pagination;
      const pages = Math.max(1, Math.ceil(total / page_size));
      $('pagination').hidden = false;
      $('page-label').textContent = `第 ${page} / ${pages} 页 · 共 ${total} 条`;
      $('previous').disabled = page <= 1;
      $('next').disabled = page >= pages;
    }
  } catch (error) {
    if (controller.signal.aborted) return;
    if (error.status === 401) endSession('登录已过期，请重新登录。');
    else setStatus(error.message, true);
  }
}
function endSession(message = '') {
  state.request?.abort();
  state.token = '';
  state.user = null;
  state.employee = '';
  clearResults();
  $('workspace').hidden = true;
  $('login-panel').hidden = false;
  $('logout').hidden = true;
  $('identity').textContent = '内网 · 未登录';
  $('login-error').textContent = message;
}
for (const [key, [title, path]] of Object.entries(endpoints)) {
  const tab = button(title, () => selectView(key));
  tab.dataset.view = key;
  $('tabs').append(tab);
  const entry = button(title, () => selectView(key), 'endpoint');
  entry.append(node('code', 'GET ' + prefix + path));
  $('catalogue').append(entry);
}
$('login').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector('button');
  submit.disabled = true;
  $('login-error').textContent = '';
  try {
    const {payload} = await request('/session/login', {body:{username:form.elements.username.value.trim(), password:form.elements.password.value}});
    if (payload.user.must_change_password) {
      await request('/session/logout', {body:{}, token:payload.token}).catch(() => {});
      throw new Error('请先在 KULON TOOL 客户端修改初始密码。');
    }
    state.token = payload.token;
    state.user = payload.user;
    state.employee = payload.user.username;
    $('identity').textContent = (payload.user.display_name || payload.user.username) +
      (payload.user.role === 'admin' ? ' · 管理员' : ' · 个人统计');
    $('workspace').hidden = false;
    $('login-panel').hidden = true;
    $('logout').hidden = false;
    selectView(state.view);
  } catch (error) {
    $('login-error').textContent = error.message;
  } finally {
    form.elements.password.value = '';
    submit.disabled = false;
  }
});
$('logout').addEventListener('click', () => {
  const token = state.token;
  endSession();
  request('/session/logout', {body:{}, token}).catch(() => {});
});
$('filters').addEventListener('submit', event => {event.preventDefault(); state.page = 1; load();});
$('options').addEventListener('submit', event => {event.preventDefault(); load();});
$('refresh').addEventListener('click', load);
$('previous').addEventListener('click', () => {state.page -= 1; load();});
$('next').addEventListener('click', () => {state.page += 1; load();});
