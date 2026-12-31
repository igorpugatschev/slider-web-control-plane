import { limits } from './rpc.js';
import { readLimits } from './usage.js';
import { limitsResponse } from './display.js';

export default {
  id: 'web-limits',
  async setup(ctx) {
    await ctx.rpc.register(limits, {
      get: async ({ liveCountdown }) => {
        const result = await readLimits(ctx.integration.connection);
        return limitsResponse(result, liveCountdown);
      },
    });
  },
};
