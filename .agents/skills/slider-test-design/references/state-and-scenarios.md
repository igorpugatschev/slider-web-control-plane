# Состояния, переходы и сценарные модели

## Когда применять

Используй для Editor/Library lifecycle, upload/conversion, polling, offline,
retry, conflict, auth session, async jobs, recovery и cleanup.

## Построение модели

1. Назови наблюдаемые состояния, включая pending/error/recovery.
2. Для каждого состояния выпиши допустимые события.
3. Для каждого перехода укажи guard, action, next state и oracle.
4. Добавь запрещённые и идемпотентные переходы.
5. Добавь interruption points: до отправки, во время обработки, после commit до
   ответа.
6. Сверь модель с canonical state-machine catalog, source behavior map и
   runtime evidence; конфликт не разрешай догадкой.

| ID | From | Event/guard | To | Expected side effect | Oracle |
| --- | --- | --- | --- | --- | --- |
| T1 | | | | | |

## Критерии покрытия

Минимум:

- all states;
- all transitions;
- zero-switch pairs для критичных последовательностей;
- invalid transitions;
- retry/recovery/cleanup;
- persistence через reload или второй клиент, если состояние durable.

Каждый transition получает disposition:
`AUTOMATED|MANUAL|TESTABILITY_GAP|OUT_OF_SCOPE_WITH_REASON`.
Достаточность запрещена при `unclassified_transitions > 0`.

## Scenario graph

Один длинный happy path не заменяет transition coverage. Допускается объединять
переходы в один сценарий, но в `covers` перечисляй конкретные transition ID.
После первого дефекта продолжай классификацию независимых переходов.
