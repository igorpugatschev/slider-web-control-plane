import assert from 'node:assert/strict';
import test from 'node:test';
import { setupAccountGroups } from '../setup.mjs';

const accounts = [
  { providerID: 'openai', label: 'Codex', email: 'first@example.test', credentialID: 'cred_first' },
  { providerID: 'openai-chatgpt', label: 'ChatGPT', email: 'second@example.test', credentialID: 'cred_second' },
];

function oauth(email, tag) {
  const payload = Buffer.from(JSON.stringify({ email })).toString('base64url');
  return { type: 'oauth', access: `test.${payload}.${tag}`, metadata: { accountID: tag } };
}

function fixture({ credentials, failCatalog = false } = {}) {
  const values = credentials ?? {
    cred_first: oauth(accounts[0].email, 'first-account'),
    cred_second: oauth(accounts[1].email, 'second-account'),
  };
  const source = {
    provider: {
      id: 'openai', name: 'OpenAI', integrationID: 'openai', activation: 'enabled',
      package: '@opencode/ai/providers/openai/responses',
      settings: { reasoningEffort: 'medium', transport: 'websocket' },
      headers: { 'chatgpt-account-id': 'wrong-active-account', originator: 'opencode' },
    },
    models: new Map([
      ['known', { id: 'known', modelID: 'known', providerID: 'openai', name: 'Known (Codex)', enabled: true, cost: [1] }],
      ['known-fast', { id: 'known-fast', modelID: 'known', providerID: 'openai', name: 'Known Fast', enabled: true, cost: [1] }],
      ['known-flex', { id: 'known-flex', modelID: 'known', providerID: 'openai', name: 'Known Flex', enabled: true, cost: [1] }],
      ['known-pro', { id: 'known-pro', modelID: 'known', providerID: 'openai', name: 'Known Pro', body: { reasoning: { mode: 'pro' } }, enabled: true }],
      ['unavailable', { id: 'unavailable', modelID: 'unavailable', providerID: 'openai', name: 'Unavailable', enabled: true }],
    ]),
  };
  const other = { provider: { id: 'other', name: 'Unchanged', settings: { custom: true } }, models: new Map() };
  const providers = new Map([['openai', source], ['other', other]]);
  const hooks = new Map();
  const commands = new Map();
  const synthetic = [];
  const storage = new Map();
  const resolved = [];
  const providerTransforms = [];
  const modelTransforms = [];
  const state = { reloads: 0 };
  const providerEditor = () => ({
    get: id => providers.get(id),
    add: ({ info, models }) => providers.set(info.id, {
      provider: structuredClone(info), models: new Map(models.map(model => [model.id, { ...structuredClone(model), providerID: info.id }])),
    }),
  });
  const modelEditor = () => ({
    list: providerID => [...(providers.get(providerID)?.models.values() ?? [])],
    update: (providerID, modelID, update) => update(providers.get(providerID).models.get(modelID)),
  });
  const ctx = {
    integration: { connection: { resolve: async reference => {
      resolved.push(reference.id);
      return values[reference.id];
    } } },
    provider: {
      transform: async transform => { providerTransforms.push(transform); transform(providerEditor()); },
      reload: async () => {
        state.reloads += 1;
        for (const transform of providerTransforms) transform(providerEditor());
        for (const transform of modelTransforms) transform(modelEditor());
      },
    },
    model: { transform: async transform => { modelTransforms.push(transform); transform(modelEditor()); } },
    session: {
      hook: async (name, callback, scope) => hooks.set(`${scope.providerID}:${name}`, callback),
      synthetic: async message => synthetic.push(message),
    },
    command: { transform: async transform => transform({ add: command => commands.set(command.name, command) }) },
    storage: { set: async (key, value) => storage.set(key, structuredClone(value)) },
  };
  const calls = [];
  const fetchCatalog = async (url, init) => {
    calls.push({ url, account: init.headers['chatgpt-account-id'] });
    if (url.endsWith('/usage')) return new Response(JSON.stringify({
      email: init.headers['chatgpt-account-id'] === 'first-account' ? accounts[0].email : accounts[1].email,
      plan_type: 'test',
      rate_limit: { primary_window: { used_percent: 42, reset_after_seconds: 3600 }, secondary_window: null },
      model_usage: { known: { available: true } },
    }));
    return new Response(JSON.stringify({ models: [
      { slug: 'known', visibility: 'list', supported_in_api: true },
      { slug: 'hidden', visibility: 'hide', supported_in_api: true },
      { slug: 'unavailable', visibility: 'list', supported_in_api: false },
    ] }), { status: failCatalog ? 503 : 200 });
  };
  return { ctx, providers, hooks, commands, synthetic, storage, resolved, calls, fetchCatalog, values, other, state };
}

