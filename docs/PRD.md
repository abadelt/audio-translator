# PRD: Audio Translator (live interpretation)

_Source: [`docs/briefing.md`](briefing.md) (2026-12-16). Terms in **bold** are defined in [`GLOSSARY.md`](../GLOSSARY.md)._

## Vision

A system that works like a conference interpreter. It listens to a live **Speaker**, translates what is said, and plays the translation as speech to an audience of **Listeners**, each in their chosen **Target Language**, a few seconds behind the Speaker. Low **Lag** and reliability come before everything else. The long-term target is fully local, offline operation on one GPU machine. Until that hardware exists, cloud engines that run the same open models are used.

## Target Users

- **Listeners:** attendees of talks, panels and keynotes who do not (fully) understand the Source Language. They listen on their own phone and headphones, without a login, through a QR code on the venue's local network. Up to ~200 at once.
- **Operator:** the person who sets up, starts, monitors and stops a **Session** at the venue, switches the Source Language when Speakers change, and loads the **Termbase**. Technically capable, but works under live-event pressure.
- **Venue technicians:** take individual **Language Channels** as physical audio outputs into existing interpretation equipment (infrared or FM).

Their pain: human interpreters are expensive and often unavailable for smaller events. Existing cloud tools are not built for an audience in the room, depend on the internet and go silent when they fail.

## Core Functions

From one audio input (a mixer line feed or a microphone), the system builds one Language Channel per Target Language: speech recognition once per Session, then translation and speech synthesis per channel. It cuts speech into short clause-level **Segments**, never retracts spoken output, and actively counters Lag building up. Listeners hear their channel over WebRTC on their phone, optionally with live captions. If a stage fails, the system switches that channel to **Passthrough** instead of going silent. The Operator controls and monitors everything in a password-protected web view. Every engine (fake, light CPU, cloud, local GPU) sits behind the same contract and is chosen by configuration.

## Success Criteria

- **Lag** per Language Channel in the replay benchmark: median ≤ 3 s, 95th percentile ≤ 5 s.
- **Stability:** a 90-minute Session runs from start to finish without a failure or a silent channel.
- **Translation quality:** measured in the replay harness with COMET (BLEU as a fallback) against reference translations, plus human spot checks.
- **M1 done:** de→en, one Language Channel, cloud engines, Listener page, minimal Operator view and Passthrough, proven by a replay run against the Lag targets.

## Constraints

- **Team:** the owner acts as product owner and reviewer. Development is done by agents in the Software Factory on a Linux machine without a GPU (16 GB RAM). Every feature must be testable there (fake engines, light CPU engines, cloud engines).
- **Time:** no fixed deadline. Milestones in order M1 → M2 → M3 → M4 (see briefing §7). M2 starts only after M1 is proven.
- **Budget:** cloud cost cap per Session, default €10 per hour of audio and configurable. When the cap is reached, the Session switches to Passthrough. Separate cap for development and replay runs: €50 per month.
- **Licenses:** the default stack uses only models and libraries licensed for commercial use. Non-commercial models are for comparison only.
- **Languages:** de ⇄ en first; fr and nl as additions.
- **Datenschutz:** GDPR (DSGVO). Low sensitivity: the content is usually talks that are recorded and published anyway. Hygiene rules:
  - Cloud engines only with EU processing and a data processing agreement, and no training on the data.
  - Non-EU providers only for comparison runs with test audio.
  - The Operator informs Speakers about cloud processing (a checklist item).
  - Transcripts stay on the venue machine and the Operator can delete them.
  - No Listener data, no tracking.
- **Hosting:** on-premise at the venue as Docker Compose (application plus self-hosted LiveKit) on a Linux host or laptop. Cloud engines in EU regions. The venue needs internet until local GPU engines exist; if the internet drops, Passthrough takes over.

## Non-Goals

- Productization: multiple customers, accounts, billing
- Several simultaneous Sessions per machine (several halls means several machines)
- Voice cloning
- Feeding into Zoom, Teams or YouTube
- Recording audio (only text records)
- Network audio sources (RTMP, SRT, WebRTC) as input. The abstraction allows them later; they are not built for now.
