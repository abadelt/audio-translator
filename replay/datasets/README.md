# Real test sets (PROJ-6)

Only links, source and license notes live here: **no recording is checked in.** The prepare
commands download into `data/datasets/` (`$AT_DATA_DIR/datasets`, or `--dir`), which is not in
git, and check that everything is complete.

```bash
uv run audio-translator replay prepare fleurs           # ~50 German sentences + English references
uv run audio-translator replay prepare euclid           # the Euclid talk + English interpreters (ffmpeg)
uv run audio-translator replay prepare fleurs --check   # only check what is there
```

## Short: FLEURS de→en (`fleurs-de-en`)

- Source: FLEURS, Google, <https://huggingface.co/datasets/google/fleurs>, test split of
  `de_de` (audio, transcripts) and `en_us` (English references of the same sentences, matched
  by id).
- Fixed revision `70bb2e84b976b7e960aa89f1c648e09c59f894dd`; the selection is the first 50
  German sentences in the order of the audio archive that have an English reference. Always
  the same sentences.
- The sentences are joined into one recording with 2 s pauses (`audio.wav`), with
  `transcript.txt`, `reference-en.txt`, `testset.yaml` and `manifest.json` (ids, positions,
  checksum).
- License: **CC BY 4.0** (FLEURS, Conneau et al. 2022). Name the source when results are
  shown.
- Run: `replay/mistral-fleurs.yaml` (segmentation 5 s), `mistral-fleurs-4s.yaml`,
  `mistral-fleurs-3s.yaml` (AK-43).

## Long: "Euclid – das neue Weltraumteleskop" (37C3) (`euclid-37c3`)

- Source: media.ccc.de, <https://media.ccc.de/v/37c3-12182-euclid_das_neue_weltraumteleskop>
  (event API `https://api.media.ccc.de/public/events/a9f690f3-e01a-4644-aa15-4276da6879ff`):
  the German audio track (`mp3`, language `deu`) and the English track of the congress
  interpreters (`mp3-translated`, language `eng`).
- Converted to WAV 16 kHz mono (`audio-de.wav`, `interpreters-en.wav`) with ffmpeg; the
  downloaded files stay in `raw/`. `manifest.json` holds the links and checksums.
- There is no reference text: the run measures Lag, costs and response times; the interpreter
  track is for listening and comparing.
- License: the recordings of media.ccc.de are published by the CCC under the license named on
  the talk page (usually CC BY 4.0); use them for internal tests only and do not redistribute
  them or the results' audio.
- Run: `replay/mistral-euclid.yaml`.
