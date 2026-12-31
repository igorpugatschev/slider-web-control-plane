---
kind: prompt
id: slider-qa-runtime-characterization
name: Slider QA Runtime Characterization
description: Slider QA Runtime Characterization
owner_skill: slider-runtime-characterization
flow_id: runtime-characterization
---

# Slider QA Runtime Characterization

```text
/goal Используй $slider-runtime-characterization.

task: <ровно одна задача: Bitrix ID или URL>
candidate_revision: <revision>
candidate_hash: <sha256>
environment: olddev
deployment_evidence: AUTO
```

Исследуй реализованное поведение и подготовь обязательные исполняемые pytest
probes для всех `automation_candidate: true`. Выбирай unit, component, API, UI
или E2E probe по `primary_layer`; для UI/E2E Playwright выполняет
пользовательские действия, CDP используется только как пассивный supporting
evidence. Product verdict не назначай.

Полный lifecycle находится только в:

```text
agents/slider-ai-qa/skills/slider-runtime-characterization/SKILL.md
```
