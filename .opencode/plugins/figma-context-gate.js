// OpenCode gate для задач, где Figma является design source.
// Для QA достаточно корпоративного REST evidence со screenshot; реализация
// по макету требует богатого design context официального Figma MCP.
import { opencodeV2Plugin } from "../../scripts/lib/opencode-v2-plugin.mjs";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";

const FIGMA_URL = /https?:\/\/(?:www\.)?figma\.com\/(?:design|file|make)\/[^\s"'\\)\]}>]+/gi;
const FIGMA_INTENT = /(?:figma|макет|дизайн).{0,80}(?:реализ|сверст|вёрст|верст|перенес|имплемент|проверь|тест|сравн|build|implement|code|test|review)|(?:реализ|сверст|вёрст|верст|перенес|имплемент|проверь|тест|сравн|build|implement|code|test|review).{0,80}(?:figma|макет|дизайн)/i;
const IMPLEMENTATION_INTENT = /(?:реализуй|реализовать|сверстай|сверстать|перенеси|перенести|имплементируй|имплементировать|build|implement|code)/i;
const SKILL_NAME = "figma-design-to-code";
const SKILL_TOOL = /(?:^|_)skill$/i;
const DESIGN_CONTEXT_TOOL = /figma.*get_design_context$/i;
const SCREENSHOT_TOOL = /figma.*get_screenshot$/i;
const CORPORATE_REST_TOOL = /slider_figma_get_(?:node|file)$/i;
const CONTEXT_BUNDLE_TOOL = /slider_(?:context_fetch_task|bitrix_get_task)$/i;
const WRITE_TOOLS = new Set(["edit", "write", "patch", "apply_patch"]);
const FALLBACK_REASONS = new Set([
  "tool-unavailable",
  "auth-required",
  "access-denied",
  "rate-limited",
]);

function bodyOf(output) {
  const value = output?.output ?? output?.content;
  return typeof value === "string" ? value : JSON.stringify(value || "");
}

function containsSkill(output, content) {
  // OpenCode выводит инструкции без YAML-заголовка, а хешируем весь исходный файл.
  const expected = content.replace(/\r\n/g, "\n").replace(/^---\n[\s\S]*?\n---\n/, "").trim();
  const value = output.output ?? output.content;
  const text = Array.isArray(value)
    ? value.filter((part) => part?.type === "text").map((part) => part.text).join("")
    : bodyOf(output);
  return expected.length > 0 && text.replace(/\r\n/g, "\n").includes(expected);
}

function succeeded(output) {
  if (output?.isError || output?.metadata?.error) return false;
  const body = bodyOf(output);
  return !!body.trim() && !/(?:tool error|error executing|failed to|unauthorized|forbidden)/i.test(body);
}

function promptText(output) {
  return (output?.parts || [])
    .filter((part) => part?.type === "text")
    .map((part) => part.text || "")
    .join("\n");
}

function figmaUrls(text) {
  return [...new Set((text || "").match(FIGMA_URL) || [])];
}

function requiresFigmaContext(text) {
  const urls = figmaUrls(text);
  const required = urls.length > 0 && FIGMA_INTENT.test(text);
  return {
    required,
    mode: required && IMPLEMENTATION_INTENT.test(text) ? "implementation" : "qa",
    urls,
  };
}

function skillArgument(args) {
  return args?.name || args?.id || args?.skill || "";
}

function fallbackEnabled() {
  return FALLBACK_REASONS.has(process.env.OPENCODE_FIGMA_FALLBACK);
}

function stateFor(states, sessionID) {
  if (!sessionID) return null;
  if (!states.has(sessionID)) {
    states.set(sessionID, {
      required: false,
      urls: [],
      skillLoaded: false,
      mode: "qa",
      designContext: false,
      screenshot: false,
      corporateRestContext: false,
    });
  }
  return states.get(sessionID);
}

function markRequired(state, text) {
  const detected = requiresFigmaContext(text);
  if (!detected.required) return;
  state.required = true;
  if (detected.mode === "implementation") state.mode = "implementation";
  state.urls = [...new Set([...state.urls, ...detected.urls])];
}

function markBundleFigma(state, text) {
  const urls = figmaUrls(text);
  if (urls.length === 0 && !/"required_skills"\s*:\s*\[\s*"figma-design-to-code"/.test(text)) return;
  state.required = true;
  state.urls = [...new Set([...state.urls, ...urls])];
}

function truncated(output) {
  return /(?:tool output (?:was )?truncated|output truncated|truncated at \d+)/i.test(bodyOf(output));
}

// Code Mode показывает хуку только execute. Принимаем лишь прямой возврат
// одного вызова с JSON-аргументами: произвольный JS может подменить результат.
function codeModeNode(input, output) {
  const code = input.args?.code ?? input.args;
  if (typeof code !== "string" || !succeeded(output) || truncated(output)) return false;
  const match = code.trim().match(/^return\s+(?:await\s+)?tools\["slider-context"\]\.slider_figma_get_node\((\{[\s\S]*\})\);?$/);
  if (!match) return false;
  try {
    const args = JSON.parse(match[1]);
    const content = output.output ?? output.content;
    const result = JSON.parse(Array.isArray(content) && content.length === 1 ? content[0].text : content);
    const receipt = result.context_receipt;
    const url = new URL(args.url);
    const file = url.pathname.split("/")[2];
    const node = url.searchParams.get("node-id")?.replace("-", ":");
    return args.session_id === input.sessionID && args.image === true && result.url === args.url
      && !!file && !!node && result.status === "RESOLVED" && result.typed_gap === null
      && result.channel === "figma-rest-api" && receipt.status === "SUCCESS" && receipt.gap === null
      && receipt.source_id === `figma:${file}:${node}` && receipt.revision_id > 0
      && receipt.provenance.channel === result.channel
      && result.artifacts.some(file => path.basename(file) === "frame-node.png");
  } catch {
    return false;
  }
}

function corporateRestSucceeded(output, args) {
  const body = bodyOf(output);
  return succeeded(output)
    && args?.image === true
    && /["']?channel["']?\s*:\s*["']figma-rest-api["']/i.test(body)
    && !/["']?typed_gap["']?\s*:\s*["'][^"']+["']/i.test(body);
}

async function audit(client, level, message, extra) {
  try {
    await client?.app?.log({
      body: { service: "figma-context-gate", level, message, extra },
    });
  } catch {
    // Диагностический канал не должен отключать enforcement.
  }
}

export const FigmaContextGate = async ({ client, directory }) => {
  const states = new Map();

  return {
    "chat.message": async (input, output) => {
      const state = stateFor(states, input?.sessionID);
      if (state) markRequired(state, promptText(output));
    },

    "experimental.chat.system.transform": async (input, output) => {
      const state = stateFor(states, input?.sessionID);
      if (!state?.required || fallbackEnabled()) return;
      const complete = state.skillLoaded && (state.mode === "implementation"
        ? state.designContext && state.screenshot
        : state.corporateRestContext || (state.designContext && state.screenshot));
      if (complete) return;
      output.system.push(
        (state.mode === "implementation" ? [
          "Figma context gate активен для этой сессии.",
          `До изменения файлов загрузи skill ${SKILL_NAME}, затем вызови официальный Figma MCP get_design_context для точного node-id.`,
          "Не отключай screenshot; Code Connect используй по умолчанию.",
          "Если официальный MCP недоступен, зафиксируй причину и перезапусти OpenCode с OPENCODE_FIGMA_FALLBACK=tool-unavailable|auth-required|access-denied|rate-limited.",
        ] : [
          "Figma QA context gate активен для этой сессии.",
          `До изменения файлов загрузи skill ${SKILL_NAME}, затем вызови slider_figma_get_node с image=true для точного node-id.`,
          "Этот read-only канал использует CORP_FIGMA_TOKEN из проектного .env и должен вернуть channel=figma-rest-api без typed_gap.",
          "PNG не завершает visual review: перед PASS запиши visual_review с версией макета, зоной/состоянием и UI evidence текущего candidate; сервер проверяет эти связи.",
        ]).join("\n"),
      );
    },

    "tool.execute.after": async (input, output) => {
      const state = stateFor(states, input?.sessionID);
      if (!state) return;
      const tool = input?.tool || "";
      const args = input?.args || {};

      if (SKILL_TOOL.test(tool) && skillArgument(args) === SKILL_NAME && succeeded(output)) {
        if (directory) {
          const content = readFileSync(path.join(directory, ".agents/skills", SKILL_NAME, "SKILL.md"), "utf8");
          if (truncated(output) || !containsSkill(output, content)) {
            throw new Error("Figma skill receipt: нужен полный текст текущего навыка.");
          }
          const home = process.env.SLIDER_CONTEXT_HOME || path.join(homedir(), ".local/state/slider-context");
          const folder = path.join(home, "skill-receipts");
          mkdirSync(folder, { recursive: true, mode: 0o700 });
          const id = createHash("sha256").update(input.sessionID).digest("hex");
          const target = path.join(folder, `${id}.json`);
          writeFileSync(`${target}.tmp`, JSON.stringify({
            session_id: input.sessionID, skill: SKILL_NAME,
            content_sha256: createHash("sha256").update(content).digest("hex"),
            loaded_at: new Date().toISOString(),
          }), { mode: 0o600 });
          renameSync(`${target}.tmp`, target);
        }
        state.skillLoaded = true;
        await audit(client, "info", "Figma skill receipt recorded", {
          sessionID: input.sessionID,
          skill: SKILL_NAME,
        });
        return;
      }

      if (DESIGN_CONTEXT_TOOL.test(tool) && succeeded(output) && !truncated(output)) {
        state.designContext = true;
        if (args.excludeScreenshot !== true) state.screenshot = true;
        await audit(client, "info", "Figma design context receipt recorded", {
          sessionID: input.sessionID,
          screenshot: state.screenshot,
        });
        return;
      }

      if (SCREENSHOT_TOOL.test(tool) && succeeded(output)) {
        state.screenshot = true;
        return;
      }

      if ((CORPORATE_REST_TOOL.test(tool) && corporateRestSucceeded(output, args))
          || (tool === "execute" && codeModeNode(input, output))) {
        state.corporateRestContext = true;
        await audit(client, "info", "Corporate Figma REST receipt recorded", {
          sessionID: input.sessionID,
          screenshot: true,
        });
        return;
      }

      if ((CONTEXT_BUNDLE_TOOL.test(tool)
          || tool === "shell" && /"required_skills"\s*:\s*\[\s*"figma-design-to-code"/.test(bodyOf(output)))
          && succeeded(output)) {
        markBundleFigma(state, bodyOf(output));
      }
    },

    "tool.execute.before": async (input) => {
      if ((process.env.OPENCODE_FIGMA_GATE || "enforce").toLowerCase() === "off") return;
      const state = stateFor(states, input?.sessionID);
      if (!state) return;
      const tool = input?.tool || "";

      if (DESIGN_CONTEXT_TOOL.test(tool) && !state.skillLoaded) {
        throw new Error(`Figma context gate: перед get_design_context загрузи skill ${SKILL_NAME}.`);
      }

      if (!state.required || fallbackEnabled() || !WRITE_TOOLS.has(tool)) return;
      if (!state.skillLoaded) {
        throw new Error(`Figma context gate: до изменения файлов загрузи skill ${SKILL_NAME}.`);
      }
      if (state.mode === "qa" && state.corporateRestContext) return;
      if (!state.designContext) {
        await audit(client, "warn", "Write blocked before Figma design context", {
          sessionID: input.sessionID,
          urls: state.urls,
        });
        const requirement = state.mode === "implementation"
          ? "официальный get_design_context для точного Figma node-id"
          : "slider_figma_get_node с image=true или официальный get_design_context";
        throw new Error(`Figma context gate: до изменения файлов получи ${requirement}.`);
      }
      if (!state.screenshot) {
        throw new Error("Figma context gate: design context получен без screenshot; вызови get_screenshot до изменения файлов.");
      }
    },
  };
};

export const __test = { figmaUrls, requiresFigmaContext, succeeded, truncated, corporateRestSucceeded };

export default opencodeV2Plugin("slider.figma-context-gate", FigmaContextGate);
