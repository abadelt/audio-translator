# Briefing: Audio Translator (live interpretation)

_Status: agreed in the grilling session on 2026-12-16. Terms in **bold** are defined in [`GLOSSARY.md`](../GLOSSARY.md)._

## 1. Vision

A system that works like a conference interpreter: it listens to a live **Speaker**, translates what is said, and plays the translation as speech to an audience of **Listeners**, each in their chosen **Target Language**, a few seconds behind the Speaker.

This is a serious project, not a toy. **Performance (low Lag) and reliability are the top priorities.** Turning it into a product (multiple customers, accounts, billing) is out of scope.

## 2. Scenario

- **One Session** at a time per machine: one live event, such as a talk, panel or keynote. Several halls means several machines.
- **Several Speakers may take turns** within a Session (panel, Q&A), so the **Source Language** can change during a Session.
  - Baseline: the **Operator** switches the Source Language by hand, with one click.
  - Later improvement (should, not must): automatic detection between the configured languages.
- **One input, several Language Channels:** one **Language Channel** per Target Language, served at the same time. Speech recognition runs once per Session; translation and speech synthesis run once per Language Channel.
- **When the Source Language equals a channel's Target Language**, that channel plays the original audio instead of a translation.
- **Languages:** de ⇄ en first; fr and nl as optional additions.
- **Up to ~200 Listeners at once** on the venue's local network.

## 3. Functional requirements

### Input
- The Speaker's audio comes through a local audio device: a line feed from the venue mixer or audio interface (primary), or a microphone.
- Input goes through an audio-source abstraction, so network streams (RTMP, SRT, WebRTC) can be added later.

### Delivery to Listeners
- **Primary:** Listeners use their own phones with headphones. They scan a QR code, open a local web page, pick a Language Channel and listen over WebRTC. No login.
- **Secondary:** each Language Channel can be routed to a physical audio output (sound-card channel), to feed the venue's existing interpretation equipment (infrared or FM receivers).
- Out of scope for now: feeding into meetings or streams (Zoom, Teams, YouTube).

### Live captions (desirable, optional)
- Listeners can see the live transcript and translation as text. Captions may show unstable partial text; audio never does.

### Translated voice
- One neutral synthetic voice per language. Voice cloning is a possible later option (latency, risk and consent need clarifying first).

### Termbase
- The Operator can load a **Termbase** per Session: names and specialist terms with their required rendering in each language.
- It feeds speech recognition (as hints) and translation (as forced renderings).

### Operator view
- Password-protected web view to:
  - configure, start and stop a Session
  - switch the Source Language
  - load a Termbase
  - see the health of each stage and the Lag of each Language Channel

### Records
- Transcripts and translations are kept as text files per Session. Audio is not recorded by default.

## 4. Quality targets

### Lag
- **Definition:** for each **Segment**, the time from the Speaker starting it to Listeners starting to hear its translation.
- **Target:** median ≤ 3 s, 95th percentile ≤ 5 s, for each Language Channel.
- The time from the *end* of a Segment to the start of its translation is also recorded.

### Segmentation
- Segments are cut at clause boundaries, detected from speech-recognition punctuation and VAD pauses.
- They are short: about 1.5–3 s, with a forced cut at about 5 s of uninterrupted speech.
- **Spoken output never takes anything back.** Once a Segment is spoken, it stays.

### Lag building up over a long talk
- Speech output can't play faster than speech, and German renderings run longer than English, so Lag can grow over a long talk. Counter-measures:
  1. **Concise translation:** interpreter-style output rather than word-for-word.
  2. **Adaptive speed-up** of speech output, up to about 1.2×, when a backlog builds.
  3. **Hard limit:** above a backlog of about 6 s, merge or summarise queued Segments, or drop filler.
- Thresholds are configurable. Lag is a first-class, monitored metric.

### Reliability
- **A Session never goes silent.** If a stage or engine fails for a Language Channel, its Listeners get **Passthrough** (original audio at reduced volume, plus a short notice) or a fallback engine, until the stage recovers on its own.
- Failures stay contained per stage and per Language Channel.
- A 90-minute Session must run stably from start to finish.

### Translation quality
- Measured by the replay harness: COMET or BLEU against reference translations, plus human spot checks.

## 5. Architecture constraints

Details: [ADR 0001](adr/0001-cascaded-pipeline-behind-channel-level-engine-contract.md) and [research notes](research/2026-12-local-speech-translation.md).

### Engine model
- **Engine contract per Language Channel:** Source audio in, translated audio (and optional text) out.
- **Default engine:** a cascade of VAD → streaming speech recognition → text translation → streaming speech synthesis.
- Combined speech-to-text-translation engines and direct speech-to-speech engines are allowed as alternatives for a given language pair.
- **Condition for evaluating alternatives:** the cascade misses the Lag target on the replay benchmark.

