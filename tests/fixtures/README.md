# Эталонные шрифты для тестов

`GolosText-Regular.ttf`, `GolosText-Bold.ttf` — Golos Text, © 2019 ParaType Ltd., SIL Open Font License 1.1 (https://scripts.sil.org/OFL). Лежат здесь как есть, без изменений, только для тестов.

Производные от них, тоже под OFL 1.1, только для тестов (не версии Golos для работы):
- `GolosText-Regular.woff`, `.woff2` — тот же Regular, упакованный в WOFF/WOFF2;
- `GolosText-Regular.otf` — Regular с контурами CFF вместо glyf (`tests/make_otf_fixture.py`);
- `GolosText-VF-test.ttf` — вариативный wght 400–700, склеенный varLib из Regular и Bold (`tests/make_vf_fixture.py`); часть знаков без вариаций.

`PT_Sans-Web-Regular.ttf` — PT Sans, © 2010 ParaType Ltd., SIL Open Font License 1.1, зарезервированные имена «PT Sans» и «ParaType» (`PT_Sans-OFL.txt`), веб-версия из google/fonts (`ofl/ptsans`), без изменений, только для тестов. Образец кодировки русского ударения: U+0301 без крепления, своя заглавная форма uniF401.

Остальные эталоны из `fixtures.json` (системные шрифты macOS и шрифты с лицензией EULA) в папку не копируются: тест берёт их по пути и пропускает, если файла на машине нет.
