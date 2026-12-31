import { createSignal, onCleanup } from 'solid-js';
import { Plugin, usePlugin } from '@opencode/plugin/tui';
import { OpenAIUsage } from './rpc.mjs';

function UsageSidebar() {
  const context = usePlugin();
  const [usage, setUsage] = createSignal({ text: 'Лимиты OpenAI загружаются…', updatedAt: '' });
  const rpc = context.client.rpc(OpenAIUsage);

  void rpc.get().then(setUsage).catch(() => setUsage({
    text: 'Лимиты OpenAI пока недоступны',
    updatedAt: '',
  }));
  const unsubscribe = rpc.events.on('updated', event => setUsage(event.data));
  onCleanup(unsubscribe);

  return (
    <box flexDirection="column" paddingBottom={1}>
      <text fg={context.theme.text.base}>Лимиты OpenAI</text>
      <text fg={context.theme.text.muted}>{usage().text}</text>
    </box>
  );
}

export default Plugin.define({
  id: 'openai-account-groups',
  setup(context) {
    return context.ui.slot({
      prepend: 'sidebar.content',
      render: () => <UsageSidebar />,
    });
  },
});
