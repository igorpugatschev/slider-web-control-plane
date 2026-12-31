#!/usr/bin/env node

const fs = require("fs");
const os = require("os");
const path = require("path");
const crypto = require("crypto");
const { spawnSync } = require("child_process");

const LOCAL_SIGNAL_DIRS = [".reports/qa-task-states", ".reports/slider-qa-task-state"];
const LOCAL_PHASE_TOKENS = ["context-review", "testing", "stage-regression"];
const LOCAL_SIGNAL_LIMIT = 12000;

const MANIFEST_FILES = new Set([
  "package.json",
  "pyproject.toml",
  "requirements.txt",
  "requirements-dev.txt",
  "pytest.ini",
]);

const SKIP_DIRS = new Set([
  ".git",
  ".codex",
  ".worktrees",
  ".pytest_cache",
  ".venv",
  "node_modules",
  "__pycache__",
  "dist",
  "build",
  ".next",
  "target",
]);

function parseArgs(argv) {
  const args = {
    config: path.join(process.cwd(), "configs/codex-skill-router.directions.json"),
    stateDir: path.join(os.tmpdir(), "codex-skill-router"),
    force: false,
    selfTest: false,
  };
  for (let index = 2; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--config") {
      args.config = argv[index + 1];
      index += 1;
    } else if (arg === "--state-dir") {
      args.stateDir = argv[index + 1];
      index += 1;
    } else if (arg === "--force") {
      args.force = true;
    } else if (arg === "--self-test") {
      args.selfTest = true;
    }
  }
  return args;
}

function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, "utf8").replace(/^\uFEFF/, ""));
}

