import { web } from './tools/e2e-runtime/node_modules/@e2e-dev/web/dist/index.js';

// MCP управляется моделью клиента; отдельный agents/model здесь не задаётся.
export default {
  targets: [{
    name: 'web',
    engine: web({ connect: { cdpEndpoint: () => {
      if (!process.env.SLIDER_E2E_CDP_URL) throw new Error('Используйте scripts/run-e2e-mcp.mjs');
      return process.env.SLIDER_E2E_CDP_URL;
    } } }),
    app: { url: process.env.SLIDER_E2E_APP_URL || 'about:blank' },
  }],
  cache: 'off',
  output: '.reports/e2e/artifacts',
  video: 'off',
};
