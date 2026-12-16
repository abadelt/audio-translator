# Session configs

Example Session configs (YAML). Paths inside a config are relative to the config file.

| File | What it does |
|---|---|
| `demo-de-en.yaml` | German sample audio (`samples/demo-de/`) → English, fake engines, offline |
| `demo-en-de.yaml` | English sample audio (`samples/demo-en/`) → German, fake engines, offline |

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
- `lag.csv`: one row per Segment: `segment, speaker_start_s, speaker_end_s, cut_reason, output_start_s, lag_start_s, lag_end_s, status, failed_stage, failed_reason` (seconds on the input time axis)
- `output-<language>.wav`: the Language Channel audio on the input time axis (16 kHz mono)
- `session.json`: Session facts and how it ended; `session.log`: structured log (JSON)
