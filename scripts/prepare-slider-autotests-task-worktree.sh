#!/bin/sh
# Совместимость с сохранёнными командами. Новые деревья не создаются.
exec "$(dirname -- "$0")/prepare-slider-autotests-task-branch.sh" "$@"
