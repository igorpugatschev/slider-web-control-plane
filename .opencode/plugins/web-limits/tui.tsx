import { Plugin } from '@opencode/plugin/tui';
import { createSignal, onCleanup } from 'solid-js';
import { limits } from './rpc.js';
import { watchLimits } from './watch.js';
import { formatLimits } from './display.js';

export default Plugin.define({
  id: 'web-limits',
  setup(context) {
    return context.ui.slot({
      prepend: 'sidebar.content',
      render: ({ sessionID }) => {
        const rpc = context.client.rpc(limits);
        const [data, setData] = createSignal<string | { updatedAt: number; limits: object[] }>('Загрузка…');
        const [now, setNow] = createSignal(Date.now());
        const clock = setInterval(() => setNow(Date.now()), 60_000);
        onCleanup(() => clearInterval(clock));
        onCleanup(watchLimits(async () => {
          const directory = (context.location ?? context.data.location.default()).directory;
          const result = await rpc.get({ sessionID, liveCountdown: true }, { location: { directory } });
          setNow(Date.now());
          return result.text ?? (result.limits?.length ? result : 'Нет данных о лимитах');
        }, setData));
        return (
          <box flexDirection="column" paddingBottom={1}>
            <text fg={context.theme.text.base}>Лимиты OpenAI · Web</text>
            <text fg={context.theme.text.muted}>{formatLimits(data(), now())}</text>
          </box>
        );
      },
    });
  },
});
