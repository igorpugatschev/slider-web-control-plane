import test from 'node:test';
import assert from 'node:assert/strict';
import { readLimits } from '../../.opencode/plugins/web-limits/usage.js';
import { watchLimits } from '../../.opencode/plugins/web-limits/watch.js';
import { formatLimits, limitsResponse } from '../../.opencode/plugins/web-limits/display.js';

test('открытая ранее панель получает только текст, новая — данные для локального отсчёта', () => {
  const data = { updatedAt: Date.now(), limits: [{ hours: 168, used: 58 }] };
  const legacy = limitsResponse(data);
  assert.deepEqual(Object.keys(legacy), ['text']);
  assert.match(legacy.text, /^Недельный лимит\n█{12}░{8} 58%\nОсталось: 42%/);
  assert.deepEqual(limitsResponse(data, true), data);
  assert.deepEqual(limitsResponse('Нет данных о лимитах', true), { text: 'Нет данных о лимитах' });
});

test('отсчёт до сброса меняется без изменения времени запроса и расхода', () => {
  const resetAt = new Date(2026, 11, 28, 11, 44).getTime();
  const updatedAt = resetAt - (5 * 1440 + 18 * 60 + 3) * 60_000;
  const data = { updatedAt, limits: [{ hours: 168, used: 57, resetAt }] };
  const text = formatLimits(data, updatedAt);
  assert.equal(text, `Недельный лимит
███████████░░░░░░░░░ 57%
Осталось: 43%
Сброс: 28.12 в 11:44
Через: 5 д. 18 ч. 03 мин.
Обновлено: ${new Date(updatedAt).toLocaleTimeString('ru-RU')}`);
  assert.equal(formatLimits(data, updatedAt + 60_000), text.replace('03 мин.', '02 мин.'));
  assert.match(formatLimits(data, resetAt), /Ожидаем обновления лимита/);
});

test('панель обновляется сразу и каждые пять минут, восстанавливается после зависания и останавливается при закрытии', async t => {
  t.mock.timers.enable({ apis: ['setInterval', 'setTimeout'] });
  const shown = [];
  let calls = 0;
  const stop = watchLimits(async () => ++calls === 2 ? new Promise(() => {}) : `ответ ${calls}`,
    text => shown.push(text));
  const tick = async ms => {
    t.mock.timers.tick(ms);
    await new Promise(resolve => setImmediate(resolve));
  };
  await tick(0);
  assert.deepEqual(shown, ['ответ 1']);
  await tick(299_999);
  assert.equal(calls, 1);
  await tick(1);
  assert.equal(calls, 2);
  await tick(30_000);
  assert.equal(shown.at(-1), 'Сервис лимитов недоступен');
  await tick(270_000);
  assert.equal(shown.at(-1), 'ответ 3');
  stop();
  await tick(300_000);
  assert.equal(calls, 3);
});

const connection = {
  active: async id => id === 'openai' ? { type: 'credential', id: 'local' } : null,
  resolve: async () => ({ type: 'oauth', access: 'test-only', metadata: { accountID: 'local' } }),
};

const shared = {
  ...connection,
  resolve: async () => ({
    type: 'oauth', methodID: 'chatgpt-token-sharing', metadata: { email: 'owner@example.test' },
  }),
};

function cli(email, limits) {
  return run => run(async method => {
    if (method === 'account/read') return { account: { type: 'chatgpt', email } };
    if (method === 'account/rateLimits/read') return limits();
    throw new Error('unexpected');
  });
}

test('при входе через ChatGPT панель читает окна Codex только для своего адреса', async () => {
  let calls = 0;
  const limits = () => {
    calls++;
    return { rateLimits: { primary: { usedPercent: 23, windowDurationMins: 300 },
      secondary: { usedPercent: 95, windowDurationMins: 10080, resetsAt: 1800000000 } } };
  };
  const network = () => { throw new Error('unexpected'); };
  assert.equal(await readLimits(shared, network, cli('other@example.test', limits)),
    'В Codex и OpenCode разные аккаунты');
  assert.equal(calls, 0);
  const text = formatLimits(await readLimits(shared, network, cli('OWNER@example.test', limits)));
  assert.match(text, /^Лимит на 5 ч\n█{5}░{15} 23%\nОсталось: 77%\n\nНедельный лимит\n█{19}░ 95%\nОсталось: 5%\nСброс: /);
  assert.equal(calls, 1);
});

test('при отказе Codex панель предлагает войти заново и не раскрывает текст ошибки', async () => {
  const denied = cli('owner@example.test', () => { throw new Error('401 Unauthorized private'); });
  assert.equal(await readLimits(shared, undefined, denied), 'Войдите заново: codex login');
});

test('панель показывает оба окна активного входа, исключая данные профиля', async () => {
  let request;
  const data = await readLimits(connection, async (url, options) => {
    request = { url, options };
    return Response.json({ email: 'private@example.test', rate_limit: {
      primary_window: { used_percent: 100, limit_window_seconds: 18000 },
      secondary_window: { used_percent: 59, limit_window_seconds: 604800, reset_after_seconds: 42 },
    } });
  });
  assert.equal(request.url, 'https://chatgpt.com/backend-api/codex/usage');
  assert.equal(request.options.redirect, 'error');
  assert.equal(request.options.headers['chatgpt-account-id'], 'local');
  const text = formatLimits(data, data.updatedAt);
  assert.match(text, /^Лимит на 5 ч\n█{20} 100%\nОсталось: 0%\n\nНедельный лимит\n█{12}░{8} 59%\nОсталось: 41%\nСброс: /);
  assert.match(text, /Через: меньше минуты/);
  assert.doesNotMatch(JSON.stringify(data), /private|test-only/);
});

test('без входа нет сетевого запроса, ошибки не раскрывают данные и не дают ложный ноль', async () => {
  let calls = 0;
  const fail = async () => { calls++; throw new Error('test-only'); };
  assert.equal(await readLimits({ active: async () => null }, fail), 'Нет активного входа OpenAI');
  assert.equal(calls, 0);
  assert.equal(await readLimits(connection, fail), 'Не удалось обновить лимиты');
  assert.equal(await readLimits(connection, async () => Response.json({})), 'Нет данных о лимитах');
  assert.equal(await readLimits(connection, async () => new Response(null, { status: 401 })),
    'Лимиты недоступны (HTTP 401)');
});
