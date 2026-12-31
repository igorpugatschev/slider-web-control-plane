import { setupAccountGroups } from './setup.mjs';
import { OpenAIUsage } from './rpc.mjs';
import { loadAccounts } from './accounts.mjs';

export default {
  id: 'openai-account-groups',
  async setup(ctx) {
    const accounts = await loadAccounts();
    let current = { text: 'Лимиты OpenAI загружаются…', updatedAt: new Date().toISOString() };
    const registration = await ctx.rpc.register(OpenAIUsage, {
      get: async () => current,
    });
    await setupAccountGroups(ctx, {
      accounts,
      onUsageUpdate: async usage => {
        current = usage;
        await registration.events.emit('updated', usage);
      },
    });
  },
};
