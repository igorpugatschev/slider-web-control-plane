import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { renderLaunchGuide } from "../generate-qa-launch-guide.mjs";
const config = JSON.parse(fs.readFileSync("configs/qa-launch-presets.json", "utf8"));
test("методология и PowerPoint используют graphify-first без устаревших маршрутов", () => {
  for (const file of ["agents/slider-ai-qa/skills/slider-test-design/SKILL.md", "agents/slider-ai-qa/skills/slider-test-design/references/methodology-knowledge-contract.md", "agents/slider-ai-qa/skills/slider-test-design/references/powerpoint-reference-contract.md"]) {
    const text = fs.readFileSync(file, "utf8");
    assert.match(text, /graphify-first/i, file);
  }
});
test("черновик design не запускает runtime без отдельного разрешённого testing", () => {
  for (const file of ["agents/slider-ai-qa/prompts/slider-qa-design.md", "agents/slider-ai-qa/skills/slider-qa-design-flow/SKILL.md", "agents/slider-ai-qa/skills/slider-qa-design-flow/references/manual-test-case-contract.md"]) {
    const text = fs.readFileSync(file, "utf8");
    assert.match(text, /без разрешённого testing/i, file);
    assert.doesNotMatch(text, /характеризация выполняется до `USER_REVIEW`|в том же запуске выполнил bounded characterization/i, file);
  }
});
test("verdict задачи не прерывает разрешённую очередь", () => {
  const prompt = fs.readFileSync("agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md", "utf8");
  assert.doesNotMatch(prompt, /После verdict остановиться/);
  assert.match(prompt, /После verdict текущей задачи[\s\S]*продолжи разрешённую очередь/);
  assert.match(prompt, /не выполнять stage merge или delivery в main/i);
  assert.doesNotMatch(prompt, /один явно объединённый scope/);
});
test("проверка готовности нагрузки не запускает профиль без preflight", () => {
  const text = fs.readFileSync("agents/slider-ai-qa/prompts/load-performance-run.md", "utf8");
  assert.doesNotMatch(text, /--skip-pytest-preflight/);
  assert.match(text, /k6 version/);
});
test("аудит stage не запускает bug-hunt вне testing", () => {
  const text = fs.readFileSync("agents/slider-ai-qa/prompts/slider-qa-stage-coverage-audit.md", "utf8");
  assert.doesNotMatch(text, /bounded `\$qa-bug-hunt`/);
  assert.match(text, /гипотезы передай в разрешённый testing/);
});
test("task probe проходит launcher и наследует разрешение автоматизации", () => {
  for (const file of ["agents/slider-ai-qa/skills/qa-bug-hunt/SKILL.md", "agents/slider-ai-qa/skills/slider-ui-testing/SKILL.md", "agents/slider-ai-qa/skills/slider-qa-loop/references/phases.md", "agents/slider-ai-qa/prompts/slider-qa-stage-coverage-audit.md"]) {
    const text = fs.readFileSync(file, "utf8");
    assert.match(text, /scripts\/run-slider-qa-task-tests\.mjs/, file);
  }
  assert.doesNotMatch(fs.readFileSync("agents/slider-ai-qa/prompts/slider-qa-stage-coverage-audit.md", "utf8"), /content-bound MUTATION_APPROVAL/);
});
test("идентификатор принадлежит ПК, а завершённые изменения и ветки не остаются без доставки", () => {
  const rules = fs.readFileSync("AGENTS.md", "utf8");
  const writers = fs.readFileSync("docs/slider-ai/parallel-writers.md", "utf8");
  assert.match(writers, /`qa-mac` — все исполнители на Mac/);
  assert.match(writers, /`qa-pc` исключён из процесса/);
  assert.doesNotMatch(rules, /локальный тест на\s+qa-pc/);
  assert.match(rules, /после приёмки задачи и доставки её правок в `main`/i);
  assert.match(rules, /Если задача ещё не принята,[\s\S]*--park/);
  assert.match(rules, /не разрешает product merge/);
});
test("обзор и README сохраняют единый состав ролей и границы запусков QA-loop", () => {
  const architecture = fs.readFileSync("docs/slider-ai/agent-testing-architecture.md", "utf8");
  const readme = fs.readFileSync("agents/slider-ai-qa/README.md", "utf8");
  assert.match(architecture, /один Controller \(`SINGLE_WRITER`\)/);
  assert.match(architecture, /отсутствие необязательного участника не блокирует/);
  assert.match(architecture, /специальные обязательные checkpoints сохраняются/);
  assert.doesNotMatch(architecture, /как минимум три независимых участника/);
  assert.match(readme, /context-review → testing → stage-regression/);
  assert.match(readme, /Деплой конкретного\s+candidate требует отдельной команды пользователя/);
  assert.match(readme, /предыдущая команда не разрешает следующий этап автоматически/);
  assert.doesNotMatch(readme, /двухэтапный запуск|отдельный вариант `ON_PASS`/);
});
test("три этапа не дают неявных разрешений на сборку, merge и delivery", () => {
  const guide = renderLaunchGuide(config);
  assert.deepEqual([...guide.matchAll(/^mode: (.+)$/gm)].map(match => match[1]),
    ["context-review", "testing", "stage-regression"]);
  assert.match(guide, /### 2\.1\. Ретест после доработки/);
  assert.match(guide, /первая целевая UI-проверка — причина возврата/);
  assert.match(guide, /Старый PASS не переносится/);
  assert.match(guide, /Рабочий единственный egress OpenCode не доказан/);
  assert.match(guide, /mode: context-review/);
  assert.match(guide, /mode: testing/);
  assert.match(guide, /mode: stage-regression/);
  assert.match(guide, /только по отдельной/);
  assert.match(guide, /Merge в stage выполняет пользователь/);
  assert.match(guide, /candidate на olddev → исследование и стабильные автотесты/);
  assert.match(guide, /Локальный стенд не использовать до отдельного распоряжения/);
  assert.doesNotMatch(guide, /local-dev|local-production|деплой local/);
  assert.match(guide, /В работе одна карточка и один исполнитель/);
  assert.match(guide, /Передай ему runtime и дождись результата/);
  assert.match(guide, /Начни с инвентаризации и прогона существующих автотестов/);
  for (const key of ["levels_reference", "user_guide"]) {
    assert.ok(fs.existsSync(config[key]), `${key}: ссылка ведёт на существующую инструкцию`);
    assert.ok(guide.includes(config[key]), `${key}: инструкция доступна из точки входа`);
  }
  assert.doesNotMatch(guide, /Merge выполняй|acceptance_approval: ON_PASS/);

  const testing = config.branch_deploy_testing.join('\n');
  assert.match(testing, /delivery_approval: NONE/);
  assert.match(testing, /acceptance_approval: NONE/);
  assert.match(testing, /отдельной команде/);
  assert.match(testing, /затем остановись/);
  assert.doesNotMatch(testing, /COMMIT_MERGE_PUSH/);
  assert.doesNotMatch(config.context_review.join("\n"), /COMMIT_MERGE_PUSH/);
  const stage = config.stage_regression.join('\n');
  assert.match(stage, /успешной сборки stage/);
  assert.match(stage, /целевой регресс: правки задачи и смежные критические пути/);
  assert.match(stage, /моей приёмки/);
  assert.match(stage, /delivery_approval: COMMIT_MERGE_PUSH/);
  assert.match(stage, /acceptance_approval: NONE/);
  assert.match(stage, /полный QA-loop не повторяй/);
  assert.match(testing, /FUNCTIONAL_PASS.*READY_FOR_MERGE/);
  assert.match(stage, /один раз выполни весь переданный пакет.*Итоговый PASS/);
});

test("единая точка входа: короткий текст, основной процесс и ссылки в обзоре", () => {
  const guide = renderLaunchGuide(config);
  assert.match(guide, /единственная точка входа/);
  assert.match(guide, /## Вход OpenCode/);
  assert.match(guide, /slider-qa-loop\/SKILL\.md/);
  assert.match(guide, /slider-qa-task-full-cycle\.md/);
  assert.match(guide, /slider-qa-loop\/references\/phases\.md/);

  for (const key of ["context_review", "branch_deploy_testing", "stage_regression"]) {
    const preset = config[key].join("\n");
    assert.match(preset, /^Используй \$slider-qa-loop\.$/m, `${key}: вход начинается с навыка`);
    assert.match(preset, /^mode: /m, `${key}: режим называет этап`);
    assert.doesNotMatch(preset, /Основной процесс/, `${key}: шаги не дублируются в тексте входа`);
  }
  assert.ok(!("process_lines" in config), "process_lines удалён: шаги живут в навыке");

  const source = fs.readFileSync("scripts/generate-qa-launch-guide.mjs", "utf8");
  assert.doesNotMatch(source, /qa-short-launch/, "генератор пишет только QA-LAUNCH.md");
  assert.ok(fs.existsSync("QA-LAUNCH.md"));
  assert.ok(!fs.existsSync("docs/qa-short-launch.md"), "копия гайда удалена");

  const testingPreset = config.branch_deploy_testing.join("\n");
  assert.match(testingPreset, /deploy_target: olddev/, "testing явно назначает olddev");
  assert.doesNotMatch(testingPreset, /branch_commit на olddev/, "testing не фиксирует olddev по умолчанию");
  assert.match(testingPreset, /WAITING_DEPLOY/);
  const deploy = config.deploy_candidate.join("\n");
  assert.match(deploy, /deploy_target: olddev/);
  assert.doesNotMatch(deploy, /^variant:/m, "вариант называется deploy_target");
  assert.match(deploy, /не этап QA/);
  const acceptance = config.acceptance_delivery.join("\n");
  assert.match(acceptance, /ретроспективу телеметрии/);
  assert.match(acceptance, /не меняй verdict/);
});

test("возврат и отдельная ретроспектива копируются без запуска этапа или приёмки", () => {
  const guide = renderLaunchGuide(config);
  for (const [title, lines] of [
    ["Возврат на доработку", config.return_for_rework],
    ["Только ретроспектива", config.retrospective_only],
  ]) {
    assert.ok(guide.includes(`### ${title}\n\n\`\`\`text\n${lines.join("\n")}\n\`\`\``));
    assert.doesNotMatch(lines.join("\n"), /^mode:|COMMIT_MERGE_PUSH/m);
  }
  assert.match(config.return_for_rework.join("\n"), /запрете push не вызывай --park/);
  assert.match(config.retrospective_only.join("\n"), /Не запускай QA, не меняй verdict или приёмку/);
  assert.equal(fs.readFileSync("QA-LAUNCH.md", "utf8"), guide);
});

test("testing включает риск-сценарии и внутренний bug-hunt", () => {
 const t=config.branch_deploy_testing.join("\n");
 assert.match(t,/ledger рискованных сценариев/); assert.match(t,/явно вызови \$qa-bug-hunt внутри testing/);
 const phases=fs.readFileSync("agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md","utf8");
 for(const marker of ["общий task state", "ORACLE_GAP/BLOCKED", "не даёт", "непроверенный сценарий"]) assert.ok(phases.includes(marker));
});

test("bug-hunt наследует полномочия testing и не создаёт второй процесс", () => {
  const skill = fs.readFileSync("agents/slider-ai-qa/skills/qa-bug-hunt/SKILL.md", "utf8");
  const contract = fs.readFileSync("agents/slider-ai-qa/skills/qa-bug-hunt/references/candidate-contract.md", "utf8");
  assert.match(skill, /наследует task state, точные SHA/);
  assert.match(skill, /если их нет,\s*вызов не нужен/);
  assert.match(skill, /без второго approval/);
  assert.match(skill, /пользовательское воспроизведение/);
  assert.match(skill, /опровергающие доказательства/);
  assert.match(skill, /альтернативные объяснения/);
  assert.match(skill, /отсутствие опровержения не доказывает дефект/);
  assert.match(contract, /`hypothesis_ledger`/);
  assert.match(contract, /обязательный scorecard или новый approval не создаются/);
  assert.match(contract, /ранее\s*полученное runtime evidence можно использовать повторно/);
  assert.doesNotMatch(contract, /MUTATION_APPROVAL|scenario_ledger/);
});

test("source-гипотезы формируются до runtime для обеих частей монолита", () => {
  const prompt = fs.readFileSync("agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md", "utf8");
  const phases = fs.readFileSync("agents/slider-ai-qa/skills/slider-qa-loop/references/phases.md", "utf8");
  const beforeTesting = prompt.slice(0, prompt.indexOf("Для `testing` выполни delta-review"));
  assert.match(beforeTesting, /Editor и Flask/);
  assert.match(beforeTesting, /`hypothesis_ledger`[\s\S]*до runtime/);
  assert.match(beforeTesting, /гипотезы, не подтверждённые runtime bugs/);
  assert.match(phases, /Сформировать или дополнить общий `hypothesis_ledger`[\s\S]*до runtime/);
  assert.match(prompt, /неизвестную root cause укажи отдельно/);
});

test("основной маршрут привязан к candidate, отдельным задачам и результату разработчика", () => {
  const loop = fs.readFileSync("agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md", "utf8");
  const prompt = fs.readFileSync("agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md", "utf8");
  assert.doesNotMatch(loop, /stage_sha_before_index == local_stage_sha/);
  assert.match(loop, /frozen candidate[\s\S]*indexed_source_sha/);
  assert.doesNotMatch(loop, /общие сценарии scope могут жить в одной/);
  assert.match(loop, /одна задача[\s\S]*одн[аой]+ ветк/i);
  assert.match(loop, /\$qa-bug-hunt[\s\S]*выбранных достижимых гипотез/);
  assert.match(prompt, /результат разработчика[\s\S]*требованиями[\s\S]*diff/i);
});

test("альтернативные маршруты не подменяют runtime identity Редактора маркером или stage", () => {
  for (const path of ["agents/slider-ai-qa/prompts/slider-qa-verified-audit.md", "agents/slider-ai-qa/skills/slider-runtime-characterization/SKILL.md", "agents/slider-ai-qa/roles/tester.md"]) {
    const text = fs.readFileSync(path, "utf8");
    assert.match(text, /frontend\/backend SHA/);
    assert.match(text, /недоказанн(?:ая|ой) identity блокирует/i);
    assert.doesNotMatch(text, /runtime SHA.{0,40}не блокируют|Runtime SHA и bundle marker — optional/s);
  }
});
