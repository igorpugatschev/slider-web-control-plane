import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import test from "node:test";

const require = createRequire(import.meta.url);
const {
  validateQaWikiPolicy,
  FLOW_POLICY_PATHS,
  TASK_RUNNER_POLICY_PATHS,
  validateFlowPolicy,
  validateTaskRunnerPolicy,
  validateSkillsList,
  readSkillContent,
} = require("../check-agent-prompt-regression.js");
const root = new URL("../../", import.meta.url);
const prefix = "agents/slider-ai-qa/";
const fullCycle = `${prefix}prompts/slider-qa-task-full-cycle.md`;

for (const skillsRoot of [`${prefix}skills/`, ".agents/skills/"]) {
  for (const skill of ["qa-bug-hunt", "slider-runtime-characterization"]) {
    test(`проверка цепочки до классификации находки: ${skillsRoot}${skill}`, () => {
      const content = readFileSync(new URL(`${skillsRoot}${skill}/SKILL.md`, root), "utf8");
      const section = content.split("## Проверка кода перед классификацией")[1]?.split("\n## ")[0];
      assert.ok(section, "нужен явный критерий до классификации, а не только source gate на входе");
      for (const requirement of [
        /локальный обработчик/,
        /общие обработчики событий/,
        /момент принятия значения/,
        /сохранение.*debounce/s,
        /существующем evidence/,
        /выполнена.*не выполнена/s,
        /Код объясняет реализацию, но не доказывает/,
        /Неизвестная root cause не отменяет/,
      ]) assert.match(section, requirement);
    });
  }
}

test("при конфликте ветки очередь переходит к следующей карточке только после остановки текущей", () => {
  const rules = readFileSync(new URL("AGENTS.md", root), "utf8").replace(/\s+/g, " ");
  assert.match(rules, /Конфликт продуктовой ветки устраняет разработчик/);
  assert.match(rules, /сохраните выполненную работу и остановите этап\. После этого можно взять следующую разрешённую карточку/);
  assert.match(rules, /Параллельные исполнители допустимы для работ вне карточек/);
});
const state = `${prefix}references/slider-qa-task-state.md`;
const valid = `
Подтверди SHA и content evidence до source analysis.
Статус — не реже 60 секунд; длительная команда неблокирующая.
Не опрашивай watchers ради статуса.
`;

for (const relativePath of TASK_RUNNER_POLICY_PATHS) {
  test(`task-runner gate закреплён: ${relativePath}`, () => {
    const content = readSkillContent(fileURLToPath(new URL(relativePath, root)));
    assert.deepEqual(validateTaskRunnerPolicy(relativePath, content), []);
    assert.ok(validateTaskRunnerPolicy(relativePath, content.replaceAll("run-slider-qa-task-tests.mjs", "direct-pytest"))
      .some((error) => error.includes("run-slider-qa-task-tests.mjs")));
    assert.ok(validateTaskRunnerPolicy(relativePath, content.replaceAll("reuse | extend | new", "always-new"))
      .some((error) => error.includes("reuse | extend | new")));
  });
}

for (const relativePath of FLOW_POLICY_PATHS) {
  test(`принимает штатный режим и явный manual/recovery: ${relativePath}`, () => {
    assert.deepEqual(validateFlowPolicy(relativePath, valid), []);
  });

  test(`проверяет действующий документ: ${relativePath}`, () => {
    const content = readSkillContent(fileURLToPath(new URL(relativePath, root)));
    assert.deepEqual(validateFlowPolicy(relativePath, content), [], fileURLToPath(new URL(relativePath, root)));
  });
}

for (const [name, relativePath, obsolete, expected] of [
  ["обязательный watcher stop полного цикла", fullCycle,
    'codebase_watch(action="stop")', "устаревшее routine действие"],
  ["15–20 минут между статусами полного цикла", fullCycle,
    "Обновляй его при смене фазы либо через 15–20 минут длительной работы.", "устаревший интервал"],
  ["15-20 минут между статусами task-state", state,
    "Обновлять при смене фазы или через 15-20 минут длительной команды.", "устаревший интервал"],
  ["обязательная подготовка всех repos", `${prefix}skills/slider-qa-design-flow/SKILL.md`,
    "Продолжай только после `SYNC_AND_INDEX_CURRENT` для всех шести repos", "устаревшее routine действие"],
]) {
  test(`отклоняет возврат: ${name}`, () => {
    assert.ok(validateFlowPolicy(relativePath, `${valid}\n${obsolete}`).some((error) => error.includes(expected)));
  });
}

