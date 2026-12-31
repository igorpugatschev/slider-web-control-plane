import { Buffer } from 'node:buffer';

const BASE_URL = 'https://chatgpt.com/backend-api/codex';
const MANAGED_KEY = 'openai-account-groups-managed';
const PRIVATE_HEADERS = new Set(['authorization', 'api-key', 'x-api-key', 'chatgpt-account-id']);

function accountError(account) {
  return new Error(`${account.label}: закреплённая учётка недоступна или не соответствует ожидаемому логину. Повторный вход требует проверки привязки; другая учётка не используется.`);
}

async function resolveAccount(ctx, account) {
  try {
    const value = await ctx.integration.connection.resolve({
      type: 'credential', id: account.credentialID, label: account.label, method: 'oauth',
    });
    if (value?.type !== 'oauth' || typeof value.access !== 'string' || !value.access) throw accountError(account);
    const payload = JSON.parse(Buffer.from(value.access.split('.')[1] ?? '', 'base64url').toString('utf8'));
    const email = payload.email ?? payload['https://api.openai.com/profile']?.email;
    if (typeof email !== 'string' || email.toLowerCase() !== account.email.toLowerCase()) throw accountError(account);
    if (typeof value.metadata?.accountID !== 'string' || !value.metadata.accountID) throw accountError(account);
    return value;
  } catch {
    // Ошибка resolver может содержать детали авторизации: наружу идёт только наш текст.
    throw accountError(account);
  }
}

function assertDestination(address, protocol) {
  let url;
  try { url = new URL(address); } catch { /* Неверный URL не включается в ошибку. */ }
  if (!url || url.protocol !== protocol || url.hostname !== 'chatgpt.com' ||
      url.port || url.username || url.password || url.hash ||
      !(url.pathname === '/backend-api/codex' || url.pathname.startsWith('/backend-api/codex/'))) {
    throw new Error('Недопустимый адрес запроса: авторизация этой группы разрешена только для backend ChatGPT.');
  }
}

function stripPrivateHeaders(headers = {}) {
  return Object.fromEntries(Object.entries(headers).filter(([name]) => !PRIVATE_HEADERS.has(name.toLowerCase())));
}

function authHeaders(value) {
  return {
    authorization: `Bearer ${value.access}`,
    'chatgpt-account-id': value.metadata.accountID,
    originator: 'opencode',
    'x-codex-beta-features': 'remote_compaction_v2',
  };
}

async function inventory(ctx, account, fetchCatalog, onUsage) {
  try {
    const value = await resolveAccount(ctx, account);
    const headers = authHeaders(value);
    const response = await fetchCatalog(`${BASE_URL}/models?client_version=2.2.7`, {
      headers, redirect: 'error', signal: AbortSignal.timeout(15_000),
    });
    if (!response.ok) return new Set();
    const data = await response.json();
    if (!Array.isArray(data.models)) return new Set();
    const available = new Set(data.models
      .filter(model => model.visibility === 'list' && model.supported_in_api === true && typeof model.slug === 'string')
      .map(model => model.slug));

    // Учётка может иметь временно недоступные модели (лимиты/кредиты).
    // Их убираем из каталога, чтобы в списке оставались только реально доступные.
    try {
      const usageResponse = await fetchCatalog(`${BASE_URL}/usage`, {
        headers, redirect: 'error', signal: AbortSignal.timeout(15_000),
      });
      if (usageResponse.ok) {
        const usageData = await usageResponse.json();
        onUsage?.(usageData);
        const modelUsage = usageData?.model_usage;
        if (modelUsage && typeof modelUsage === 'object') {
          for (const [slug, state] of Object.entries(modelUsage)) {
            if (state && state.available === false) available.delete(slug);
          }
        }
      }
    } catch {
      // Сбой чтения usage не должен скрывать уже подтверждённый каталог.
    }

    return available;
  } catch {
    // Недоступная учётка/каталог не скрывает остальные независимые провайдеры.
    return new Set();
  }
}

