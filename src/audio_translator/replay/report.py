"""Markdown report of a replay run (German, readable without tools, AK-28)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from audio_translator.replay.evaluate import find_scope, get_path
from audio_translator.replay.stats import CUT_REASONS, LENGTH_BANDS

DASH = "\u2013"
STATUS_TEXT = {
    "passed": "✅ bestanden",
    "failed": "❌ nicht bestanden",
    "incomplete": "⚠️ unvollständig",
}
CUT_REASON_TEXT = {
    "punctuation": "Satzzeichen",
    "pause": "Pause",
    "max_length": "Zwangsschnitt",
    "end_of_input": "Eingangsende",
}
BAND_TEXT = {
    "<1.5": "unter 1,5 s",
    "1.5-3": "1,5 bis unter 3 s",
    "3-5": "3 bis unter 5 s",
    ">=5": "ab 5 s",
}
REC_STATUS_TEXT = {
    "ok": "fertig",
    "failed": "❌ fehlgeschlagen",
    "interrupted": "⚠️ abgebrochen (nicht ausgewertet)",
    "skipped": "⚠️ nicht gelaufen",
}


def fmt(value: float | int | None, unit: str = "", digits: int = 3) -> str:
    """German number: decimal comma, trailing zeros dropped (10,5 · 19,05 · 20)."""
    if value is None:
        return DASH
    text = f"{value:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    text = text.replace(".", ",")
    return f"{text} {unit}".rstrip() if unit else text


def fmt_diff(value: Any, base: Any, digits: int = 3) -> str:
    if not isinstance(value, int | float) or not isinstance(base, int | float):
        if value is None and base is None:
            return ""
        return " (Δ neu)" if base is None else f" (Δ {DASH})"
    d = round(value - base, digits)
    if abs(d) < 10**-digits / 2:
        return " (Δ ±0)"
    return f" (Δ {'+' if d > 0 else ''}{fmt(d, digits=digits)})"


def fmt_duration(seconds: float) -> str:
    s = round(seconds)
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    if h:
        return f"{h} h {m:02d} min {sec:02d} s"
    if m:
        return f"{m} min {sec:02d} s"
    return f"{fmt(seconds, 's', 1)}"


class _Cells:
    """Formats numbers of one scope, with the difference to the baseline if compared."""

    def __init__(self, block: dict[str, Any] | None, base: dict[str, Any] | None) -> None:
        self.block = block
        self.base = base

    def __call__(self, path: Sequence[str], unit: str = "", digits: int = 3) -> str:
        value = get_path(self.block, path)
        text = fmt(value, unit, digits)
        if self.base is not None:
            base = get_path(self.base, path)
            if base is None and self.base and "passthrough" in path:
                base = 0  # baseline from before Passthrough existed
            text += fmt_diff(value, base, digits)
        return text


class ReportWriter:
    def __init__(self, results: dict[str, Any], baseline: dict[str, Any] | None) -> None:
        self.r = results
        compared = results.get("baseline", {}).get("compared")
        self.baseline = baseline if compared else None
        self.lines: list[str] = []

    def cells(self, kind: str, key: str) -> _Cells:
        block = find_scope(self.r, kind, key)
        base = find_scope(self.baseline, kind, key) if self.baseline is not None else None
        if self.baseline is not None and base is None:
            base = {}
        return _Cells(block, base)

    def add(self, *lines: str) -> None:
        self.lines.extend(lines)

    def table(self, header: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
        self.add("| " + " | ".join(header) + " |")
        self.add("|" + "|".join("---" for _ in header) + "|")
        for row in rows:
            self.add("| " + " | ".join(row) + " |")
        self.add("")

    def scopes(self) -> list[tuple[str, str, str]]:
        """(kind, key, title) in report order: per Language Channel, its recordings, total."""
        out: list[tuple[str, str, str]] = []
        for lang in self.r["channels"]:
            out.append(("channel", lang, f"**Language Channel {lang}**"))
            for rec in self.r["recordings"]:
                if rec["channel"] == lang and rec.get("overview") is not None:
                    out.append(("recording", rec["label"], f"↳ {rec['label']}"))
        out.append(("total", "", "**gesamt**"))
        return out

    # --- sections -----------------------------------------------------------------------

    def header(self) -> None:
        r = self.r
        status = STATUS_TEXT[r["status"]]
        clock = "beschleunigt" if r["clock"] == "accelerated" else "Echtzeit"
        if r.get("realtime_reason"):
            clock += f" ({r['realtime_reason']})"
        base = r["baseline"]
        if base["compared"]:
            base_text = f"{base['path']} (Lauf vom {base.get('started_at') or '?'})"
        else:
            base_text = f"{base['path'] or DASH}: {base['note']}"
        comet = r["comet"]
        self.add(f"# Replay-Report: {r['name']}", "")
        self.table(
            ["", ""],
            [
                ["Gesamtergebnis", f"**{status}**"],
                [
                    "Testsatz",
                    f"{r['testset']['name']} ({r['testset']['recordings']} Aufnahmen, "
                    f"Fingerabdruck `{r['testset']['fingerprint']}`)",
                ],
                [
                    "Engine-Config",
                    f"{r['engine_config']['path']} "
                    f"(Fingerabdruck `{r['engine_config']['fingerprint']}`)",
                ],
                ["Zeitpunkt", r["started_at"]],
                ["Laufzeit", f"{fmt_duration(r['duration_s'])} ({clock})"],
                ["Audio im Testsatz", fmt_duration(r["audio_total_s"])],
                ["Speicher (Spitzenwert)", fmt(r["peak_memory_mb"], "MB", 0)],
                ["Baseline", base_text],
                ["COMET", f"an ({comet['model']})" if comet["enabled"] else "aus"],
            ],
        )
        notes: list[str] = []
        if r["status"] == "incomplete":
            notes.append(
                "⚠️ **Unvollständig:** Der Lauf wurde abgebrochen. Ausgewertet sind nur die bis "
                "dahin fertigen Aufnahmen. Dieser Lauf gilt nicht als bestanden und kann nicht "
                "zur Baseline werden."
            )
        if base.get("mismatch"):
            notes.append(f"⚠️ **Achtung:** {base['note']}.")
        for warning in r.get("warnings", []):
            notes.append(f"⚠️ {warning}")
        for note in notes:
            self.add(f"> {note}", ">")
        if notes:
            self.lines.pop()
            self.add("")
        if self.baseline is not None:
            self.add("_Werte in Klammern: Unterschied zur Baseline (Δ)._", "")

    def checks(self) -> None:
        c = self.r["checks"]
        self.add("## Prüfungen", "")
        if c["limit_failures"]:
            self.add("**Verfehlte Grenzen:**", "")
            self.table(
                ["Ebene", "Kennzahl", "Soll", "Ist"],
                [
                    [
                        f["scope"],
                        f["metric"],
                        f"{'≤' if f['op'] == '<=' else '≥'} {fmt(f['limit'])}",
                        fmt(f["actual"]),
                    ]
                    for f in c["limit_failures"]
                ],
            )
        else:
            limits = {k: v for k, v in self.r["limits"].items() if v is not None}
            limits.pop("memory_growth_max_pct", None)
            text = ", ".join(f"{k} {fmt(v)}" for k, v in limits.items()) or "keine gesetzt"
            self.add(f"- Grenzen: ✅ eingehalten ({text})")
        if self.r["baseline"]["compared"]:
            if c["regressions"]:
                self.add("", "**Verschlechterungen gegenüber der Baseline:**", "")
                self.table(
                    ["Ebene", "Kennzahl", "Baseline", "Ist", "Toleranz"],
                    [
                        [
                            g["scope"],
                            g["metric"],
                            fmt(g["baseline"]),
                            fmt(g["actual"]),
                            fmt(g["tolerance"]),
                        ]
                        for g in c["regressions"]
                    ],
                )
            else:
                self.add("- Baseline: ✅ keine Verschlechterung über die Toleranz")
        else:
            self.add(f"- Baseline: kein Vergleich ({self.r['baseline']['note']})")
        if c["failed_recordings"]:
            for f in c["failed_recordings"]:
                self.add(f"- ❌ Aufnahme {f['label']} fehlgeschlagen: {f['error']}")
        mem = [
            rec
            for rec in self.r["recordings"]
            if rec.get("memory", {}).get("status") in ("ok", "exceeded")
        ]
        for rec in mem:
            m = rec["memory"]
            mark = "❌ wachsender Speicher" if m["status"] == "exceeded" else "✅"
            self.add(
                f"- Speicher {rec['label']}: {mark} (letztes Drittel {fmt(m['last_third_mb'])} MB "
                f"gegenüber erstem Drittel {fmt(m['first_third_mb'])} MB nach Minute 10: "
                f"{'+' if m['growth_pct'] >= 0 else ''}{fmt(m['growth_pct'])} %, "
                f"Schwelle {fmt(m['limit_pct'])} %)"
            )
        if not mem:
            self.add("- Speicherwachstum: nicht gemessen (keine Aufnahme ab 13 Minuten Redezeit)")
        self.add("")

    def target(self) -> None:
        t = self.r["target"]
        self.add(
            f"## Lag-Ziel (startbasiert: Median ≤ {fmt(t['median_s'])} s, "
            f"p95 ≤ {fmt(t['p95_s'])} s)",
            "",
            "_Wird immer angezeigt; eine harte Grenze ist es nur, wenn es unter `limits` steht._",
            "",
        )
        rows = []
        text = {"reached": "✅ erreicht", "missed": "❌ verfehlt", "no_segments": "keine Segmente"}
        for kind, key, title in self.scopes():
            block = find_scope(self.r, kind, key)
            cells = self.cells(kind, key)
            assert block is not None
            rows.append(
                [
                    title,
                    cells(("overview", "lag_start", "median"), "s"),
                    cells(("overview", "lag_start", "p95"), "s"),
                    text[block["target"]],
                ]
            )
        self.table(["Ebene", "Median", "p95", "Ziel"], rows)

    def overview(self) -> None:
        self.add("## Lag-Übersicht", "")
        rows = []
        for kind, key, title in self.scopes():
            block = find_scope(self.r, kind, key)
            assert block is not None
            c = self.cells(kind, key)
            if block["overview"]["lag_start"] is None:
                empty = (
                    "keine Segmente"
                    if block["overview"]["segments"] == 0
                    else "keine gesprochenen Segmente"
                )
                lag = [empty, "", "", "", "", ""]
            else:
                lag = [
                    c(("overview", "lag_start", "median")),
                    c(("overview", "lag_start", "p95")),
                    c(("overview", "lag_start", "max")),
                    c(("overview", "lag_end", "median")),
                    c(("overview", "lag_end", "p95")),
                    c(("overview", "lag_end", "max")),
                ]
            rows.append(
                [
                    title,
                    c(("overview", "segments")),
                    c(("overview", "ok")),
                    c(("overview", "failed")),
                    c(("overview", "failed_pct"), "%", 1),
                    c(("overview", "passthrough")),
                    *lag,
                ]
            )
        self.table(
            [
                "Ebene",
                "Segmente",
                "ok",
                "failed",
                "Anteil failed",
                "passthrough",
                "Start Median (s)",
                "Start p95 (s)",
                "Start Max (s)",
                "Ende Median (s)",
                "Ende p95 (s)",
                "Ende Max (s)",
            ],
            rows,
        )
        others = [r for r in self.r["recordings"] if r.get("overview") is None]
        empties = [r for r in self.r["recordings"] if r.get("empty")]
        for rec in empties:
            self.add(f"- {rec['label']}: keine Segmente (nur Stille), zählt nicht in den Lag")
        for rec in others:
            reason = f": {rec['error']}" if rec.get("error") else ""
            self.add(f"- {rec['label']}: {REC_STATUS_TEXT[rec['status']]}{reason}")
        if empties or others:
            self.add("")

    def passthrough(self) -> None:
        self.add("## Passthrough", "")
        self.add(
            "_Zeiträume, in denen das Original statt der Übersetzung lief. Ihre Segmente zählen "
            "weder als `failed` noch in den Lag; das auslösende Segment zählt als `failed`._",
            "",
        )
        base_total = find_scope(self.baseline, "total", "") if self.baseline is not None else None
        if not self.r["total"]["passthrough"]["periods"] and not get_path(
            base_total, ("passthrough", "periods")
        ):
            self.add("Kein Passthrough.", "")
            return
        rows = []
        for kind, key, title in self.scopes():
            c = self.cells(kind, key)
            rows.append(
                [
                    title,
                    c(("overview", "passthrough")),
                    c(("passthrough", "periods")),
                    c(("passthrough", "total_s"), "s", 1),
                    c(("passthrough", "share_pct"), "%", 1),
                ]
            )
        self.table(["Ebene", "Segmente", "Zeiträume", "Gesamtdauer", "Anteil der Zeit"], rows)
        periods = [
            [
                rec["label"],
                fmt(p["start_s"], digits=1),
                fmt(p["end_s"], digits=1),
                fmt(p["duration_s"], digits=1),
                "; ".join(
                    f"{r['stage']}: {r['reason']}".replace("|", "\\|")
                    for r in (p, *p["more_reasons"])
                ),
            ]
            for rec in self.r["recordings"]
            for p in rec.get("passthrough_periods", [])
        ]
        if periods:
            self.table(["Aufnahme", "Beginn (s)", "Ende (s)", "Dauer (s)", "Grund"], periods)

    def quality(self) -> None:
        self.add("## Qualität", "")
        self.add(
            "_BLEU und chrF auf Dokumentebene (unabhängig von der Segmentierung); "
            "COMET mit Referenz-Transkript als Quelltext._",
            "",
        )
        rows = []
        for kind, key, title in self.scopes():
            block = find_scope(self.r, kind, key)
            assert block is not None
            q = block["quality"]
            c = self.cells(kind, key)
            if not q["has_reference"]:
                bleu = chrf = "keine Referenz"
            else:
                bleu = c(("quality", "bleu"), digits=2)
                chrf = c(("quality", "chrf"), digits=2)
            status = q.get("comet_status")
            if status == "measured":
                comet = c(("quality", "comet"), digits=4)
            elif status == "no_reference":
                comet = "keine Referenz"
            else:
                comet = "nicht gemessen"
            rows.append([title, bleu, chrf, comet])
        self.table(["Ebene", "BLEU", "chrF", "COMET"], rows)

    def breakdowns(self) -> None:
        self.add("## Lag nach Schnittgrund (startbasiert)", "")
        groups = [(k, key, t) for k, key, t in self.scopes() if k != "recording"]
        for kind, key, title in groups:
            c = self.cells(kind, key)
            self.add(title, "")
            self.table(
                ["Schnittgrund", "Segmente", "Median (s)", "p95 (s)"],
                [
                    [
                        CUT_REASON_TEXT[reason],
                        c(("by_cut_reason", reason, "segments")),
                        c(("by_cut_reason", reason, "lag_start", "median")),
                        c(("by_cut_reason", reason, "lag_start", "p95")),
                    ]
                    for reason in CUT_REASONS
                ],
            )
        self.add("## Lag nach Segmentlänge (startbasiert)", "")
        self.add("_Segmentlänge = Ende minus Start beim Speaker._", "")
        for kind, key, title in groups:
            c = self.cells(kind, key)
            self.add(title, "")
            self.table(
                ["Länge", "Segmente", "Anteil", "Median (s)", "p95 (s)"],
                [
                    [
                        BAND_TEXT[band],
                        c(("by_length", band, "segments")),
                        c(("by_length", band, "share_pct"), "%", 1),
                        c(("by_length", band, "lag_start", "median")),
                        c(("by_length", band, "lag_start", "p95")),
                    ]
                    for band, _lo, _hi in LENGTH_BANDS
                ],
            )

    def minutes(self) -> None:
        self.add("## Lag pro Minute Redezeit (startbasiert)", "")
        self.add(
            "_Segmente nach der Minute, in der sie beim Speaker beginnen; "
            '„leer" = keine gesprochenen Segmente in dieser Minute._',
            "",
        )
        for rec in self.r["recordings"]:
            if rec.get("per_minute") is None:
                continue
            base_rec = None
            if self.baseline is not None:
                base_rec = find_scope(self.baseline, "recording", rec["label"]) or {}
            base_minutes = {m["minute"]: m for m in (base_rec or {}).get("per_minute", []) or []}
            has_sections = any(m.get("section") for m in rec["per_minute"])
            self.add(f"**{rec['label']}** ({rec['source_language']}→{rec['channel']})", "")
            rows = []
            for m in rec["per_minute"]:
                c = _Cells(m, base_minutes.get(m["minute"], {}) if base_rec is not None else None)
                if m["lag_start"] is None:
                    median = maximum = "leer"
                else:
                    median = c(("lag_start", "median"))
                    maximum = c(("lag_start", "max"))
                row = [str(m["minute"]), c(("segments",)), median, maximum, c(("forced_cuts",))]
                if has_sections:
                    row.append(m.get("section") or "")
                rows.append(row)
            header = ["Minute", "Segmente", "Median (s)", "Max (s)", "Zwangsschnitte"]
            if has_sections:
                header.append("Abschnitt")
            self.table(header, rows)

    def recordings(self) -> None:
        self.add("## Aufnahmen und Records", "")
        self.add(
            "_Jede Zahl lässt sich in den Session-Records (lag.csv) bis zum Segment "
            "zurückverfolgen._",
            "",
        )
        rows = []
        for rec in self.r["recordings"]:
            status = REC_STATUS_TEXT[rec["status"]]
            if rec.get("error"):
                status += f": {rec['error']}"
            rows.append(
                [
                    rec["label"],
                    f"{rec['source_language']}→{rec['channel']}",
                    fmt_duration(rec["audio_s"]),
                    status,
                    f"`{rec['records']}`" if rec.get("records") else DASH,
                ]
            )
        self.table(["Aufnahme", "Richtung", "Audio", "Status", "Records"], rows)

    def cloud(self) -> None:
        """PROJ-6, AK-37: estimated costs and response times per stage."""
        c = self.r.get("cloud")
        if not c:
            return
        self.add("## Kosten und Antwortzeiten (Cloud-Engines)", "")
        estimate = c.get("estimate_eur") or {}
        stages = sorted(set(c.get("stages_eur", {})) | set(c.get("stage_times", {})))
        rows = []
        for stage in stages:
            t = c.get("stage_times", {}).get(stage) or {}
            rows.append(
                [
                    stage,
                    fmt(c.get("stages_eur", {}).get(stage), "€", 4),
                    fmt((estimate.get("stages_eur") or {}).get(stage), "€", 4),
                    fmt(t.get("median_s"), "s"),
                    fmt(t.get("p95_s"), "s"),
                    fmt(t.get("count")),
                ]
            )
        rows.append(
            [
                "**gesamt**",
                fmt(c.get("total_eur"), "€", 4),
                fmt(estimate.get("total_eur"), "€", 4),
                "",
                "",
                "",
            ]
        )
        self.table(
            [
                "Stufe",
                "Kosten (geschätzt)",
                "Vorab-Schätzung",
                "Antwort Median",
                "Antwort p95",
                "Anzahl",
            ],
            rows,
        )
        self.add(
            "",
            "_Antwortzeit: Erkennung vom Wortende bis zum Eingang des Worts, Übersetzung die "
            "ganze Anfrage, Sprachsynthese bis zum ersten Ton. Kosten sind eine Schätzung, "
            "verbindlich ist die Rechnung von Mistral._",
            "",
        )
        per = [r for r in self.r["recordings"] if r.get("costs")]
        if len(per) > 1:
            self.table(
                ["Aufnahme", "Kosten (geschätzt)"],
                [[r["label"], fmt(r["costs"].get("total_eur"), "€", 4)] for r in per],
            )
            self.add("")

    def render(self) -> str:
        self.header()
        self.checks()
        self.target()
        self.overview()
        self.cloud()
        self.passthrough()
        self.quality()
        self.breakdowns()
        self.minutes()
        self.recordings()
        return "\n".join(self.lines).rstrip() + "\n"


def render_report(results: dict[str, Any], baseline: dict[str, Any] | None) -> str:
    return ReportWriter(results, baseline).render()
