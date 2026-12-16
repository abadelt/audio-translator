# Features

Nächste freie ID: PROJ-18

| ID | Feature | Status | Ordner |
|----|---------|--------|--------|
| PROJ-1 | Session pipeline with fake engines (audio input → Segmentation → recognition → translation → speech synthesis, one Language Channel de→en, engines swappable by config, Lag per Segment, transcript files) | Architected | features/PROJ-1-session-pipeline-fake-engines/ |
| PROJ-2 | Replay harness and Lag report (recorded talks as live input, Lag median/p95 start- and end-based, translation quality) | Roadmap | |
| PROJ-3 | Passthrough on stage failure (original audio at reduced volume + notice, automatic recovery, failures contained per channel) | Roadmap | |
| PROJ-4 | Listener page (QR code, pick a Language Channel, listen over WebRTC/LiveKit) | Roadmap | |
| PROJ-5 | Operator view (password, start/stop Session, switch Source Language, health and Lag per stage and channel) | Roadmap | |
| PROJ-6 | Cloud engines de→en (recognition, translation, speech synthesis through EU providers; budget cap) | Roadmap | |
| PROJ-7 | Several Language Channels (en, de, fr, nl; original audio when Source = Target Language) | Roadmap | |
| PROJ-8 | Venue audio outputs (route a Language Channel to a sound-card channel) | Roadmap | |
| PROJ-9 | Termbase (load per Session; hints for recognition, forced renderings in translation) | Roadmap | |
| PROJ-10 | Lag control (concise translation, adaptive speed-up up to ~1.2×, hard limit at ~6 s backlog) | Roadmap | |
| PROJ-11 | Live captions (transcript and translation as text on the Listener page) | Roadmap | |
| PROJ-12 | Automatic Source Language detection between the configured languages | Roadmap | |
| PROJ-13 | Alternative engines (speech-to-text translation, direct speech-to-speech, cloud realtime) behind the engine contract | Roadmap | |
| PROJ-14 | Local GPU engines (VAD, recognition, translation, speech synthesis per briefing §5) | Roadmap | |
| PROJ-15 | Separate processes or containers per stage | Roadmap | |
| PROJ-16 | Fully offline operation and GPU replay benchmark (final model choice) | Roadmap | |
| PROJ-17 | Light CPU engines (Silero VAD, Pocket TTS or Piper, possibly Nemotron on CPU; smoke tests with real audio; license check incl. Piper GPL) | Roadmap | |

## Bau-Reihenfolge

- **P0 (M1: thin end-to-end slice):**
  - PROJ-1
  - PROJ-2 (needs PROJ-1)
  - PROJ-3 (needs PROJ-1)
  - PROJ-4 (needs PROJ-1)
  - PROJ-5 (needs PROJ-1, PROJ-3 for health)
  - PROJ-6 (needs PROJ-1; measured with PROJ-2)
  - PROJ-17 (needs PROJ-1; after PROJ-6)
- **P1 (M2: breadth):**
  - PROJ-7 (needs PROJ-1, PROJ-4)
  - PROJ-10 (needs PROJ-2)
  - PROJ-9 (needs PROJ-6)
  - PROJ-11 (needs PROJ-4)
  - PROJ-8 (needs PROJ-7)
- **P2 (M3: language switching and alternative engines):**
  - PROJ-12 (needs PROJ-7)
  - PROJ-13 (needs PROJ-2 for the benchmark comparison)
- **P3 (M4: local and offline, once GPU hardware is available):**
  - PROJ-14
  - PROJ-15 (needs PROJ-14)
  - PROJ-16 (needs PROJ-14, PROJ-2)

Project setup (scaffolding, LiveKit container, environment variables) is not a feature; it is part of `/init`.
