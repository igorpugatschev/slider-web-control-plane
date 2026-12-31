// Уже открытые панели запрашивают только текст и не пересчитывают отсчёт сами.
export function limitsResponse(data, liveCountdown) {
  if (liveCountdown && typeof data !== 'string') return data;
  return { text: formatLimits(data) };
}

function countdown(ms) {
  if (ms <= 0) return 'Ожидаем обновления лимита';
  if (ms < 60_000) return 'Через: меньше минуты';
  const minutes = Math.floor(ms / 60_000);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor(minutes / 60) % 24;
  return `Через: ${days ? `${days} д. ` : ''}${hours} ч. ${String(minutes % 60).padStart(2, '0')} мин.`;
}

export function formatLimits(data, now = Date.now()) {
  if (typeof data === 'string') return data;
  const blocks = data.limits.map(({ used, hours, resetAt }) => {
    const title = hours === 168 ? 'Недельный лимит' : hours ? `Лимит на ${hours} ч` : 'Лимит';
    const filled = Math.round(used / 5);
    const bar = '█'.repeat(filled) + '░'.repeat(20 - filled);
    const lines = [title, `${bar} ${used}%`, `Осталось: ${Number((100 - used).toFixed(2))}%`];
    if (Number.isFinite(resetAt)) {
      const reset = new Date(resetAt);
      const date = reset.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
      const time = reset.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
      lines.push(`Сброс: ${date} в ${time}`, countdown(resetAt - now));
    }
    return lines.join('\n');
  });
  return `${blocks.join('\n\n')}\nОбновлено: ${new Date(data.updatedAt).toLocaleTimeString('ru-RU')}`;
}
