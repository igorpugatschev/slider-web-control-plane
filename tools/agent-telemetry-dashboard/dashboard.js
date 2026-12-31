// Локальный клиент. Содержимое БД выводится как текст, не как HTML.
const $ = id => document.getElementById(id);
const fmt = value => value == null ? 'Нет данных' : new Intl.NumberFormat('ru-RU').format(value);
const date = value => value ? new Date(value).toLocaleString('ru-RU') : 'Нет данных';
const interval = value => value == null ? 'Нет данных' : value < 1000 ? `${fmt(Math.round(value))} мс` : `${fmt(Math.round(value / 1000))} с`;
const short = value => value ? value.slice(0, 12) : 'Неизвестна';
let mode = 'history', historyData, current, page = 0, request = 0;
const PAGE_SIZE = 60;

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (className) el.className = className;
  return el;
}
function openButton(s, text = short(s.session_id)) {
  const b = node('button', text);
  b.onclick = () => openSession(s.session_id, s.client);
  return b;
}
function cards(target, entries) {
  $(target).replaceChildren(...entries.map(([title, value, note]) => {
    const panel = node('div', null, 'panel');
    panel.append(node('h2', title), node('div', value, 'value'), node('small', note));
    return panel;
  }));
}
async function api(url) {
  const response = await fetch(url, { cache: 'no-store' });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Не удалось прочитать данные');
  return data;
}
async function load() {
  const id = ++request;
  $('loading').classList.remove('hidden'); $('error').classList.add('hidden');
  try {
    const params = new URLSearchParams({ days: $('period').value, client: $('client').value, model: $('model').value, mode });
    const data = await api('/api/history?' + params);
    if (id !== request) return;
    historyData = data;
    const model = $('model').value;
    $('model').replaceChildren(new Option('Все', ''), ...data.models.map(m => new Option('ID ' + short(m), m)));
    $('model').value = data.models.includes(model) ? model : '';
    renderHealth(data.health);
    $('scope').textContent = `${data.scope} Обновлено: ${date(data.generated_at)}. ${mode === 'now' ? 'Сейчас: события за последние 15 минут; тишина не означает зависание.' : 'Завершение считается подтверждённым только при явном session.ended.'} ${data.truncated ? '⚠ Выборка усечена до ' + data.event_limit + ' последних событий; показатели частичные.' : ''} Событий без сессии: ${fmt(data.unscoped_events)}.`;
    const t = data.totals;
    cards('stats', [['Сессии', fmt(data.sessions.length), 'Полнота не подтверждена'],
      ['Токены вход / выход', `${fmt(t.tokens.input)} / ${fmt(t.tokens.output)}`, 'Только model.finished; стоимость неизвестна'],
      ['Ошибки инструментов / модели', `${fmt(t.errors)} / ${fmt(t.model_errors)}`, `${fmt(t.calls)} завершений инструментов · ${fmt(t.retries)} повторов`],
      ['Интервал p50 / p95', `${interval(t.p50_ms)} / ${interval(t.p95_ms)}`, `${fmt(t.measured_intervals)} измерений; не чистое время`]]);
    renderCharts(data.daily); renderSignals(); renderSessions();
  } catch (error) { if (id === request) showError(error); }
  finally { if (id === request) $('loading').classList.add('hidden'); }
}
function showError(error) {
  $('error').textContent = `${error.message}. Показанные ранее данные могут быть устаревшими. Нажмите «Обновить».`;
  $('error').classList.remove('hidden');
}
function renderHealth(h) {
  const box = $('health'); box.replaceChildren();
  box.append(node('small', 'Состояние прочитано: ' + date(h.observed_at)));
  box.append(node('p', `Сбор ${h.enabled ? 'включён' : 'выключен'} · полнота: не подтверждена · БД + WAL: ${fmt(Math.round((h.storage.database_bytes + h.storage.wal_bytes) / 1048576))} МиБ / бюджет ${fmt(h.storage.limit_bytes / 1048576)} МиБ`));
  box.append(node('p', `Доступная история наблюдений: ${date(h.span.first)} — ${date(h.span.last)}`));
  box.append(node('p', 'Последняя запись: ' + (h.clients.map(c => `${c.client}: ${date(c.last_written)}`).join(' · ') || 'Нет данных')));
  box.append(node('p', h.incomplete_clients.length ? `⚠ Исторические потери: ${h.incomplete_clients.join(', ')}. Маркеры сохраняют факт, а не объём потерь.` : 'Известных маркеров потерь нет; это не доказательство полноты.', 'yellow'));
  box.append(node('p', h.gaps.join(' '), 'muted'));
  for (const a of h.alerts.alerts || []) if (a.state !== 'OK') box.append(node('p', `${a.state} · ${a.id} · ${a.metric}: ${JSON.stringify(a.value)} · ${a.detail}`, 'yellow'));
}
function renderCharts(days) {
  const colors = ['#83baff', '#b99ae8', '#82cf97', '#ffce75'];
  const models = [...new Set(days.flatMap(d => d.by_model.map(m => m.model_id)))];
  const maxTokens = Math.max(1, ...days.map(d => (d.tokens.input || 0) + (d.tokens.output || 0)));
  const maxErrors = Math.max(1, ...days.map(d => d.errors + d.model_errors + d.retries));
  for (const target of ['tokenChart', 'errorChart']) $(target).replaceChildren();
  for (const d of days) {
    for (const target of ['tokenChart', 'errorChart']) {
      const row = node('div', null, 'chartrow'), bar = node('div', null, 'chartbar');
      row.append(node('small', target === 'tokenChart' ? `${d.day} · вход ${fmt(d.tokens.input)} / выход ${fmt(d.tokens.output)}` : `${d.day} · ошибки ${d.errors + d.model_errors} / повторы ${d.retries}`));
      const series = target === 'tokenChart' ? d.by_model.map(m => [m.model_id, (m.tokens.input || 0) + (m.tokens.output || 0), colors[models.indexOf(m.model_id) % colors.length]])
        : [['Ошибки', d.errors + d.model_errors, '#ff8585'], ['Повторы', d.retries, '#ffce75']];
      for (const [label, value, color] of series) if (value) {
        const segment = node('span', null, 'segment'); segment.style.width = `${value / (target === 'tokenChart' ? maxTokens : maxErrors) * 100}%`;
        segment.style.backgroundColor = color; segment.title = `${label}: ${fmt(value)}`; bar.append(segment);
      }
      row.append(bar); $(target).append(row);
    }
  }
  $('tokenChart').append(node('p', models.map((m, i) => `${i + 1}: ID ${short(m)}`).join(' · ') || 'Нет измеренных токенов', 'legend'));
  if (!days.length) $('errorChart').append(node('p', 'Нет событий', 'muted'));
}
function observation(target, s, text) {
  const row = node('div', null, 'row'); row.append(node('span', text), openButton(s, 'Открыть сессию')); $(target).append(row);
}
function renderSignals() {
  $('alerts').replaceChildren(); $('candidates').replaceChildren();
  const sessions = historyData.sessions;
  for (const s of sessions.filter(s => s.errors || s.model_errors || s.retries >= 5).slice(0, 5)) observation('alerts', s,
    `${s.client} · ошибки: ${s.errors} инструментов, ${s.model_errors} модели; повторы: ${s.retries}`);
  if (!$('alerts').children.length) $('alerts').append(node('p', 'В выборке нет ошибок или серии ≥ 5 повторов. Это не оценка качества.', 'muted'));
  const candidates = [['errors', 'ошибок инструментов'], ['p95_ms', 'мс p95 наблюдаемого интервала']];
  for (const [key, label] of candidates) {
    const s = [...sessions].sort((a,b) => (b[key] || 0) - (a[key] || 0))[0];
    if (s?.[key]) observation('candidates', s, `${fmt(s[key])} ${label} · ${s.client}`);
  }
  if (!$('candidates').children.length) $('candidates').append(node('p', 'Недостаточно измерений', 'muted'));
}
function renderSessions() {
  if (!historyData) return;
  const q = $('query').value.trim().toLowerCase(), key = $('sort').value;
  const sessions = historyData.sessions.filter(s => `${s.session_id} ${s.tasks.join(' ')}`.includes(q));
  sessions.sort((a,b) => key === 'last' ? b.last.localeCompare(a.last) : (key === 'input' ? (b.tokens.input || 0) - (a.tokens.input || 0) : (b[key] || 0) - (a[key] || 0)));
  $('sessions').replaceChildren(...sessions.map(s => {
    const tr = node('tr'), identity = node('td');
    identity.append(openButton(s), node('br'), node('small', date(s.last)), node('br'), node('small', s.tasks.length ? `Задачи: ${s.tasks.join(', ')}` : 'Связь с задачей не задана'));
    const model = node('td', s.client); model.append(node('br'), node('small', s.models.map(short).join(', ') || 'Модель неизвестна'));
    const state = node('td', `Непарные: ${s.unpaired_started} / ${s.unpaired_finished}`);
    state.append(node('br'), node('small', s.ended ? 'Есть session.ended' : s.recent ? 'Недавние события; завершение не подтверждено' : 'Завершение не подтверждено'));
    tr.append(identity, model, node('td', `${fmt(s.tokens.input)} / ${fmt(s.tokens.output)}`), node('td', `${s.errors} / ${s.calls} · модель: ${s.model_errors}`), state);
    return tr;
  }));
  $('empty').classList.toggle('hidden', sessions.length > 0);
}
async function openSession(session, client) {
  $('loading').classList.remove('hidden'); $('error').classList.add('hidden');
  try {
    current = await api('/api/trace?' + new URLSearchParams({ session, client }));
    renderHealth(current.health);
    $('history').classList.add('hidden'); $('session').classList.remove('hidden');
    $('sessionTitle').textContent = `${client} · сессия ${short(session)}`;
    $('sessionNotice').textContent = `Полнота не подтверждена. Непарные начала / завершения: ${current.unpaired_started} / ${current.unpaired_finished}. ${current.truncated ? '⚠ Трейс усечён до первых 100000 событий.' : ''} Начало может быть обрезано retention. Интервалы не равны времени исполнения; question включает ожидание пользователя.`;
    $('passport').textContent = `ID: ${session} · модели: ${current.models.join(', ') || 'неизвестны'} · задачи: ${current.tasks.join(', ') || 'явной связи нет'} · окно: ${date(current.first)} — ${date(current.last)} · ${current.ended ? 'есть session.ended' : 'завершение не подтверждено'}`;
    cards('sessionStats', [['События / вызовы', `${fmt(current.events.length)} / ${fmt(current.calls)}`, 'Наблюдаемое продвижение, не процент готовности'],
      ['Токены вход / выход', `${fmt(current.tokens.input)} / ${fmt(current.tokens.output)}`, `Reasoning ${fmt(current.tokens.reasoning)} · кэш чтение ${fmt(current.tokens.cache_read)}, запись ${fmt(current.tokens.cache_write)}; поля могут пересекаться`],
      ['Ошибки / повторы', `${current.errors + current.model_errors} / ${current.retries}`, `${current.errors} инструментов + ${current.model_errors} модели; восстановление проверяется по событиям`],
      ['Окно / p95', `${interval(current.window_ms)} / ${interval(current.p95_ms)}`, 'Окно от первого до последнего события, не рабочее время']]);
    $('quality').textContent = current.quality;
    $('tools').replaceChildren(...current.tools.map(tool => {
      const tr = node('tr');
      tr.append(node('td', tool.tool || 'Неизвестен'), node('td', `${tool.calls} / ${tool.errors}`),
        node('td', `${interval(tool.p50_ms)} / ${interval(tool.p95_ms)} / ${interval(tool.max_ms)}`));
      return tr;
    }));
    page = 0; $('eventFilter').value = 'all'; renderEvents(); window.scrollTo(0, 0);
  } catch (error) { showError(error); }
  finally { $('loading').classList.add('hidden'); }
}
function filteredEvents() {
  const f = $('eventFilter').value;
  return current.events.filter(e => f === 'all' || (f === 'tool' && e.event_type.startsWith('tool.'))
    || (f === 'model' && e.event_type.startsWith('model.'))
    || (f === 'error' && (e.status === 'error' || e.event_type.endsWith('.failed') || e.event_type === 'retry.scheduled'))
    || (f === 'long' && e.duration_ms > 30000));
}
function renderEvents() {
  const all = filteredEvents(), rows = all.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const spanMap = new Map(current.spans.map(s => [s.call_id, s]));
  $('timeline').replaceChildren(...rows.map(e => {
    const row = node('div'), b = node('button', `+${interval(Date.parse(e.time) - Date.parse(current.first))} · ${e.tool || e.event_type} · ${e.status || ''}${e.duration_ms != null ? ' · ' + interval(e.duration_ms) : ''}`, 'event');
    if (e.status === 'error' || e.event_type.endsWith('.failed')) b.classList.add('red');
    b.onclick = () => showEvent(e, spanMap.get(e.call_id)); row.append(b);
    if (e.event_type === 'tool.finished' && e.duration_ms != null) {
      const track = node('div', null, 'track'), bar = node('div', null, 'bar');
      bar.style.width = `${Math.min(100, e.duration_ms / Math.max(current.window_ms, 1) * 100)}%`;
      track.append(bar); row.append(track);
    }
    return row;
  }));
  if (!rows.length) $('timeline').append(node('p', 'Нет событий по фильтру', 'empty'));
  $('page').textContent = `${all.length ? page * PAGE_SIZE + 1 : 0}–${Math.min((page + 1) * PAGE_SIZE, all.length)} из ${all.length}`;
  $('prev').disabled = page === 0; $('next').disabled = (page + 1) * PAGE_SIZE >= all.length;
  if (rows[0]) showEvent(rows[0], spanMap.get(rows[0].call_id)); else $('details').textContent = 'Выберите другой фильтр';
}
function showEvent(e, span) {
  const related = e.call_id ? current.events.filter(x => x.call_id === e.call_id) : [e];
  const note = e.event_type.startsWith('tool.') ? span ? 'Спан связан по call_id.' : 'Непарное событие: начало или завершение не наблюдалось.' : 'Отдельное событие; последовательность не доказывает причинную связь.';
  $('details').textContent = `${note}\n${e.tool === 'question' ? 'Интервал включает ожидание пользователя.\n' : ''}${span ? JSON.stringify(span, null, 2) + '\n' : ''}\n${related.map(x => JSON.stringify(x, null, 2)).join('\n\n')}`;
}
for (const id of ['period', 'client', 'model']) $(id).onchange = load;
for (const id of ['query', 'sort']) $(id).addEventListener(id === 'query' ? 'input' : 'change', renderSessions);
$('refresh').onclick = load;
$('refreshTrace').onclick = () => openSession(current.session_id, current.client);
$('eventFilter').onchange = () => { page = 0; renderEvents(); };
$('prev').onclick = () => { page--; renderEvents(); }; $('next').onclick = () => { page++; renderEvents(); };
$('back').onclick = () => { $('session').classList.add('hidden'); $('history').classList.remove('hidden'); };
for (const [id, value] of [['historyTab', 'history'], ['nowTab', 'now']]) $(id).onclick = () => {
  mode = value; $('historyTab').classList.toggle('selected', mode === 'history'); $('nowTab').classList.toggle('selected', mode === 'now'); load();
};
load();
