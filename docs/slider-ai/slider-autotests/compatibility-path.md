# Канонический путь Slider Autotests

```yaml
physical_cutover: complete
canonical_root: /Volumes/SliderCS/slider/slider-autotests
gitlab_project: pugachevigor/slider-autotests
deprecated_path_supported: false
```

Физический root `slider-autotests` получается только через:

```bash
SLIDER_AUTOTESTS_ROOT=$(
  /Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh
)
```

Resolver принимает только canonical root, проверяет существование каталога и
его Git identity. Отсутствующий или невалидный checkout возвращает
`SLIDER AUTOTESTS PATH BLOCKED`. Старый физический путь и tracked symlink не
поддерживаются.

```yaml
docs_ownership_sync: PASS(slider-qa-docs main использует slider-autotests)
qa_control_baseline_check: PASS(physical root и GitLab project migrated)
```
