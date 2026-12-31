---
kind: prompt
id: slider-qa-design
name: 'Slider QA Design: Test Designer'
description: 'Slider QA Design: Test Designer'
owner_skill: slider-qa-design-flow
flow_id: qa-design
---

# Slider QA Design: Test Designer

```text
/goal Используй $slider-qa-design-flow.

action: draft | revise | publish
task: <ровно одна задача: Bitrix ID или URL>
runtime_characterization: AUTO # только внутри отдельно разрешённого testing

# Только для revise:
feedback:
  - case_id: MAN-EDITOR-COMMENT-AI-INSTRUCTION-LENGTH-001
    comment: <замечание пользователя>

# Только для publish:
approval: APPROVE DESIGN <Bitrix ID>
```

Controller обеспечивает подготовку или пересмотр test design. Для каждого
`automation_candidate: true` подготовь сценарий и риски. Без разрешённого testing
не запускай probe и не выполняй QA_RUN_PREPARATION; передай кандидаты в testing.
При подтверждённом deploy и отдельном разрешении testing Controller выполняет
проверенный pytest probe через `$slider-runtime-characterization`. Actual анализируй по уже
выбранным methodology cards и coverage criteria; product acceptance сравнивай
только с expected result, имеющим доказанный provenance.
Полный lifecycle находится только в:

`publish` без анализа использует принятую revision.

```text
agents/slider-ai-qa/skills/slider-qa-design-flow/SKILL.md
```