test('команда показывает лимиты обеих учёток отдельными строками', async () => {
  const f = fixture();
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  await f.commands.get('openai-usage').execute({ sessionID: 'session-test' });
  assert.equal(f.synthetic.length, 1);
  assert.match(f.synthetic[0].text, /first@example\.test — план test/);
  assert.match(f.synthetic[0].text, /primary: использовано 42%/);
  assert.match(f.synthetic[0].text, /second@example\.test — план test/);
  assert.match(f.synthetic[0].text, /модель known: доступна/);
  assert.match(f.storage.get('usage').text, /first@example\.test — план test/);
  assert.equal(f.calls.filter(call => call.url.endsWith('/usage')).length, 4);
});

test('две группы наследуют настройки; другие провайдеры и источник не меняются', async () => {
  const f = fixture();
  const original = structuredClone(f.providers.get('openai'));
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  assert.equal(f.providers.get('openai').provider.name, 'Codex (first@example.test)');
  assert.equal(f.providers.get('openai-chatgpt').provider.name, 'ChatGPT (second@example.test)');
  for (const account of accounts) {
    const group = f.providers.get(account.providerID);
    assert.notEqual(group.provider.integrationID, 'openai');
    assert.equal(group.provider.settings.reasoningEffort, 'medium');
    assert.equal(group.provider.settings.transport, 'websocket');
    assert.equal(group.provider.headers['chatgpt-account-id'], undefined);
    assert.deepEqual([...group.models.keys()], ['known', 'known-fast']);
    assert.ok([...group.models.values()].every(model => model.name.endsWith(`(${account.label})`)));
    assert.ok([...group.models.values()].every(model => model.cost.length === 0));
  }
  assert.equal(original.provider.headers['chatgpt-account-id'], 'wrong-active-account');
  assert.equal(f.other, f.providers.get('other'));
  assert.deepEqual(f.calls.map(call => call.account).sort(), ['first-account', 'first-account', 'second-account', 'second-account']);
});

test('локальные привязки исключают удалённую учётку и сохраняют подписи моделей', async () => {
  const first = 'cred_first';
  const second = 'cred_second';
  const removed = 'cred_removed';
  const configured = accounts.map(account => ({
    ...account, ...(account.label === 'ChatGPT' ? { modelLabel: `ChatGPT: ${account.email}` } : {}),
  }));
  const f = fixture({ credentials: {
    [first]: oauth(accounts[0].email, 'first-account'),
    [second]: oauth(accounts[1].email, 'second-account'),
  } });
  await setupAccountGroups(f.ctx, { accounts: configured, fetch: f.fetchCatalog, awaitCatalogs: true });
  await f.ctx.provider.reload();
  assert.deepEqual([...f.providers.keys()], ['openai', 'other', 'openai-chatgpt']);
  assert.equal(f.providers.get('openai-chatgpt').provider.name, 'ChatGPT (second@example.test)');
  for (const model of f.providers.get('openai-chatgpt').models.values()) {
    assert.equal(model.name, `${model.id === 'known' ? 'Known' : 'Known Fast'} (ChatGPT: second@example.test)`);
  }
  assert.ok([...f.providers.get('openai').models.values()].every(model => model.name.endsWith('(Codex)')));
  const event = { url: 'wss://chatgpt.com/backend-api/codex/responses', headers: {} };
  await f.hooks.get('openai-chatgpt:experimental.ws.handshake')(event);
  assert.equal(event.headers.authorization, `Bearer ${f.values[second].access}`);
  assert.ok(f.resolved.includes(first));
  assert.ok(f.resolved.includes(second));
  assert.ok(!f.resolved.includes(removed));
});

test('параллельные HTTP-запросы получают только свою учётку', async () => {
  const f = fixture();
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  const events = accounts.map(() => ({ request: new Request('https://chatgpt.com/backend-api/codex/responses', {
    headers: { Authorization: 'wrong-active-key', 'ChatGPT-Account-ID': 'wrong-active-account' },
  }) }));
  await Promise.all(accounts.map((account, index) => f.hooks.get(`${account.providerID}:http.request`)(events[index])));
  assert.equal(events[0].request.headers.get('authorization'), `Bearer ${f.values.cred_first.access}`);
  assert.equal(events[1].request.headers.get('authorization'), `Bearer ${f.values.cred_second.access}`);
  assert.equal(events[0].request.headers.get('chatgpt-account-id'), 'first-account');
  assert.equal(events[1].request.headers.get('chatgpt-account-id'), 'second-account');
  assert.equal(events[0].request.redirect, 'error');
});