### Every engine is swappable
- Every stage has the same interface, whether the engine is fake, light CPU, cloud or local GPU. Engines are chosen by configuration.

### Local and offline is the target state, not the start
- Local or on-premise inference and fully offline operation are explicit long-term goals. Cloud then becomes an optional fallback, never a dependency.
- **Until GPU hardware exists**, real events run on an ordinary Linux host or laptop (application plus LiveKit) with **cloud engines**. The venue needs internet access; if it drops, Passthrough takes over.

### Cloud engines
- Prefer cloud services that run **the same open models** as the planned local stack. Examples: Mistral API for Voxtral; an inference host for Gemma, TranslateGemma or Qwen3-TTS. That way cloud results carry over to local deployment.
- Other services (OpenAI realtime translation, Google, Azure, DeepL) are for comparison or fallback only.
- Prefer EU providers.
- API keys come from environment variables. A configurable budget cap applies.

### Process structure (initial)
- One application process. Each stage and each Language Channel runs separately inside it, supervised by a watchdog.
- LiveKit runs as a separate (self-hosted) container.
- Separate processes or containers per stage come later, together with the local GPU engines.

### Delivery
- Self-hosted **LiveKit** (WebRTC SFU) for Listener audio. It handles Opus, jitter buffering and reconnects.

### Languages and stack
- Python for the audio, ML and pipeline side, because of the model ecosystem.
- Everything else (web framework, frontend, packaging) is left to the `init` stack decision.

### Licenses
- The default stack uses only licenses that allow commercial use: Apache, MIT, CC-BY, Gemma terms, NVIDIA open licenses.
- Non-commercial models (Hibiki-Zero, SeamlessStreaming, Tower+, NLLB) are allowed for experiments and comparisons only.

### Planned local model stack (for later; final choice by benchmark)

| Stage | Default candidate | Alternative |
|---|---|---|
| VAD | Silero VAD v6 | – |
| Speech recognition | NVIDIA Nemotron 3.5 ASR Streaming 0.6B | Mistral Voxtral Mini 4B Realtime |
| Translation | TranslateGemma 12B (quantized) | Gemma-4 E4B (low-latency mode) |
| Speech synthesis | Qwen3-TTS (de, en, fr) | Kyutai Pocket TTS (nl); Piper |

- Target hardware (postponed): one Linux machine with one NVIDIA GPU with 24 GB or more of VRAM.

## 6. Development and testing

Development is done mostly by **agents on a Linux machine without a GPU (16 GB RAM)**. Every feature must be testable there.

### Test tiers
Each tier uses the same engine interfaces.
1. **Fake engines:** deterministic and offline. Scripted transcripts, rule-based translation, tones or Piper for speech. They can **simulate slowness and failures**. Most testing happens here: pipeline timing, segmentation, lag control, Passthrough and fallbacks.
2. **Light CPU engines:** Silero VAD, Pocket TTS or Piper, possibly Nemotron 0.6B on CPU. For smoke tests with real audio.
3. **Cloud engines:** full end-to-end runs with realistic quality.

### Replay harness
- Feeds recorded talks into the system as if they were live.
- Measures Lag for each Language Channel (start- and end-based) and translation quality.
- Runs as a regression test in CI or nightly.

### Test audio
- FLEURS (CC-BY) for short segments.
- A few long recordings (30–60 minutes) of real talks, to test Lag building up.
- Some of your own recordings with known Termbase terms.
- Licenses are checked for each dataset.

### GPU benchmarking
- Postponed until hardware or a rented GPU is available.

## 7. Milestones

| Milestone | Content |
|---|---|
| **M1: thin end-to-end slice** (agents, no GPU) | de→en, one Language Channel, manual Source Language; fake and cloud engines; replay harness with Lag metrics; minimal Operator view; Listener web page via LiveKit; Passthrough when a stage fails |
| **M2: breadth** | Several Language Channels (en, de, fr, nl); venue audio outputs; Termbase; lag control (concise translation, speed-up, hard limit); live captions |
| **M3: language switching and alternative engines** | Automatic Source Language detection; alternative engines (speech-to-text translation, direct speech-to-speech, cloud realtime) behind the engine contract |
| **M4: local and offline** (once GPU hardware is available) | Local GPU engines; separate processes or containers per stage; fully offline operation; GPU replay benchmark and final model choice |

## 8. Open items

- **Cloud providers and accounts:** concrete providers and accounts are not named yet (preference: EU, same open models as the local stack).
- **License checks still to do:**
  - Gemma or TranslateGemma terms
  - Qwen3-ASR license
  - test-dataset licenses
- **GPU hardware:** procurement or rental is postponed.
- **Dutch speech synthesis:** Pocket TTS support for nl is only partly verified.

## 9. Explicitly out of scope (for now)

- Productization: multiple customers, accounts, billing
- Several simultaneous Sessions per machine
- Voice cloning
- Feeding into Zoom, Teams or YouTube
- Recording audio
