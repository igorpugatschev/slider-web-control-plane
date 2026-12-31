import { Rpc } from '@opencode/plugin/rpc';

export const limits = Rpc.define({
  id: 'web-limits',
  events: {},
  methods: {
    get: {
      input: {
        type: 'object',
        properties: { sessionID: { type: 'string' }, liveCountdown: { type: 'boolean' } },
        required: ['sessionID'],
        additionalProperties: false,
      },
      output: {
        type: 'object',
        properties: {
          text: { type: 'string' },
          updatedAt: { type: 'number' },
          limits: {
            type: 'array',
            items: {
              type: 'object',
              properties: {
                used: { type: 'number' },
                hours: { type: 'number' },
                resetAt: { type: 'number' },
              },
              required: ['used'],
              additionalProperties: false,
            },
          },
        },
        additionalProperties: false,
      },
    },
  },
});
