# Replay harness

Runs a test set of recordings one after another through the normal Session pipeline and
writes a Lag and quality report (PROJ-2). Paths inside a run config are relative to the file.

| File | What it is |
|---|---|
| `fake-short.yaml` | short fake test set: the PROJ-1 samples de→en and en→de; runs in every check (`tests/test_replay_fake_short.py`) |
| `fake-short.baseline.json` | its baseline |
| `long-talk.yaml` | generated 90-minute test talk in both directions; runs nightly (`.github/workflows/nightly-replay.yml`) |
| `long-talk.baseline.json` | its baseline |
| `long-talk/generator.yaml` | generator settings and seed of the long talk (the audio is never checked in) |
| `engines-fake.yaml`, `long-talk/engines.yaml` | engine configs with fake engines |
| `mistral-fleurs.yaml`, `mistral-fleurs-4s.yaml`, `mistral-fleurs-3s.yaml` | the FLEURS test set with the Mistral engines, segmentation at most 5 / 4 / 3 s (PROJ-6) |
| `mistral-euclid.yaml` | the Euclid talk (37C3) with the Mistral engines (PROJ-6) |
| `engines-mistral.yaml`, `engines-mistral-4s.yaml`, `engines-mistral-3s.yaml` | engine configs with Silero VAD and the Mistral engines |
| `datasets/README.md` | source, links and license of the real test sets (no recordings in git) |

```bash
uv run audio-translator replay run replay/fake-short.yaml            # run, report, exit code
uv run audio-translator replay baseline data/replay/<run>            # make that run the baseline
uv run audio-translator replay run replay/long-talk.yaml             # 90 min x 2, ~1 min
uv run audio-translator replay generate replay/long-talk/generator.yaml --direction de-en --out /tmp/talk
uv run audio-translator replay run <config> --comet                  # with COMET (see below)
```

Each run gets its own folder `<runs_dir>/<YYYYmmdd-HHMMSS>-<name>/` with `report.md`
(Markdown, German), `results.json` (all numbers, machine-readable) and
`recordings/<nr>-<name>/<session>/` with the full Session records (`lag.csv` etc.).

**Exit codes:** `0` passed · `1` not passed (limit missed, worse than the baseline, a recording
failed, growing memory) · `2` invalid run config (nothing started) · `3` error while writing · `5` cloud costs not confirmed or above the monthly cap (nothing started) ·
`130` incomplete (Ctrl+C). The first Ctrl+C stops the running recording, skips the rest and
writes report and results marked "unvollständig"; a second Ctrl+C aborts the Session at once.

## Runs with cloud engines (PROJ-6)

```bash
uv run audio-translator replay prepare fleurs                       # once: downloads the test set
MISTRAL_API_KEY=... uv run audio-translator replay run replay/mistral-fleurs.yaml
```

- Before it starts, the run shows the **estimated costs** (per stage), the expected run time
  and the **spending of this month** for replay runs on this machine, and asks `[j/N]`;
  `--yes` starts without asking (needed when not in a terminal).
- If spending so far plus the estimate would exceed the **monthly cap** (`monthly_cap_eur` in
  the run config, default 50 €, or `--monthly-cap`), the run does not start and names spending,
  estimate and cap (exit code `5`).
- Every recording adds its estimated costs to `~/.audio-translator/replay-spending.json`
  (`AT_REPLAY_SPENDING`) right away, so aborted runs count too; each month starts at 0.
- The report gets a section "Kosten und Antwortzeiten (Cloud-Engines)": estimated costs
  (total and per stage, next to the estimate before the run) and the response times of
  recognition, translation and speech synthesis (median, 95th percentile).
- Cloud runs always run in real time. Without a key: the simulated service
  ([`docs/mistral.md`](../docs/mistral.md)).

## Run config

| Field | Meaning |
|---|---|
| `name` | name of the run (folder name, report title) |
| `testset.name`, `testset.recordings` | the test set (or a path to a YAML file with these two fields) |
| `engine_config` | a Session config as in `config/` (segmentation, timeouts, engines, seed); input, languages, script and records are set per recording |
| `accelerated` | `true` (default): simulated clock when every engine is a fake engine; otherwise, or with `false`, real time (the expected run time is shown first) |
| `target.median_s`, `target.p95_s` | Lag target, start-based (default 3 s / 5 s); always shown, not a limit |
| `limits.lag_median_s`, `limits.lag_p95_s` | optional limits for the start-based Lag |
| `limits.failed_max_pct` | optional maximum share of `failed` Segments (percent) |
| `limits.passthrough_max_pct` | optional maximum share of the audio time in Passthrough (percent) |
| `limits.bleu_min`, `limits.chrf_min`, `limits.comet_min` | optional minimum quality |
| `limits.memory_growth_max_pct` | memory growth limit (default 25 %): average of the last third vs. the first third after minute 10 of speaking time (recordings from 13 minutes) |
| `tolerances.lag_s` | Lag median/p95 may be this much worse than the baseline (default 0.2 s) |
| `tolerances.bleu`, `tolerances.chrf` | may be this much lower (default 1 point) |
| `tolerances.comet` | may be this much lower (default 0.01) |
| `tolerances.failed_pct` | share of `failed` may be this much higher (default 1 percentage point) |
| `baseline` | baseline file (may not exist yet; `--baseline` overrides) |
| `comet` | `true` to measure COMET (default `false`; `--comet` / `--no-comet` override) |
| `monthly_cap_eur` | monthly cap for replay runs with cloud engines in € (default 50; `--monthly-cap`) |
| `runs_dir` | folder for runs (default `$AT_DATA_DIR/replay` or `./data/replay`; `--runs-dir`) |
| `generated_dir` | cache for generated talks (default `$AT_DATA_DIR/generated` or `./data/generated`) |

Limits are checked for every recording, every Language Channel and the total. The baseline
comparison shows the difference at every number and counts Lag median/p95 (start- and
end-based), share of `failed`, BLEU, chrF and COMET on these levels; it is skipped with a
warning when test set or engine config differ from the baseline's.

Segments of a Passthrough period (PROJ-3) have their own column and count neither as `failed`
nor in the Lag; the report also lists the periods with duration and reason. They are shown
with the difference to the baseline, but no tolerance applies to them; to fail a run on
Passthrough set `limits.passthrough_max_pct`. An outage of the recognition causes Passthrough
without any `failed` Segment, so `failed_max_pct` alone does not catch it.

### Recording

| Field | Meaning |
|---|---|
| `name` | shown in the report (with a running number, so a recording may appear twice) |
| `source_language`, `target_language` | direction (default: from the engine config) |
| `audio` | WAV file, or instead: |
| `generated` | generator settings of a generated talk (brings its own script and references) |
| `script` | script with word times for the fake recognition (required with it) |
| `references.transcript` | reference transcript (text, one sentence per line); COMET source text |
| `references.translations.<lang>` | reference translation for the Language Channel `<lang>` (same lines as the transcript for COMET) |
| `input_loss_after_s` | test aid: the input disappears after this many seconds, the Session ends with an error |

## Quality

BLEU and chrF (sacrebleu) are computed on document level: the whole spoken translation of a
recording against the whole reference, so the Segmentation of the pipeline does not change
the score. The total is the corpus over all recordings with a reference.

COMET (`Unbabel/wmt22-comet-da`) is optional and not part of the default installation:

```bash
uv sync --extra comet     # PyTorch + COMET, several GB; the model is downloaded on first use
uv run audio-translator replay run replay/fake-short.yaml --comet
```

The translation is aligned to the reference sentences for COMET; the source text is the
reference transcript. If the model cannot be loaded, the harness stops before the first
recording.
