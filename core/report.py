"""Batch report: combs-report.json (everything), .csv (one row per font), .html (to read)."""

import csv
import html
import json
import os

CSS = """
:root{--bg:#FAFAF7;--fg:#1B1D1C;--muted:#6B706D;--line:#E3E4DF;--card:#fff;--accent:#1F6F5C;--warn:#B8691A;--bad:#B23A3A}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#141615;--fg:#E8EAE7;--muted:#959B97;--line:#2A2E2C;--card:#1B1E1D;--accent:#4FBF9F;--warn:#E0A05A;--bad:#E07070}}
:root[data-theme=dark]{--bg:#141615;--fg:#E8EAE7;--muted:#959B97;--line:#2A2E2C;--card:#1B1E1D;--accent:#4FBF9F;--warn:#E0A05A;--bad:#E07070}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 "IBM Plex Sans",system-ui,sans-serif}
main{max-width:1200px;margin:0 auto;padding:36px 24px 80px}
h1{font:400 40px/1.1 "Instrument Serif",serif;margin:0 0 6px} h2{font:400 24px/1.2 "Instrument Serif",serif;margin:28px 0 8px}
.mono,td.m{font-family:"IBM Plex Mono",monospace;font-size:12.5px}.muted{color:var(--muted)}
.kpi{display:flex;gap:28px;margin:16px 0}.kpi b{font-size:26px;display:block;font-weight:500}
table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line);border-radius:10px}
th,td{text-align:left;padding:6px 10px;border-top:1px solid var(--line);vertical-align:top}th{font-weight:500;color:var(--muted);border-top:0}
.ok{color:var(--accent)}.skipped{color:var(--muted)}.failed{color:var(--bad);font-weight:600}.warn{color:var(--warn)}
#f{margin:10px 0;padding:6px 10px;width:320px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg)}
"""


def write(out_dir, meta, rows, fam):
    base = os.path.join(out_dir, "combs-report")
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump({"meta": meta, "fonts": rows, "family": fam}, fh, ensure_ascii=False, indent=1)
    with open(base + ".csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "status", "reason", "family", "style", "added", "variants", "anchors_measured",
                    "anchors_estimated", "notes", "sha256_in", "sha256_out", "seconds"])
        for r in rows:
            w.writerow([r["file"], r["status"], r["reason"], r["family"], r["style"], " ".join(r["added"]),
                        " ".join(r["variants"]), r["exact"], r["estimated"], " | ".join(r["notes"]),
                        r["sha_in"], r["sha_out"], r["seconds"]])
    e = html.escape
    c = meta["counts"]
    fam_rows = "".join("<tr><td>%s</td><td class=m>%s</td><td>%s</td><td class=warn>%s</td><td class=muted>%d из %d — иначе</td></tr>"
                       % (e(f["family"]), e(f["file"]), e(f["style"]), e(f["diff"]), f["majority"], f["total"]) for f in fam)
    font_rows = "".join(
        "<tr><td class=m>%s</td><td class=%s>%s</td><td>%s<br><span class=muted>%s</span></td><td class=m>%s</td>"
        "<td class=m>%s</td><td class=m>%d / %d</td><td class=muted>%s</td><td class=m>%.1f с</td></tr>"
        % (e(r["file"]), r["status"], {"ok": "готово", "skipped": "пропущен", "failed": "ошибка"}[r["status"]],
           e(r["family"]), e(r["style"]), e(r["reason"]) or " ".join(r["added"]), " ".join("." + v for v in r["variants"]),
           r["exact"], r["estimated"], e(" · ".join(r["notes"]))[:400], r["seconds"]) for r in rows)
    doc = """<!DOCTYPE html><html lang=ru><head><meta charset=utf-8><title>Комб-акценты — отчёт</title>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono&family=IBM+Plex+Sans:wght@400;500;600&family=Instrument+Serif&display=swap" rel=stylesheet>
<style>%s</style></head><body><main>
<h1>Комб-акценты: отчёт</h1>
<div class="muted mono">combs %s · fontTools %s · пресет %s%s · %s · %d потоков · %.0f с</div>
<div class=kpi><div><b class=ok>%d</b>готово</div><div><b>%d</b>пропущено</div><div><b class=failed>%d</b>ошибок</div><div><b class=warn>%d</b>расхождений в семействах</div></div>
<p class=muted>Шрифт с ошибкой или не прошедший сверку с исходником в папку результата не записан. Хэши исходников и результатов — в combs-report.csv/json.</p>
%s
<h2>Шрифты</h2><input id=f placeholder="фильтр: имя файла, статус, семейство…">
<table id=t><tr><th>Файл</th><th>Статус</th><th>Семейство</th><th>Метки / причина</th><th>Варианты</th><th>Якоря изм. / оцен.</th><th>Заметки</th><th>Время</th></tr>%s</table>
</main><script>
document.getElementById('f').oninput=e=>{const q=e.target.value.toLowerCase();for(const tr of document.querySelectorAll('#t tr:not(:first-child)'))tr.style.display=tr.textContent.toLowerCase().includes(q)?'':'none'};
</script></body></html>""" % (
        CSS, e(meta["version"]), e(meta["fonttools"]), e(meta["preset"]),
        (" + " + ",".join(meta["marks"])) if meta["marks"] else "", e(meta["date"]), meta["jobs"], meta["seconds"],
        c["ok"], c["skipped"], c["failed"], len(fam),
        ("<h2>Семейства: начертания, которые получили другой набор</h2><table><tr><th>Семейство</th><th>Файл</th><th>Начертание</th><th>Отличие от большинства</th><th></th></tr>%s</table>" % fam_rows) if fam else "",
        font_rows)
    with open(base + ".html", "w", encoding="utf-8") as fh:
        fh.write(doc)