function readStdinJson() {
  try {
    const raw = fs.readFileSync(0, "utf8").replace(/^\uFEFF/, "");
    if (!raw.trim()) return {};
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

function normalizeText(value) {
  if (value == null) return "";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function wordOrPhraseHit(needle, haystack) {
  const term = String(needle || "").toLowerCase().trim();
  const text = String(haystack || "").toLowerCase();
  if (!term || !text) return false;
  if (/\s|\/|\.|-|_/.test(term)) return text.includes(term);
  const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  try {
    return new RegExp(`(^|[^\\p{L}\\p{N}])${escaped}([^\\p{L}\\p{N}]|$)`, "iu").test(text);
  } catch {
    return text.includes(term);
  }
}

function eventText(event) {
  const parts = [
    event.prompt,
    event.tool_name,
    normalizeText(event.tool_input),
    normalizeText(event.tool_response),
  ];
  return parts.join("\n").slice(0, 60000);
}

function projectText(cwd) {
  const root = cwd || process.cwd();
  const names = [];
  const manifestText = [];

  function rememberName(name) {
    if (name && !names.includes(name)) names.push(name);
  }

  let rootEntries;
  try {
    rootEntries = fs.readdirSync(root, { withFileTypes: true });
  } catch {
    return "";
  }

  for (const entry of rootEntries) {
    rememberName(entry.name);
    const entryPath = path.join(root, entry.name);
    if (entry.isFile() && MANIFEST_FILES.has(entry.name)) {
      try {
        manifestText.push(`${entry.name}:${fs.readFileSync(entryPath, "utf8").slice(0, 20000)}`);
      } catch {}
    }
    if (!entry.isDirectory() || SKIP_DIRS.has(entry.name)) continue;

    let childEntries;
    try {
      childEntries = fs.readdirSync(entryPath, { withFileTypes: true });
    } catch {
      continue;
    }
    for (const child of childEntries) {
      rememberName(`${entry.name}/${child.name}`);
      rememberName(child.name);
    }
  }

  return [...names, ...manifestText].join("\n").slice(0, 60000);
}

function localSignalsEnabled() {
  return (process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS || "").toLowerCase() !== "off";
}

function activeRouterProfile(config) {
  const envProfile = (process.env.CODEX_SKILL_ROUTER_PROFILE || "").toLowerCase().trim();
  if (envProfile) return envProfile;
  return ((config && config.default_profile) || "").toLowerCase().trim();
}

function activeProfileConfig(config) {
  const name = activeRouterProfile(config);
  return name && config.profiles && config.profiles[name] ? config.profiles[name] : null;
}

function maxSuggestionsFor(config) {
  const profile = activeProfileConfig(config);
  return Number((profile && profile.maxSuggestions) || config.maxSuggestions || 5);
}

function dirtyFiles(cwd) {
  const result = spawnSync("git", ["status", "--porcelain", "--untracked-files=normal"], {
    cwd: cwd || process.cwd(),
    encoding: "utf8",
    timeout: 1500,
    maxBuffer: 200000,
  });
  if (result.error || result.status !== 0 || !result.stdout) return [];
  return result.stdout
    .split("\n")
    .map((line) => line.slice(3).trim())
    .filter(Boolean)
    .slice(0, 200);
}

function taskStatePhases(cwd) {
  const root = cwd || process.cwd();
  const found = [];
  for (const relative of LOCAL_SIGNAL_DIRS) {
    let entries;
    try {
      entries = fs.readdirSync(path.join(root, relative), { withFileTypes: true });
    } catch {
      continue;
    }
    const modifiedAt = (name) => {
      try {
        return fs.statSync(path.join(root, relative, name)).mtimeMs;
      } catch {
        return 0;
      }
    };
    for (const entry of entries
      .filter((item) => item.isFile() && item.name.endsWith(".json"))
      .sort((left, right) => modifiedAt(right.name) - modifiedAt(left.name))
      .slice(0, 3)) {
      let payload;
      try {
        payload = JSON.parse(fs.readFileSync(path.join(root, relative, entry.name), "utf8").slice(0, 8192));
      } catch {
        continue;
      }
      for (const value of [payload.stage, payload.phase, payload.status]) {
        if (typeof value !== "string") continue;
        const normalized = value.toLowerCase().trim();
        for (const token of LOCAL_PHASE_TOKENS) {
          if (normalized.includes(token) && !found.includes(token)) found.push(token);
        }
      }
    }
  }
  return found.slice(0, 6);
}

function localSignalText(event) {
  if (event.hook_event_name !== "UserPromptSubmit" || !localSignalsEnabled()) return "";
  const parts = [];
  const files = dirtyFiles(event.cwd);
  if (files.length) parts.push(`dirty-files: ${files.join(" ")}`);
  const phases = taskStatePhases(event.cwd);
  if (phases.length) parts.push(phases.map((phase) => `mode: ${phase}`).join(" "));
  return parts.join("\n").slice(0, LOCAL_SIGNAL_LIMIT);
}

function matchDirections(config, event) {
  const local = localSignalText(event);
  const text = [eventText(event), local].filter(Boolean).join("\n");
  const project = event.hook_event_name === "UserPromptSubmit"
    ? [projectText(event.cwd), local].filter(Boolean).join("\n")
    : "";
  const matched = [];
  for (const direction of config.directions || []) {
    if (direction.promptOnly && event.hook_event_name !== "UserPromptSubmit") continue;
    const promptTerms = [...(direction.match || []), ...(direction.paths || [])];
    const projectTerms = direction.projectMarkers || [];
    const matchText = direction.promptOnly ? (event.prompt || "") : text;
    const textHit = promptTerms.some((term) => wordOrPhraseHit(term, matchText));
    const projectHit = projectTerms.some((term) => wordOrPhraseHit(term, project));
    if (textHit || projectHit) matched.push(direction);
  }
  return matched;
}

function uniqueSuggestions(config, matched) {
  const seen = new Set();
  const suggestions = [];
  const maxSuggestions = maxSuggestionsFor(config);
  const push = (item, sourceName) => {
    if (!item || !item.skill || seen.has(item.skill)) return;
    seen.add(item.skill);
    suggestions.push({
      skill: item.skill,
      reason: item.reason || sourceName || "релевантно текущему сигналу",
    });
  };

  const hasSliderSignal = matched.some((direction) =>
    ["slider-qa-task-flow", "codexcli-control-plane", "slider-autotests", "ui-qa", "reverse-docs", "editor-assets"].includes(direction.id),
  );
  if (hasSliderSignal) {
    for (const item of config.always || []) push(item, "always");
  }

  const profile = activeProfileConfig(config);
  for (const prioritySkill of (profile && profile.priority_skills) || []) {
    for (const direction of matched) {
      const item = (direction.skills || []).find((candidate) => candidate.skill === prioritySkill);
      if (item) {
        push(item, direction.name);
        break;
      }
    }
  }

  for (const direction of matched) {
    for (const item of direction.skills || []) push(item, direction.name);
  }
  return suggestions.slice(0, maxSuggestions);
}

function renderContext(event, matched, suggestions) {
  if (!suggestions.length) return "";
  const matchedNames = matched.map((direction) => direction.name).join(", ");
  const lines = [
    "slider-web-control-plane skill router: найдены сигналы задачи.",
    `Сигналы: ${matchedNames}.`,
    "Релевантные skills для проверки перед правками:",
  ];
  for (const item of suggestions) {
    lines.push(`- ${item.skill}: ${item.reason}`);
  }
  lines.push("Если задача действительно затрагивает эти области, прочитай соответствующий SKILL.md до изменения файлов.");
  if (event.hook_event_name === "PostToolUse") {
    lines.push("Это подсказка по результату tool call; она не заменяет исходный результат инструмента.");
  }
  return lines.join("\n");
}

function signature(event, suggestions) {
  const skills = suggestions.map((item) => item.skill).sort().join("|");
  return crypto
    .createHash("sha1")
    .update(`${event.session_id || ""}|${event.cwd || ""}|${event.hook_event_name || ""}|${skills}`)
    .digest("hex");
}

function markerPath(stateDir, event) {
  const key = crypto
    .createHash("sha1")
    .update(`${event.session_id || ""}|${event.cwd || ""}|${event.hook_event_name || ""}`)
    .digest("hex")
    .slice(0, 20);
  return path.join(stateDir, `${key}.txt`);
}

function alreadyEmitted(args, event, suggestions) {
  if (args.force) return false;
  const marker = markerPath(args.stateDir, event);
  const sig = signature(event, suggestions);
  let previous = [];
  try {
    previous = fs.readFileSync(marker, "utf8").trim().split("\n");
    if (previous.includes(sig)) return true;
  } catch {}
  try {
    fs.mkdirSync(path.dirname(marker), { recursive: true });
    fs.writeFileSync(marker, [...previous, sig].join("\n"));
  } catch {}
  return false;
}

function emit(eventName, context) {
  process.stdout.write(
    JSON.stringify({
      hookSpecificOutput: {
        hookEventName: eventName,
        additionalContext: context,
      },
    }),
  );
}

function run(config, event, args, collector) {
  if (!event || !event.hook_event_name) return;
  if ((process.env.CODEX_SKILL_ROUTER || "").toLowerCase() === "off") return;
  if (!["UserPromptSubmit", "PostToolUse"].includes(event.hook_event_name)) return;

  const matched = matchDirections(config, event);
  const suggestions = uniqueSuggestions(config, matched);
  if (!suggestions.length) return;
  const observation = { sessionID: event.session_id, callID: event.tool_use_id,
    sourceID: event.turn_id, skills: suggestions.map((item) => item.skill),
    version: crypto.createHash('sha256').update(JSON.stringify(config)).digest('hex') };
  collector?.record({ ...observation, type: 'router.calculated' });
  if (alreadyEmitted(args, event, suggestions)) {
    collector?.record({ ...observation, type: 'router.suppressed' });
    return;
  }

  const context = renderContext(event, matched, suggestions);
  if (!context) return;
  emit(event.hook_event_name, context);
  collector?.record({ ...observation, type: 'router.emitted', sourceID: context });
}

function assertSelfTest(name, condition) {
  if (!condition) {
    console.error(`Self-test failed: ${name}`);
    process.exit(1);
  }
}

function makeFixture(root, relativePath, content) {
  const target = path.join(root, relativePath);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, content);
}

function selfTest(args) {
  const config = readJson(args.config);
  const requiredSkills = new Set();
  for (const direction of config.directions || []) {
    for (const item of direction.skills || []) requiredSkills.add(item.skill);
  }
  for (const item of config.always || []) requiredSkills.add(item.skill);

  const missing = [];
  for (const skill of requiredSkills) {
    const skillPath = path.join(process.cwd(), ".agents", "skills", skill, "SKILL.md");
    if (!fs.existsSync(skillPath)) missing.push(skill);
  }
  assertSelfTest("all referenced skills exist", missing.length === 0);

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "codex-skill-router-self-test-"));
  try {
    const apiProject = path.join(tmp, "slider-autotests-like");
    fs.mkdirSync(apiProject, { recursive: true });
    makeFixture(apiProject, "pytest.ini", "[pytest]\n");
    makeFixture(apiProject, "impact_mapping.json", "{}\n");
    makeFixture(apiProject, "conftest.py", "# fixtures\n");

    const genericProject = path.join(tmp, "generic");
    fs.mkdirSync(genericProject, { recursive: true });
    makeFixture(genericProject, "README.md", "# Notes\n");
    makeFixture(genericProject, "AGENTS.md", "# Local rules\n");

    const promptEvent = {
      session_id: "self-test",
      turn_id: "turn",
      cwd: process.cwd(),
      hook_event_name: "UserPromptSubmit",
      permission_mode: "default",
      prompt: "Проведи targeted QA по Slider AI slider-autotests pytest playwright",
      model: "gpt-5",
    };
    // Сигналы рабочего дерева делают подсказки недетерминированными: грязный checkout
    // добавляет лишние направления и вытесняет ожидаемые skills за maxSuggestions.
    // Проверки соответствия направлений должны не зависеть от текущего dirty-state.
    const previousPromptSignals = process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS;
    process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS = "off";
    const promptMatched = matchDirections(config, promptEvent);
    for (const [prompt, expected] of [["Проведи ретроспективу 29364", true],
      ["Тестируй", false], ["Подготовь вердикт", false], ["Доставь автотесты", false]]) {
      const hints = uniqueSuggestions(config, matchDirections(config, { ...promptEvent, prompt }));
      assertSelfTest(prompt, hints.some(item => item.skill === "qa-retrospective-performance") === expected);
    }
    const promptContext = renderContext(promptEvent, promptMatched, uniqueSuggestions(config, promptMatched));
    assertSelfTest("prompt suggests context-engineering", promptContext.includes("context-engineering"));
    assertSelfTest("full-cycle prompt suggests slider-qa-loop", promptContext.includes("slider-qa-loop"));
    assertSelfTest("explicit-only API skill is not suggested", !promptContext.includes("slider-api-testing"));

    const uiEvent = {
      ...promptEvent,
      prompt: "Проверь playwright page.locator в UI-тесте",
    };
    const uiMatched = matchDirections(config, uiEvent);
    const uiContext = renderContext(uiEvent, uiMatched, uniqueSuggestions(config, uiMatched));
    assertSelfTest("UI-only prompt suggests slider-ui-testing", uiContext.includes("slider-ui-testing"));

    const projectEvent = {
      ...promptEvent,
      cwd: apiProject,
      prompt: "Проверь текущий проект и предложи следующий шаг",
    };
    const projectMatched = matchDirections(config, projectEvent);
    const projectContext = renderContext(projectEvent, projectMatched, uniqueSuggestions(config, projectMatched));
    assertSelfTest("project markers keep only implicit skills", projectContext.includes("context-engineering"));
    assertSelfTest("project markers do not suggest explicit API skill", !projectContext.includes("slider-api-testing"));

    const ownershipEvent = {
      ...promptEvent,
      prompt: "Проведи анализ связки slider-web-control-plane, slider-autotests и slider-qa-docs с docs_ownership_sync",
    };
    const ownershipMatched = matchDirections(config, ownershipEvent);
    const ownershipContext = renderContext(
      ownershipEvent,
      ownershipMatched,
      uniqueSuggestions(config, ownershipMatched),
    );
    assertSelfTest(
      "slider-qa-docs ownership matches reverse docs direction",
      ownershipMatched.some((direction) => direction.id === "reverse-docs"),
    );
    assertSelfTest(
      "explicit-only reverse docs skill is not suggested",
      !ownershipContext.includes("sdet-reverse-engineering-docs"),
    );
    if (previousPromptSignals === undefined) delete process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS;
    else process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS = previousPromptSignals;

    const localProject = path.join(tmp, "local-signals");
    fs.mkdirSync(localProject, { recursive: true });
    spawnSync("git", ["init", "-q"], { cwd: localProject });
    makeFixture(localProject, "dirty-note.txt", "dirty\n");
    makeFixture(localProject, ".reports/qa-task-states/99999-testing.json", '{"stage":"testing"}\n');
    const localEvent = {
      ...promptEvent,
      cwd: localProject,
      prompt: "Кратко опиши следующий шаг",
    };
    const signalText = localSignalText(localEvent);
    assertSelfTest("dirty files are visible as local signal", signalText.includes("dirty-note.txt"));
    assertSelfTest("task-state phase is visible as local signal", signalText.includes("mode: testing"));
    const localMatched = matchDirections(config, localEvent);
    const localContext = renderContext(localEvent, localMatched, uniqueSuggestions(config, localMatched));
    assertSelfTest("task-state phase suggests qa loop", localContext.includes("slider-qa-loop"));
    const previousLocalSignals = process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS;
    process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS = "off";
    try {
      assertSelfTest("local signals can be disabled", localSignalText(localEvent) === "");
    } finally {
      if (previousLocalSignals === undefined) delete process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS;
      else process.env.CODEX_SKILL_ROUTER_LOCAL_SIGNALS = previousLocalSignals;
    }

    const previousProfile = process.env.CODEX_SKILL_ROUTER_PROFILE;
    try {
      if (previousProfile !== undefined) delete process.env.CODEX_SKILL_ROUTER_PROFILE;
      const defaultMatched = matchDirections(config, { ...promptEvent, cwd: apiProject });
      const defaultSuggestions = uniqueSuggestions(config, defaultMatched);
      assertSelfTest("default profile caps suggestions at 3", defaultSuggestions.length <= 3);
      assertSelfTest(
        "default profile keeps context gate hints",
        defaultSuggestions.some((item) => item.skill === "context-engineering"),
      );

      process.env.CODEX_SKILL_ROUTER_PROFILE = "default";
      const optOutSuggestions = uniqueSuggestions(config, defaultMatched);
      assertSelfTest("default env opt-out restores 8 suggestions", optOutSuggestions.length > 3);

      process.env.CODEX_SKILL_ROUTER_PROFILE = "qa";
      const qaSuggestions = uniqueSuggestions(config, defaultMatched);
      assertSelfTest("qa profile caps suggestions at 3", qaSuggestions.length <= 3);
      assertSelfTest(
        "qa profile keeps context gate hints",
        qaSuggestions.some((item) => item.skill === "context-engineering"),
      );
    } finally {
      if (previousProfile === undefined) delete process.env.CODEX_SKILL_ROUTER_PROFILE;
      else process.env.CODEX_SKILL_ROUTER_PROFILE = previousProfile;
    }

    const genericEvent = {
      ...promptEvent,
      cwd: genericProject,
      prompt: "Сделай краткую формулировку письма",
    };
    const genericMatched = matchDirections(config, genericEvent);
    assertSelfTest("generic project stays silent", uniqueSuggestions(config, genericMatched).length === 0);

    const postEvent = {
      session_id: "self-test",
      turn_id: "turn",
      cwd: apiProject,
      hook_event_name: "PostToolUse",
      permission_mode: "default",
      tool_name: "Bash",
      tool_use_id: "call",
      tool_input: { command: "rg playwright tests" },
      tool_response: { text: "tests/e2e/test_editor.py uses pytest-playwright and page.locator" },
      model: "gpt-5",
    };
    const postMatched = matchDirections(config, postEvent);
    const postContext = renderContext(postEvent, postMatched, uniqueSuggestions(config, postMatched));
    assertSelfTest("post tool suggests ui testing", postContext.includes("slider-ui-testing"));
    assertSelfTest("UI не запускает отдельный console audit", !postContext.includes("qa-frontend-scan"));
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }

  console.log("OK: codex skill router self-test passed");
}

function main() {
  const args = parseArgs(process.argv);
  if (args.selfTest) {
    selfTest(args);
    return;
  }
  let config;
  try {
    config = readJson(args.config);
  } catch {
    console.error("[skill-router] CONFIG_UNAVAILABLE: проверь файл правил маршрутизации");
    process.exitCode = 1;
    return;
  }
  const event = readStdinJson();
  let collector;
  try {
    const telemetry = require('./lib/agent-telemetry.cjs');
    if (event?.model === 'opencode') {
      collector = require('./lib/agent-telemetry-next.cjs').createCollector({ directory: event?.cwd, maintainStorage: false });
    } else {
      collector = telemetry.createCollector({ client: 'codex', directory: event?.cwd });
      telemetry.observeCodex(collector, event);
    }
  } catch {}
  try { run(config, event, args, collector); }
  finally { collector?.close(); }
}

main();