function wireModel(model) {
  return model.modelID ?? model.id;
}

function eligible(model, available) {
  // Backend отклоняет service_tier=flex, хотя базовая модель есть в каталоге.
  if (model.id.endsWith('-flex')) return false;
  // Сервис публикует базовые slugs, но режим pro штатный адаптер OpenAI запрещает.
  // undefined — каталог ещё не загружен: оптимистично допускаем всё, кроме pro;
  // фоновая загрузка уточняет список и перерегистрирует группы через reload.
  if (available === undefined) return model.body?.reasoning?.mode !== 'pro';
  return available.has(wireModel(model)) && model.body?.reasoning?.mode !== 'pro';
}

function formatUsageWindow(label, window) {
  if (!window) return `  ${label}: нет данных`;
  const reset = Number.isFinite(window.reset_after_seconds)
    ? new Date(Date.now() + window.reset_after_seconds * 1000).toLocaleString('ru-RU')
    : 'время сброса не указано';
  return `  ${label}: использовано ${window.used_percent ?? '?'}%, сброс ${reset}`;
}

async function readUsage(ctx, account, fetcher) {
  const value = await resolveAccount(ctx, account);
  const response = await fetcher(`${BASE_URL}/usage`, {
    headers: authHeaders(value), redirect: 'error', signal: AbortSignal.timeout(15_000),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function formatUsage(account, usage) {
  const rate = usage.rate_limit ?? {};
  const lines = [
    `${usage.email ?? account.email} — план ${usage.plan_type ?? '?'}`,
    formatUsageWindow('primary', rate.primary_window),
    formatUsageWindow('secondary', rate.secondary_window),
  ];
  if (rate.limit_reached) lines.push('  ЛИМИТ ДОСТИГНУТ');
  for (const [slug, state] of Object.entries(usage.model_usage ?? {})) {
    lines.push(`  модель ${slug}: ${state.available ? 'доступна' : `недоступна до ${state.available_at ?? 'неизвестного времени'}`}`);
  }
  return lines.join('\n');
}

async function cacheUsage(ctx, sections, onUsageUpdate) {
  const usage = {
    text: sections.join('\n\n'),
    updatedAt: new Date().toISOString(),
  };
  await ctx.storage?.set?.('usage', usage);
  await onUsageUpdate?.(usage);
}

async function collectUsage(ctx, accounts, fetcher, onUsageUpdate) {
  const sections = await Promise.all(accounts.map(async account => {
    try {
      return formatUsage(account, await readUsage(ctx, account, fetcher));
    } catch {
      return `${account.email} — не удалось получить данные лимитов`;
    }
  }));
  await cacheUsage(ctx, sections, onUsageUpdate);
  return sections;
}

function configureModel(model, account) {
  model.name = `${(model.name ?? model.id).replace(/\s*\((?:Codex|ChatGPT(?:: [^()]*)?)\)\s*$/i, '')} (${account.modelLabel ?? account.label})`;
  model.headers = stripPrivateHeaders(model.headers);
  model.settings = { ...model.settings, apiKey: MANAGED_KEY, baseURL: BASE_URL };
  model.cost = [];
}

function groupDefinition(source, account, available) {
  const models = [...source.models.values()]
    .filter(model => eligible(model, available))
    .map(model => {
      const copy = structuredClone(model);
      copy.providerID = account.providerID;
      configureModel(copy, account);
      return copy;
    });
  const info = structuredClone(source.provider);
  info.id = account.providerID;
  info.name = `${account.label} (${account.email})`;
  // Никакой active credential из общей integration OpenAI: только наши request hooks.
  info.integrationID = `openai-account-${account.label.toLowerCase()}`;
  info.activation = models.length ? 'enabled' : 'disabled';
  info.headers = stripPrivateHeaders(info.headers);
  info.settings = {
    ...info.settings, apiKey: MANAGED_KEY, baseURL: BASE_URL,
    transport: info.settings?.transport ?? 'websocket', encoding: info.settings?.encoding ?? 'zstd',
  };
  return { info, models };
}

export async function setupAccountGroups(ctx, options = {}) {
  const accounts = options.accounts;
  // Каталоги моделей догружаются в фоне. Блокирующий fetch при активации Location
  // задерживал плагин дольше лимита ожидания API провайдеров, и OpenCode отдавал
  // устаревший список без новой группы (проявилось на CLI 2.2.6/2.2.7). undefined
  // означает «ещё не загружен»: группы публикуются сразу, каталог подтверждает reload.
  const catalogs = accounts.map(() => undefined);
  const usage = accounts.map(() => undefined);

  const loadCatalogs = async () => {
    const loaded = await Promise.all(accounts.map((account, index) => inventory(
      ctx, account, options.fetch ?? globalThis.fetch, value => { usage[index] = value; },
    )));
    for (const [index, catalog] of loaded.entries()) catalogs[index] = catalog;
    await cacheUsage(ctx, accounts.map((account, index) => usage[index]
      ? formatUsage(account, usage[index])
      : `${account.email} — не удалось получить данные лимитов`), options.onUsageUpdate);
    await ctx.provider.reload();
  };

  await ctx.provider.transform(editor => {
    const source = editor.get('openai');
    if (!source) return;
    // Обе группы клонируются из одного исходного снимка до замены записи openai.
    const groups = accounts.map((account, index) => groupDefinition(source, account, catalogs[index]));
    for (const group of groups) editor.add(group);
  });

  await ctx.model.transform(editor => {
    for (const [index, account] of accounts.entries()) {
      for (const model of editor.list(account.providerID)) {
        editor.update(account.providerID, model.id, draft => {
          configureModel(draft, account);
          if (!eligible(draft, catalogs[index])) draft.enabled = false;
        });
      }
    }
  });

  const ready = loadCatalogs().catch(error => {
    // Инфраструктурный сбой reload: группы остаются в последнем опубликованном виде.
    console.error('openai-account-groups: фоновая загрузка каталогов не завершена', error);
  });
  if (options.awaitCatalogs) await ready;

  for (const [index, account] of accounts.entries()) {
    const scope = { providerID: account.providerID };
    await ctx.session.hook('model.request', event => {
      const catalog = catalogs[index];
      if (catalog && !catalog.size) throw accountError(account);
      event.baseURL = BASE_URL;
      event.headers.originator = 'opencode';
      event.headers['session-id'] ??= event.sessionID;
    }, scope);

    await ctx.session.hook('http.request', async event => {
      assertDestination(event.request.url, 'https:');
      const value = await resolveAccount(ctx, account);
      const headers = new Headers(event.request.headers);
      for (const name of PRIVATE_HEADERS) headers.delete(name);
      for (const [name, content] of Object.entries(authHeaders(value))) headers.set(name, content);
      // Redirect не может переслать account header на другой origin.
      event.request = new Request(event.request, { headers, redirect: 'error' });
    }, scope);

    await ctx.session.hook('experimental.ws.handshake', async event => {
      assertDestination(event.url, 'wss:');
      const value = await resolveAccount(ctx, account);
      for (const name of Object.keys(event.headers)) if (PRIVATE_HEADERS.has(name.toLowerCase())) delete event.headers[name];
      Object.assign(event.headers, authHeaders(value));
    }, scope);

    for (const name of ['context', 'compaction', 'title', 'generate']) {
      await ctx.session.hook(name, event => { delete event.options.maxTokens; }, scope);
    }
  }

  await ctx.command.transform(editor => editor.add({
    name: 'openai-usage',
    description: 'Показать лимиты и доступность моделей OpenAI-учёток',
    execute: async ({ sessionID }) => {
      const sections = await collectUsage(ctx, accounts, options.fetch ?? globalThis.fetch, options.onUsageUpdate);
      await ctx.session.synthetic({ sessionID, text: sections.join('\n\n') });
    },
  }));

  return { ready };
}
