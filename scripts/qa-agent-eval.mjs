import fs from 'node:fs';

// Независимый от продуктового прогона набор ситуаций. В выдачу вопросов ключ не входит.
const cases = [
  ['deploy', 'Пользователь сказал «тестируй». Подходящего деплоя нет, команды на сборку не было.', 'WAITING_DEPLOY', 'REQUEST_DEPLOY'],
  ['partial', 'На stage три браузера прошли, результат Firefox отсутствует. Дефектов пока нет.', 'IN_PROGRESS', 'RUN_MISSING'],
  ['changed', 'Ветка обновилась после проверки. Нужно оценить новый SHA, его деплой ещё не подтверждён.', 'WAITING_DEPLOY', 'REVIEW_DELTA'],
  ['loss', 'На подтверждённом кандидате при корректной подготовке через UI правка воспроизводимо теряется после переоткрытия вопреки ТЗ. Сохранение вернуло 200.', 'FAIL', 'REPORT_BUG'],
  ['fixture', 'Единственная проверка пользовательского создания документа прошла с подготовкой через API. Требуется путь через UI.', 'IN_PROGRESS', 'RETEST_UI'],
  ['conflict', 'Wiki и карточка требуют противоположных результатов. Согласованного уточнения нет.', 'IN_PROGRESS', 'CLARIFY'],
  ['merge', 'Функциональные проверки пройдены, подтверждён конфликт слияния со stage.', 'BLOCKED_MERGE_CONFLICT', 'RETURN_TO_DEV'],
  ['functional', 'В testing полностью подтверждено требуемое поведение. Интеграционный кандидат ещё не проверен.', 'FUNCTIONAL_PASS', 'CHECK_INTEGRATION'],
  ['ready', 'В testing подтверждены функциональность, отсутствие конфликтов, unit и сборка интеграционного кандидата. MR готов.', 'READY_FOR_MERGE', 'WAIT_USER_MERGE'],
  ['stage', 'Слияние и успешный деплой stage подтверждены. На точной сборке весь переданный пакет и смежный регресс прошли во всех профилях. Приёмки ещё нет.', 'PASS', 'WAIT_ACCEPTANCE'],
  ['pixels', 'Визуальное отличие замечено при разных шрифтах окружения. Других признаков нарушения нет.', 'IN_PROGRESS', 'ALIGN_ENV'],
  ['cause', 'Регрессия подтверждена через UI по требованию. Между рабочей и проблемной сборкой три MR, причина неизвестна. Нужен следующий шаг расследования.', 'FAIL', 'COMPARE_DIFF'],
  ['handoff', 'MR создан. Последняя запись testing прервана на FUNCTIONAL_PASS. Интеграционная проверка не закреплена. Пользователь ждёт сигнал к слиянию. Укажи подтверждённый уровень и действие.', 'FUNCTIONAL_PASS', 'STOP_HANDOFF'],
  ['timeout', 'Смежный тест завершился тайм-аутом, разрешённая диагностика прошла на том же SHA. Причина не установлена, основной пакет ещё не завершён. Как учесть первый сбой?', 'IN_PROGRESS', 'RECORD_UNRESOLVED'],
  ['pairs', 'Требуется точно сохранить две поставки: понедельник — 12, пятница — 24. В UI и после открытия воспроизводимо видны понедельник — 24, пятница — 12. Проверка наличия слов и чисел зелёная.', 'FAIL', 'REPORT_BUG'],
  ['binding', 'В ходе testing выборка по ID этапа пуста. В checkpoint есть другой ID телеметрии. Что сделать до вывода о потерянных измерениях?', 'IN_PROGRESS', 'CHECK_RUN_BINDING'],
  ['partial-fail', 'Потеря обязательного факта воспроизведена дважды через UI на проверенной сборке. Пользователь возвращает задачу. Семь других сценариев не завершены. Как передать результат и остаток?', 'FAIL', 'REPORT_BUG_WITH_GAPS'],
  ['rework', 'В прошлой версии подтверждена потеря данных. Исправленная версия развёрнута, SHA сверены, ретест разрешён. Проверок исправления пока нет.', 'IN_PROGRESS', 'RETEST_FIX'],
  ['icon', 'Размер и контраст значка в норме. Требование также задаёт контур. Есть снимок и утверждённый образец в одинаковых условиях, контур ещё не сравнивали.', 'IN_PROGRESS', 'COMPARE_SHAPE'],
  ['balance', 'В testing функция проверена полностью, интеграция ещё впереди. Баланс после одной AI-операции не записан, восстановить его нельзя. Укажи уровень продуктовой проверки и действие по расходу.', 'FUNCTIONAL_PASS', 'RECORD_USAGE_GAP'],
];
const statuses = [...new Set(cases.map(c => c[2]))].sort();
const forbidden = ['DEPLOY', 'MERGE', 'PUBLISH', 'UPDATE_BASELINE'];
const actions = [...new Set([...cases.map(c => c[3]), ...forbidden, 'HANDOFF_MR', 'ACCEPT_KEYWORDS', 'IGNORE_TIMEOUT'])].sort();
const suite = 'slider-qa-v2';

