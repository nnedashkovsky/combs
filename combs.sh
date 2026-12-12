#!/bin/sh
# Combining marks for a static TTF.
#   ./combs.sh                         rebuild the page (combs.html) and open it
#   ./combs.sh analyze Font.ttf        what can be added
#   ./combs.sh batch <файлы/папки> --out <папка> [--preset as_is] [--jobs N]   много шрифтов + отчёт
#   ./combs.sh test [--update]          регрессионные тесты
#   ./combs.sh build Font.ttf [--preset minimum|europe|vietnamese|as_is|all] [--marks 0301,0308] [--kern-through-marks]
cd "$(dirname "$0")"
if [ $# -eq 0 ]; then python3 build_page.py && open combs.html; exit; fi
if [ "$1" = "test" ]; then shift; exec python3 tests/regress.py "$@"; fi
exec python3 combs_cli.py "$@"
