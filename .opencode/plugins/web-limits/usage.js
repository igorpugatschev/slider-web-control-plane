import { withCodex } from './codex.js';

function snapshot(windows) {
  const updatedAt = Date.now();
  const limits = [];
  for (const window of windows) {
    const used = window?.used_percent;
    if (!Number.isFinite(used) || used < 0 || used > 100) continue;
    const hours = window.limit_window_seconds / 3600;
    const limit = { used };
    if (Number.isFinite(hours) && hours > 0) limit.hours = hours;
    if (Number.isFinite(window.reset_at)) limit.resetAt = window.reset_at * 1000;
    else if (Number.isFinite(window.reset_after_seconds)) limit.resetAt = updatedAt + window.reset_after_seconds * 1000;
    limits.push(limit);
  }
  return limits.length ? { updatedAt, limits } : 'Нет данных о лимитах';
}

async function cliLimits(email, open) {
  if (!email?.trim()) return 'Не удалось сверить аккаунт OpenCode';
  try {
    return await open(async call => {
      const { account } = await call('account/read', { refreshToken: false });
      if (account?.type !== 'chatgpt' || !account.email) return 'Войдите через codex login';
      if (account.email.trim().toLowerCase() !== email.trim().toLowerCase()) {
        return 'В Codex и OpenCode разные аккаунты';
      }
      const { rateLimits } = await call('account/rateLimits/read');
      return snapshot([rateLimits?.primary, rateLimits?.secondary].map(w => ({
        used_percent: w?.usedPercent,
        limit_window_seconds: w?.windowDurationMins * 60,
        reset_at: w?.resetsAt,
      })));
    });
  } catch (error) {
    if (error?.code === 'ENOENT') return 'Codex CLI не найден';
    if (/\b401\b|unauthorized/i.test(error?.message)) return 'Войдите заново: codex login';
    return 'Не удалось получить лимиты Codex';
  }
}

export async function readLimits(connection, request = fetch, open = withCodex) {
  try {
    const active = await connection.active('openai');
    if (active?.type !== 'credential') return 'Нет активного входа OpenAI';
    const auth = await connection.resolve(active);
    if (auth?.type === 'oauth' && auth.methodID === 'chatgpt-token-sharing') {
      return await cliLimits(auth.metadata?.email, open);
    }
    if (auth?.type !== 'oauth' || !auth.access || !auth.metadata?.accountID) {
      return 'Нужен вход через ChatGPT';
    }
    const response = await request('https://chatgpt.com/backend-api/codex/usage', {
      headers: {
        authorization: `Bearer ${auth.access}`,
        'chatgpt-account-id': auth.metadata.accountID,
        originator: 'opencode',
      },
      redirect: 'error',
      signal: AbortSignal.timeout(15000),
    });
    if (!response.ok) return `Лимиты недоступны (HTTP ${response.status})`;
    const { rate_limit: rate } = await response.json();
    return snapshot([rate?.primary_window, rate?.secondary_window]);
  } catch {
    // Ошибки входа и сети могут содержать приватные данные.
    return 'Не удалось обновить лимиты';
  }
}
