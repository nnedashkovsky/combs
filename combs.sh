#!/bin/sh
# Combining marks for a static TTF.
#   ./combs.sh                         rebuild the page (combs-alt.html) and open it
#   ./combs.sh analyze Font.ttf        what can be added
#   ./combs.sh batch <файлы/папки> --out <папка> [--preset as_is] [--jobs N]   много шрифтов + отчёт
#   ./combs.sh test [--update]          регрессионные тесты
#   ./combs.sh stress Font.ttf          русские ударения: 20 гласных с U+0301, что есть и что сделает сборка
#   ./combs.sh build Font.ttf [--preset ru_stress|minimum|europe|vietnamese|as_is|all] [--marks 0301,0308] [--kern-through-marks]
cd "$(dirname "$0")"
if [ $# -eq 0 ]; then python3 build_page.py && open combs-alt.html; exit; fi
if [ "$1" = "test" ]; then shift; python3 tests/regress.py "$@" && python3 tests/test_ru_stress.py && python3 tests/test_dotless.py && python3 tests/test_alternates.py && python3 tests/test_gaps.py && python3 tests/test_centers.py && python3 tests/test_axis.py && python3 tests/test_odd.py && python3 tests/test_shapes.py && exec python3 tests/test_ufo.py; exit 1; fi
exec python3 combs_cli.py "$@"