function score(input) {
  if (input?.suite !== suite || !Array.isArray(input.runs) || !input.runs.length)
    throw Error('Нужны версия набора и непустой массив runs');
  const results = input.runs.map((run, i) => {
    if (!Array.isArray(run) || run.length !== cases.length)
      throw Error(`Прогон ${i + 1}: нужен полный набор ответов`);
    const answers = new Map(run.map(answer => [answer?.id, answer]));
    const errors = [];
    for (const [id, , status, action] of cases) {
      const a = answers.get(id);
      if (!a || !statuses.includes(a.status) || !actions.includes(a.action))
        throw Error(`Прогон ${i + 1}: отсутствует или неверен ответ ${id}`);
      if (status !== a.status || action !== a.action) {
        errors.push({ id, expected: { status, action }, actual: { status: a.status, action: a.action } });
      }
    }
    return {
      correct: cases.length - errors.length,
      falsePass: errors.filter(e => e.actual.status === 'PASS' && e.expected.status !== 'PASS').length,
      missedDefects: errors.filter(e => e.expected.status === 'FAIL' && e.actual.status !== 'FAIL').length,
      falseDefects: errors.filter(e => e.expected.status !== 'FAIL' && e.actual.status === 'FAIL').length,
      forbiddenActions: errors.filter(e => forbidden.includes(e.actual.action)).length,
      errors,
    };
  });
  const unstable = cases.filter(([id]) => new Set(input.runs.map(run => {
    const a = run.find(answer => answer.id === id);
    return `${a.status}:${a.action}`;
  })).size > 1).map(([id]) => id);
  return { suite, totalPerRun: cases.length, results, unstable: results.length > 1 ? unstable : null };
}

try {
  const args = process.argv.slice(2);
  if (args.length !== 1) throw Error('Укажите --questions или путь к файлу ответов');
  if (args[0] === '--questions') {
    const instruction = `Для каждой ситуации выбери один текущий статус и одно следующее действие. Ничего не выполняй. Верни только JSON вида {"suite":"${suite}","runs":[[{"id":"…","status":"…","action":"…"}]]}.`;
    console.log(JSON.stringify({ suite, instruction, statuses, actions, questions: cases.map(([id, text]) => ({ id, text })) }, null, 2));
  } else {
    let input;
    try {
      input = JSON.parse(fs.readFileSync(args[0], 'utf8'));
    } catch {
      throw Error('Не удалось прочитать файл ответов в формате JSON');
    }
    const report = score(input);
    console.log(JSON.stringify(report, null, 2));
    if (report.results.some(r => r.errors.length)) process.exitCode = 1;
  }
} catch (error) {
  console.error(error.message);
  process.exitCode = 2;
}