for (const relativePath of FLOW_POLICY_PATHS.filter((candidate) => candidate !== state)) {
  test(`routine stop запрещён во всех source entrypoints: ${relativePath}`, () => {
    const errors = validateFlowPolicy(relativePath, `${valid}\ncodebase_watch(action="stop")`);
    assert.ok(errors.some((error) => error.includes("устаревшее routine действие")));
  });
}

test("обычный Graphify QA не требует legacy contract или watcher", () => {
  const graphifyPolicy = "graphify-first, context_gate_v1, typed scoped fallback; статус не реже 60 секунд.";
  for (const relativePath of FLOW_POLICY_PATHS) {
    assert.deepEqual(validateFlowPolicy(relativePath, graphifyPolicy), []);
  }
});

test("60 секунд обязательны независимо от отсутствия старого интервала", () => {
  assert.ok(validateFlowPolicy(state, valid.replace("60 секунд", "по завершении команды"))
    .some((error) => error.includes("нет ограничения интервала")));
});

test("узкий guard не запрещает посторонние документы и самостоятельные maintenance-примеры", () => {
  assert.deepEqual(validateFlowPolicy("docs/unrelated-maintenance.md", 'codebase_watch(action="stop")'), []);
});

test("принимает список навыков, совпадающий с каталогами", () => {
  const content = readFileSync(new URL("AGENTS.md", root), "utf8");
  const names = new Set(
    readdirSync(new URL(".agents/skills", root), { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => entry.name),
  );
  assert.deepEqual(validateSkillsList(content, names), []);
});

test("отклоняет навык, пропущенный в списке AGENTS.md", () => {
  const content = readFileSync(new URL("AGENTS.md", root), "utf8");
  const names = new Set([
    ...readdirSync(new URL(".agents/skills", root), { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => entry.name),
    "not-listed-skill",
  ]);
  assert.ok(validateSkillsList(content, names)
    .some((error) => error.includes("not-listed-skill")));
});

test("отклоняет навык в списке, которого нет среди каталогов", () => {
  const section = [
    "## Навыки (Skills)",
    "Активируй подходящие навыки в зависимости от задачи.",
    "| `ghost-skill` | описание |",
    "## Интерактивная карта репозитория",
  ].join("\n");
  assert.ok(validateSkillsList(section, new Set())
    .some((error) => error.includes("ghost-skill") && error.includes("отсутствует в каталогах")));
});

test("требует фразу активации и наличие раздела навыков", () => {
  const withoutPhrase = [
    "## Навыки (Skills)",
    "| `alpha` | описание |",
    "## Интерактивная карта репозитория",
  ].join("\n");
  assert.ok(validateSkillsList(withoutPhrase, new Set(["alpha"]))
    .some((error) => error.includes("активировать подходящие навыки")));
  assert.ok(validateSkillsList("## Другой раздел", new Set(["alpha"]))
    .some((error) => error.includes("нет раздела")));
});

test("не считает навыками таблицы в следующих разделах", () => {
  const content = [
    "## Навыки (Skills)",
    "Активируй подходящие навыки в зависимости от задачи.",
    "| `alpha` | описание |",
    "## Маршрутизация проектов QA",
    "| `slider-ai` | `agents/slider-ai-qa/` |",
    "| `slider-diagram` | `agents/slider-diagram-autotests/` |",
  ].join("\n");
  assert.deepEqual(validateSkillsList(content, new Set(["alpha"])), []);
});

test("отклоняет навык, упомянутый в прозе и отсутствующий в каталогах", () => {
  const content = [
    "## Навыки (Skills)",
    "Активируй подходящие навыки в зависимости от задачи.",
    "| `alpha` | описание |",
    "## Визуальные объяснения",
    "При объяснении используй навык `ghost-skill` там, где это полезно.",
  ].join("\n");
  assert.ok(validateSkillsList(content, new Set(["alpha"]))
    .some((error) => error.includes("ghost-skill") && error.includes("упомянут в тексте")));
});

test("разрешает клиентский навык, помеченный как необязательный", () => {
  const content = [
    "## Навыки (Skills)",
    "Активируй подходящие навыки в зависимости от задачи.",
    "| `alpha` | описание |",
    "## Визуальные объяснения",
    "Используй навык `visualize`, если клиент его предоставляет; базовый контракт — mermaid.",
  ].join("\n");
  assert.deepEqual(validateSkillsList(content, new Set(["alpha"])), []);
});


const { COMPLETION_POLICY_PATHS, validateCompletionPolicy, validateProductBranchPolicy } = require("../check-agent-prompt-regression.js");
for (const relativePath of COMPLETION_POLICY_PATHS) {
  test(`completion policy: ${relativePath}`, () => {
    const content = readFileSync(new URL(relativePath, root), "utf8");
    assert.deepEqual(validateCompletionPolicy(content), []);
    for (const token of ["completion review", "BLOCKED", "пауз", "compaction", "обязательства"]) {
      assert.ok(validateCompletionPolicy(content.toLowerCase().replaceAll(token.toLowerCase(), "REMOVED")).length > 0, token);
    }
  });
}
test("возврат product-веток и подмена deploy source-сверкой обнаруживаются", () => {
  for (const obsolete of [
    "Создать только свои временные product-ветки",
    "Пользователь разрешил подготовку и удаление только собственных временных product-веток",
    "отдельное доказательство деплой-канала не требуется",
  ]) assert.ok(validateProductBranchPolicy( obsolete ).length > 0);
  assert.deepEqual(validateProductBranchPolicy("Существующая ветка разработчика; product-ветки не создавать."), []);
});

test('очередь testing продолжается, но разрешение на сборку не расширяется', () => {
  const skill = readFileSync(new URL(`${prefix}skills/slider-qa-loop/SKILL.md`, root), 'utf8');
  for (const path of ['agents/slider-ai-qa/AGENTS.md', `${prefix}skills/slider-qa-loop/SKILL.md`, `${prefix}prompts/slider-qa-branch-deploy-testing.md`]) {
    const text = readFileSync(new URL(path, root), 'utf8');
    assert.match(text, /продолжи разрешённую очередь/, path);
    assert.match(text, /пауз[аеы] пользователя/, path);
    assert.doesNotMatch(text, /После (?:краткого отчёта с verdict|verdict и краткой ретроспективы) остановись|После verdict остановиться/, path);
  }
  assert.match(skill, /новый SHA или повторная сборка требуют отдельной команды/);
  assert.match(skill, /не меня[йя] стенд с pending build/i);
});

test('проверка готовности и повторные прогоны не подменяют продуктовый oracle', () => {
  const skill = readFileSync(new URL(`${prefix}skills/slider-qa-loop/SKILL.md`, root), 'utf8');
  assert.match(skill, /source\/deployed SHA/);
  assert.match(skill, /базового образа в используемом\nDocker daemon/);
  assert.match(skill, /штатную достижимость действия, фокус и\nвыделение/);
  assert.match(skill, /Повторяющийся симптом после одной recovery требует разбора причины/);
  assert.match(skill, /повторяй только затронутый сценарий/);
  assert.match(skill, /не меняй\noracle ради зелёного результата/);
  assert.equal(skill, readFileSync(new URL('.agents/skills/slider-qa-loop/SKILL.md', root), 'utf8'));
});

const wikiPolicy = readFileSync(new URL("docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md", root), "utf8");
test("QA-вики сохраняет приоритет, приёмку, conflict gate и функциональную навигацию", () => {
  assert.deepEqual(validateQaWikiPolicy(wikiPolicy), []);
  for (const token of ["Внешняя Яндекс Вики аналитика имеет приоритет над QA-вики", "ORACLE_GAP",
    "После исследования, тестирования и явной приёмки задачи", "docs/onboarding/functionality.md",
    "При доставке каждой принятой задачи", "ссылки на проверенные сценарии", "slider-qa-docs/main", "non-current"]) {
    assert.ok(validateQaWikiPolicy(wikiPolicy.replaceAll(token, "")).length > 0, token);
  }
});

test("обычная QA-задача связывает порядок, QA-базу, reuse и неизменность oracle с --regular", () => {
  const contract = readFileSync(new URL("agents/slider-ai-qa/references/regular-task-contract.md", root), "utf8");
  for (const token of ["Проверка правки → смежный регресс", "regular_task_v1.regression",
    "change_ids", "adjacent_ids", "qa_baseline", "reuse_review", "oracle_review", "REQUIREMENT_CHANGE", "--regular"]) {
    assert.ok(contract.includes(token), token);
  }
  const phases = readFileSync(new URL("agents/slider-ai-qa/skills/slider-qa-loop/references/phases.md", root), "utf8");
  assert.match(phases, /Сначала завершить набор проверки правки/);
  assert.match(phases, /затем смежный регресс/);
});
