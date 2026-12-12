# Эталонные шрифты для тестов

`GolosText-Regular.ttf`, `GolosText-Bold.ttf` — Golos Text, © 2019 ParaType Ltd., SIL Open Font License 1.1 (https://scripts.sil.org/OFL). Лежат здесь как есть, без изменений, только для тестов.

Производные от них, тоже под OFL 1.1, только для тестов (не версии Golos для работы):
- `GolosText-Regular.woff`, `.woff2` — тот же Regular, упакованный в WOFF/WOFF2;
- `GolosText-Regular.otf` — Regular с контурами CFF вместо glyf (`tests/make_otf_fixture.py`);
- `GolosText-VF-test.ttf` — вариативный wght 400–700, склеенный varLib из Regular и Bold (`tests/make_vf_fixture.py`); часть знаков без вариаций.

Остальные эталоны из `fixtures.json` (системные шрифты macOS и шрифты с лицензией EULA) в папку не копируются: тест берёт их по пути и пропускает, если файла на машине нет.
