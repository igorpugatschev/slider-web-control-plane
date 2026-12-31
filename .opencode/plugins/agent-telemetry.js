// Один активный adapter; стабильный ID сохраняет замену экземпляра без двойного сбора.
// Пилот RAG: адаптер учитывает прямые чтения и поисковые вызовы.
import adapter from '../../scripts/lib/agent-telemetry-opencode-next.mjs';

export default { ...adapter, id: 'slider.agent-telemetry' };
