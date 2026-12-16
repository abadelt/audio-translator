---
status: accepted
---

# Cascaded pipeline behind a channel-level engine contract

Each Language Channel is produced by an engine with one contract: Source audio in, translated audio (and optional text) out. The default engine is a cascade, speech recognition → text translation → speech synthesis, with the recognition shared across all Language Channels of a Session. As of December 2026, no open end-to-end speech-to-speech model covers de⇄en in both directions under a commercial-use license (Kyutai Hibiki-Zero is de→en only and non-commercial; SeamlessStreaming is non-commercial and weaker in German). The cascade also gives Termbase enforcement, captions, one shared recognition pass and visibility into each stage. See `docs/research/2026-12-local-speech-translation.md`.

## Considered Options

- **Cascade (chosen)**: ASR → MT → TTS.
- **Speech-to-text translation + TTS**: e.g. Canary-1B-v2. Saves only the MT step (~0.1–0.4 s) and loses the shared transcript and Termbase control over translation.
- **Direct speech-to-speech**: e.g. Hibiki-Zero. Lowest Lag in short-form benchmarks, but no en→de, non-commercial, one model per Language Channel, no text for Termbase or captions.

## Consequences

- Most of the Lag comes from waiting for the Segment to end, not from the extra stage, so the cascade uses short clause-level Segments rather than whole sentences.
- **Trigger for revisiting:** if the cascade misses the Lag target (median ≤ 3 s, p95 ≤ 5 s) on the replay benchmark, evaluate the two other options as alternative engines for the affected language pair. The contract already allows them, so no redesign is needed.
