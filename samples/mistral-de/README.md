# Speech samples for the Mistral engines (PROJ-6)

| File | Content |
|---|---|
| `mistral-de/speech-de.wav` | three German sentences, synthetic voice (Mistral "Jonas"), 16 kHz mono, 12.3 s; the same audio as `tests/fixtures/mistral/speech-de.wav` |
| `mistral-de/script.yaml` | its words with times (evenly shared out per sentence) |
| `mistral-de/reference-transcript.txt`, `reference-en.txt` | the three sentences and their English reference (for replay runs) |
| `mistral-en/speech-en.wav` | "Good morning, and welcome." twice, synthetic voice (Mistral "Sky"), 6.4 s, made from `tests/fixtures/mistral/speech-stream.json` |
| `mistral-en/script.yaml` | its words with times |

No real person can be heard. The scripts are for the simulated Mistral service
(`audio-translator mistral-sim --script en=samples/mistral-en/script.yaml`); the real service
recognizes the audio itself.
