// OpenCode-эквивалент Codex skill-router.
// Источник истины — тот же scripts/codex-skill-router.js и configs/codex-skill-router.directions.json.
// Плагин не дублирует логику маршрутизации: он вызывает канонический роутер и инжектит
// additionalContext в системный промпт. Отключение: OPENCODE_SKILL_ROUTER=off.
// rev 2026-11-09: перезагрузка ради пересоздания telemetry-соединения с новым лимитом страниц.
import { spawnSync } from "node:child_process";
import path from "node:path";
import { opencodeV2Plugin } from "../../scripts/lib/opencode-v2-plugin.mjs";
import telemetry from "../../scripts/lib/agent-telemetry-next.cjs";

export const SkillRouter = async ({ directory, worktree }) => {
  const pending = new Map();
  const root = worktree || directory || process.cwd();
  const router = path.join(root, "scripts/codex-skill-router.js");
  const config = path.join(root, "configs/codex-skill-router.directions.json");

  const compute = (sessionID, signal) => {
    if ((process.env.OPENCODE_SKILL_ROUTER || "on").toLowerCase() === "off") return "";
    const event = {
      session_id: sessionID || "opencode",
      cwd: root,
      permission_mode: "default",
      model: "opencode",
      ...signal,
    };
    const result = spawnSync("node", [router, "--config", config], {
      input: JSON.stringify(event),
      encoding: "utf8",
      cwd: root,
      timeout: 10000,
      windowsHide: true,
    });
    if (result.error || result.status !== 0) {
      console.warn("[skill-router] ROUTER_FAILED: проверь запуск канонического роутера");
      return "";
    }
    if (!result.stdout) return "";
    try {
      return JSON.parse(result.stdout)?.hookSpecificOutput?.additionalContext || "";
    } catch {
      console.warn("[skill-router] ROUTER_INVALID_OUTPUT: ожидается JSON hookSpecificOutput");
      return "";
    }
  };

  const enqueue = (sessionID, signal) => {
    if (!sessionID) return;
    const hint = compute(sessionID, signal);
    if (!hint) return;
    const hints = pending.get(sessionID) || new Set();
    hints.add(hint);
    pending.set(sessionID, hints);
  };

  return {
    "chat.message": async (input, output) => {
      const parts = output?.parts || [];
      const prompt = parts
        .filter((part) => part?.type === "text")
        .map((part) => part.text || "")
        .join("\n");
      enqueue(input.sessionID, { hook_event_name: "UserPromptSubmit", prompt });
    },
    "tool.execute.after": async (input, output) => {
      enqueue(input.sessionID, {
        hook_event_name: "PostToolUse",
        tool_name: input.tool,
        tool_input: input.args,
        tool_response: output.output,
      });
    },
    "experimental.chat.system.transform": async (input, output) => {
      const key = input?.sessionID;
      if (key && pending.has(key)) {
        output.system.push(...pending.get(key));
        try {
          const collector = telemetry.createCollector({ directory: root, maintainStorage: false });
          for (const hint of pending.get(key)) collector.record({ type: 'router.delivered', sessionID: key, sourceID: hint });
          collector.close();
        } catch {}
        pending.delete(key);
      }
    },
  };
};

export default opencodeV2Plugin("slider.skill-router", SkillRouter);
