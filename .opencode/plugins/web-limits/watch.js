export function watchLimits(read, display) {
  let stopped = false;
  let busy = false;
  async function refresh() {
    if (busy) return;
    busy = true;
    let timeout;
    try {
      const text = await Promise.race([
        read(),
        new Promise((_, reject) => { timeout = setTimeout(reject, 30_000); }),
      ]);
      if (!stopped) display(text);
    } catch {
      if (!stopped) display('Сервис лимитов недоступен');
    } finally {
      clearTimeout(timeout);
      busy = false;
    }
  }
  void refresh();
  const timer = setInterval(refresh, 300_000);
  return () => {
    stopped = true;
    clearInterval(timer);
  };
}