test('HTTP сохраняет тело запроса и не разрешает пересылку авторизации', async () => {
  const f = fixture();
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  const hook = f.hooks.get('openai-chatgpt:http.request');
  const event = { request: new Request('https://chatgpt.com/backend-api/codex/responses', {
    method: 'POST', body: JSON.stringify({ input: 'synthetic test' }), headers: { 'content-type': 'application/json' },
  }) };
  await hook(event);
  assert.deepEqual(await event.request.json(), { input: 'synthetic test' });
  const reads = f.resolved.length;
  await assert.rejects(hook({ request: new Request('https://example.test/backend-api/codex/responses') }), /адрес/);
  assert.equal(f.resolved.length, reads);
});

test('WebSocket выбирает нужную учётку повторно после обновления токена', async () => {
  const f = fixture();
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  const hook = f.hooks.get('openai-chatgpt:experimental.ws.handshake');
  const event = { url: 'wss://chatgpt.com/backend-api/codex/responses', headers: { Authorization: 'wrong', 'ChatGPT-Account-Id': 'wrong' } };
  await hook(event);
  assert.equal(event.headers.authorization, `Bearer ${f.values.cred_second.access}`);
  assert.equal(event.headers['chatgpt-account-id'], 'second-account');
  assert.equal(event.headers.Authorization, undefined);
  f.values.cred_second = oauth(accounts[1].email, 'rotated-token');
  await hook(event);
  assert.equal(event.headers.authorization, `Bearer ${f.values.cred_second.access}`);
});

test('удалённая или другая учётка приводит к ошибке, без fallback', async () => {
  const f = fixture();
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  const hook = f.hooks.get('openai-chatgpt:experimental.ws.handshake');
  const event = () => ({ url: 'wss://chatgpt.com/backend-api/codex/responses', headers: {} });
  delete f.values.cred_second;
  await assert.rejects(hook(event()), /ChatGPT/);
  f.values.cred_second = oauth(accounts[0].email, 'wrong-identity');
  await assert.rejects(hook(event()), /ChatGPT/);
});

test('токен не передаётся на другой origin или путь', async () => {
  const f = fixture();
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  const hook = f.hooks.get('openai:experimental.ws.handshake');
  const reads = f.resolved.length;
  for (const url of ['wss://example.test/backend-api/codex/responses', 'ws://chatgpt.com/backend-api/codex/responses', 'wss://chatgpt.com/other', 'wss://chatgpt.com/backend-api/codex-evil/responses']) {
    const event = { url, headers: {} };
    await assert.rejects(hook(event), /адрес/);
    assert.deepEqual(event.headers, {});
  }
  assert.equal(f.resolved.length, reads);
});

test('сбой каталога не публикует неподтверждённую группу', async () => {
  const f = fixture({ failCatalog: true });
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  for (const account of accounts) assert.equal(f.providers.get(account.providerID).provider.activation, 'disabled');
});

test('новая группа получает настройки запроса Codex и все виды запросов защищены', async () => {
  const f = fixture();
  await setupAccountGroups(f.ctx, { accounts, fetch: f.fetchCatalog, awaitCatalogs: true });
  for (const account of accounts) {
    const event = { headers: {}, sessionID: 'session-test', baseURL: 'https://api.openai.com/v1' };
    await f.hooks.get(`${account.providerID}:model.request`)(event);
    assert.equal(event.baseURL, 'https://chatgpt.com/backend-api/codex');
    assert.equal(event.headers['session-id'], 'session-test');
    for (const name of ['context', 'compaction']) {
      const request = { options: { maxTokens: 100, reasoningEffort: 'high' } };
      await f.hooks.get(`${account.providerID}:${name}`)(request);
      assert.deepEqual(request.options, { reasoningEffort: 'high' });
    }
  }
});

test('группы публикуются до загрузки каталога, фоновый reload подтверждает модели', async () => {
  const f = fixture();
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const slowFetch = async (url, init) => { await gate; return f.fetchCatalog(url, init); };
  const handle = await setupAccountGroups(f.ctx, { accounts, fetch: slowFetch });
  assert.equal(f.state.reloads, 0);
  for (const account of accounts) {
    const group = f.providers.get(account.providerID);
    assert.equal(group.provider.activation, 'enabled');
    assert.deepEqual([...group.models.keys()], ['known', 'known-fast', 'unavailable']);
  }
  release();
  await handle.ready;
  assert.equal(f.state.reloads, 1);
  for (const account of accounts) {
    const group = f.providers.get(account.providerID);
    assert.equal(group.provider.activation, 'enabled');
    assert.deepEqual([...group.models.keys()], ['known', 'known-fast']);
  }
  assert.deepEqual(f.calls.map(call => call.account).sort(), ['first-account', 'first-account', 'second-account', 'second-account']);
});
