import { Rpc } from '@opencode/plugin/rpc';

export const OpenAIUsage = Rpc.define({
  id: 'openai-usage',
  methods: {
    get: {
      input: { type: 'object', properties: {}, additionalProperties: false },
      output: {
        type: 'object',
        properties: {
          text: { type: 'string' },
          updatedAt: { type: 'string' },
        },
        required: ['text', 'updatedAt'],
        additionalProperties: false,
      },
    },
  },
  events: {
    updated: {
      schema: {
        type: 'object',
        properties: {
          text: { type: 'string' },
          updatedAt: { type: 'string' },
        },
        required: ['text', 'updatedAt'],
        additionalProperties: false,
      },
    },
  },
});
