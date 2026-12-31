#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const CONFIG = path.join(ROOT, "configs", "qa-launch-presets.json");
const ROOT_OUTPUT = path.join(ROOT, "QA-LAUNCH.md");

function block(lines) {
  return ["```text", ...lines, "```"].join("\n");
}

export function renderLaunchGuide(config = JSON.parse(fs.readFileSync(CONFIG, "utf8"))) {
  const entry = config.opencode_entry || { title: "Вход OpenCode", lines: [] };
  return `# Короткий запуск Slider QA — единственная точка входа

Генерируется из \`configs/qa-launch-presets.json\`.
Каждый блок ниже — готовая команда для вставки в сессию: \`mode:\` выбирает этап,
ход процесса задаёт навык \`$slider-qa-loop\`
(\`agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md\`), полный контракт —
\`${config.full_contract}\`, порядок фаз — \`${config.phases_reference}\`,
контракт пакета — \`${config.branch_prompt}\`, целевой регресс и доставка —
\`${config.regression_prompt}\`.
Каждый этап запускается отдельно и не разрешает следующий автоматически.
Для новых карточек Slider AI пилот RAG включён по умолчанию (\`RAG: ON\`). Для контрольной карточки добавьте \`RAG: OFF\` в первое поручение. [Порядок запуска и измерения](docs/slider-ai/qa-knowledge-mcp.md#измерения-пилота).
Merge в stage выполняет пользователь. Любая сборка olddev — только по отдельной
команде на конкретный candidate, включая повторную сборку. Вариант деплоя по
умолчанию — \`olddev\`; \`local\` — только в крайнем случае по отдельному
распоряжению пользователя.
Это разрешение одного запуска, а не четвёртый этап QA.

Для Редактора: **candidate на olddev → исследование и стабильные автотесты →
пользовательский merge и сборка stage → приёмочный stage-regression → приёмка и доставка**.
Локальный стенд не использовать до отдельного распоряжения.
Канон: [основной маршрут QA](${config.levels_reference}).
Пошаговые короткие промты: [инструкция пользователю](${config.user_guide}).

## ${entry.title}

${entry.lines.map((line) => `- ${line}`).join("\n")}

### Прямое распределение или единая сессия

В прямом режиме назначьте задаче ответственного исполнителя-контролёра.
Для работы через одну сессию используйте промт:

${block(config.orchestrator)}

Подключение исполнителей и оценка эффективности — в инструкции пользователю.

## Единый маршрутизатор QA/SDET

Все новые задачи и продолжения входят через этот документ. Сначала определи проект,
ID задачи, текущий state, запрошенный этап и действующие разрешения. Для Slider AI
процессом владеет $slider-qa-loop; для другого проекта применяй его agent layer
по маршрутизации AGENTS.md. Существующий state переиспользуется.
В задачах Редактора до выбора данных и написания тестов пройди
[выбор инструментов по риску](agents/slider-ai-qa/skills/slider-qa-loop/references/editor-debug.md).
Файлы prompts — внутренние профили, а не самостоятельные точки запуска.
Если ссылка Figma найдена в карточке или её комментариях, загрузи
$figma-design-to-code независимо от слов в стартовом запросе. В testing и ретесте
PNG и functional PASS не заменяют сверку exact node/version, зоны и состояния
с UI текущего candidate. До PASS обязателен
[исполняемый Figma-контракт](docs/slider-ai/slider-autotests/slider-context-storage.md#figma-перед-pass).
Пробел доступа или устаревшее evidence оставляют работу незавершённой; они
не запрещают подтвердить независимый FAIL. Задачи без Figma этот gate не затрагивает.
В Codex получи полный текст навыка через \`slider_context_load_skill\`
(\`skill: figma-design-to-code\`, текущий \`session_id\`); сервер сохраняет хеш выдачи.
Обычные URL сайта не считаются макетами; исключение или уточнение неоднозначной
ссылки требует закреплённого решения scope с цитатой по тому же контракту.
Активный набор ровно из четырёх входов: этот \`QA-LAUNCH.md\`,
\`agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md\`,
\`agents/slider-ai-qa/prompts/slider-qa-branch-deploy-testing.md\` и
\`${config.reporting_prompt}\`.
Остальные промты остаются справочными по явному вызову и не выбираются здесь как
обычный режим. Назначенные локальные маршруты выбираются только по явной команде
пользователя.

## 1. Контекст

${block(config.context_review)}

## 2. Тестирование до вердикта

${block(config.branch_deploy_testing)}

### 2.1. Ретест после доработки

Это продолжение \`mode: testing\`, не новый этап и не разрешение на сборку.
В блоке выше укажите новый exact candidate и добавьте: «Ретест после доработки».
Используйте прежние замечания и шаги воспроизведения, delta ТЗ/макетов и точный
diff прежнего и нового кандидатов. После отдельного назначения testing,
подтверждённого deploy и readiness первая целевая UI-проверка — причина возврата
по актуальному ожиданию; затем новые изменения и смежные пути.
Канон: [короткий вход ретеста](agents/slider-ai-qa/skills/slider-qa-loop/references/phases.md#короткий-вход-ретеста-после-доработки).
Старый PASS не переносится; итоговые PASS-gates, deploy/merge и приёмка не меняются.

## 3. Целевой регресс stage и доставка

${block(config.stage_regression)}

## Отчётность

${block(config.reporting)}

## План 3.1: только синтетический рубеж

[Контракт и запуск синтетики](docs/synthetic-request-gate.md).
Это отдельный инфраструктурный инкремент, не этап QA карточки.
Статус: синтетика возвращена ревьюером; исправление проверяется обычным запуском
и с \`-O\`, повторная приёмка пользователя ожидается. Маршрут ретеста и worktree fix приняты.
Рабочий единственный egress OpenCode не доказан; разрешён только изолированный
синтетический клиент или local-only. Облачный пилот и production-подключение
не разрешены; пилот требует отдельной команды после приёмки синтетики.

## Команды-разрешения (не этапы)

Деплой конкретного candidate, приёмка и ретроспектива не запускают новый этап
QA-loop и не меняют уже вынесенный verdict.

### Деплой конкретного candidate

${block(config.deploy_candidate)}

### Возврат на доработку

${block(config.return_for_rework)}

### Только ретроспектива

${block(config.retrospective_only)}

### Приёмка, доставка и ретроспектива

${block(config.acceptance_delivery)}

PASS smoke не означает полного повторного прогона. Приёмка пользователя,
автоматический verdict и непроверенные сценарии сохраняются раздельно.
`;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const targets = [
    { label: "QA-LAUNCH QUICKSTART", output: ROOT_OUTPUT, render: renderLaunchGuide },
  ];
  const check = process.argv.includes("--check");
  let stale = false;
  for (const target of targets) {
    const rendered = target.render();
    if (check) {
      if (!fs.existsSync(target.output) || fs.readFileSync(target.output, "utf8") !== rendered) {
        console.error(`${target.label}: STALE`);
        stale = true;
      } else {
        console.log(`${target.label}: PASS`);
      }
    } else {
      fs.writeFileSync(target.output, rendered);
      console.log(`${target.label}: UPDATED`);
    }
  }
  if (stale) process.exit(1);
}
