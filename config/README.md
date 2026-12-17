# Session configs

Example Session configs (YAML). Paths inside a config are relative to the config file.

| File | What it does |
|---|---|
| `demo-de-en.yaml` | German sample audio (`samples/demo-de/`) → English, fake engines, offline |
| `demo-en-de.yaml` | English sample audio (`samples/demo-en/`) → German, fake engines, offline |
| `demo-de-en-outage.yaml` | like `demo-de-en.yaml`, but the translation fails from second 8 to 16: Passthrough and return (PROJ-3) |

```bash
uv run audio-translator session --config config/demo-de-en.yaml          # real time
uv run audio-translator session --config config/demo-de-en.yaml --fast   # simulated clock
```

Ctrl+C stops the Session (a second Ctrl+C aborts at once). Exit codes: `0` finished or
stopped, `2` invalid config (nothing started, no records), `3` error during the Session
(e.g. audio device lost).

## Fields

| Field | Meaning |
|---|---|
| `session.source_language`, `session.target_language` | `de` or `en`, must differ |
| `session.seed` | seed for simulated jitter (same seed → same results) |
| `session.clock` | `realtime` (default) or `simulated` (same as `--fast`) |
| `input.type` | `file` (`path`), `device` (`device`: name, part of the name, index or `default`), `simulated_device` (`path`, optional `disconnect_after_s`) |
| `segmentation.pause_ms` | a pause this long ends a Segment (default 400) |
| `segmentation.max_segment_s` | forced cut at the next word boundary after this (default 5.0) |
| `segmentation.min_segment_s` | shorter pieces are merged with the following Segment (default 0.5) |
| `timeouts.stage_timeout_s` | **required**; a stage call that takes longer fails the Segment |
| `timeouts.channel_timeout_s` | translated speech of a Segment must be ready this long after its cut, otherwise it fails (default 6, > 0) |
| `passthrough.attenuation_db` | level of the original audio during Passthrough (default -12, ≤ 0) |
| `passthrough.recover_after` | successful Segments in a row that end Passthrough (default 2, ≥ 1) |
| `passthrough.simulated_triggers` | list of `{at_s, reason}`: Passthrough from outside at this Session time, without automatic return (stand-in for the budget cap of PROJ-6) |
| `engines.<stage>.engine` | engine per stage: `vad`, `recognition`, `translation`, `synthesis`, `channel`; a built-in name or `module:factory` |
| `output.speaker` | optional live output: `default`, device name/index or `simulated` |
| `records.dir` | folder for the records (default `$AT_DATA_DIR/sessions` or `./data/sessions`) |

Real audio devices need the optional extra: `uv sync --extra audio` (PortAudio).

## Built-in engines

| Stage | Engine | Options |
|---|---|---|
| `vad` | `fake` (default) | speech where the recognition script has words; `script` optional |
| `vad` | `energy` | `threshold_dbfs` (default -45) |
| `recognition` | `fake` | `script` (required): words with start, end, text |
| `translation` | `fake` | `wordlist` (required): word list, used in both directions |
| `synthesis` | `fake` | `chars_per_second` (default 14), `volume`: artificial tones |
| `channel` | `cascade` (default) | translation, then speech synthesis |
| `channel` | `fake` | no stages: speaks the recognized text as tones; `chars_per_second`, `volume` |

Every fake engine also takes these options to simulate problems:

| Option | Effect |
|---|---|
| `delay_ms` | extra delay of every call |
| `jitter_ms` | random extra delay per call, 0…`jitter_ms`, reproducible with the seed |
| `fail_every` | every n-th call fails |
| `fail_calls` | list of call numbers that fail |
| `fail_from_s`, `fail_until_s` | all calls in this Session time window fail |
| `hang`, `hang_calls` | every call / these calls never answer |
| `call_delays_ms` | extra delay for single calls, e.g. `{2: 1500}` |

For the fake recognition one call is one 20 ms audio frame; words that become final during a
failing call are lost, and `delay_ms`/`jitter_ms` delay each word.

## Records

Each Session gets its own folder `<records.dir>/<YYYYmmdd-HHMMSS>[-n]/`:

- `transcript.txt`, `translation.txt`: one line per Segment, in order
- `lag.csv`: one row per Segment: `segment, speaker_start_s, speaker_end_s, cut_reason, output_start_s, lag_start_s, lag_end_s, status, failed_stage, failed_reason` (seconds on the input time axis). `status` is `ok`, `failed` or `passthrough`; for `passthrough` the stage and reason are those of the failure that started the period
- `output-<language>.wav`: the Language Channel audio on the input time axis (16 kHz mono)
- `session.json`: Session facts and how it ended, incl. `passthrough_periods` (per Language Channel: start, end, stage, reason) and `passthrough_summary` (count and total duration); `session.log`: structured log (JSON)

## Passthrough (PROJ-3)

When a Segment fails (error, stage time limit or channel time limit) or the recognition fails,
the Language Channel switches to Passthrough as soon as that point is due for playback:
Segments before it are played completely, then a falling notice tone sounds and the
Speaker's original audio follows live, `attenuation_db` quieter. New Segments are still sent
to the engines but not played (`passthrough` in `lag.csv`). After `recover_after` successful
Segments in a row (cut after the start of Passthrough), the original ends, a rising notice
tone sounds and the last of them is played as translation. `translation.txt` holds a marker
line such as `[Passthrough 8.8–23.5 s: translation: ...]` before the Segments of the period.
A failing VAD does not cause Passthrough.
