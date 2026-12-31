# Features

Nächste freie ID: PROJ-20

| ID | Feature | Status | Ordner |
|----|---------|--------|--------|
| PROJ-1 | Session pipeline with fake engines (audio input → Segmentation → recognition → translation → speech synthesis, one Language Channel de→en, engines swappable by config, Lag per Segment, transcript files) | Approved | features/PROJ-1-session-pipeline-fake-engines/ |
| PROJ-2 | Replay harness and Lag report (recorded talks as live input, Lag median/p95 start- and end-based, translation quality) | Approved | features/PROJ-2-replay-harness-lag-report/ |
| PROJ-3 | Passthrough on stage failure (original audio at reduced volume + notice, automatic recovery, failures contained per channel) | Approved | features/PROJ-3-passthrough-on-stage-failure/ |
| PROJ-4 | Listener page (QR code, pick a Language Channel, listen over WebRTC/LiveKit) | Approved | features/PROJ-4-listener-page/ |
| PROJ-5 | Operator view (password, start/stop Session, switch Source Language, health and Lag per stage and channel) | Approved | features/PROJ-5-operator-view/ |
| PROJ-6 | Cloud engines (Mistral, EU endpoint: live recognition, translation, speech synthesis; de→en measured, en→de selectable; Silero VAD; start check, cost display and budget cap; replay runs with real recordings) | In Progress | features/PROJ-6-cloud-engines/ |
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
| PROJ-17 | Light CPU engines (Pocket TTS or Piper, possibly Nemotron on CPU; smoke tests with real audio; license check incl. Piper GPL) | Roadmap | |
| PROJ-18 | HTTPS for the Listener page (real domain and certificate, e.g. Let's Encrypt; keep the phone screen on) | Roadmap | |
| PROJ-19 | Past Sessions in the Operator view (list, read and download transcripts, delete with confirmation) | Roadmap | |

## Bau-Reihenfolge

- **P0 (M1: thin end-to-end slice):**
  - PROJ-1
  - PROJ-2 (needs PROJ-1)
  - PROJ-3 (needs PROJ-1)
  - PROJ-4 (needs PROJ-1)
  - PROJ-5 (needs PROJ-1, PROJ-3 for health, PROJ-4)
  - PROJ-6 (needs PROJ-1, PROJ-3, PROJ-5; measured with PROJ-2)
  - PROJ-17 (needs PROJ-1; after PROJ-6)
- **P1 (M2: breadth):**
  - PROJ-7 (needs PROJ-1, PROJ-4)
  - PROJ-10 (needs PROJ-2; becomes the next feature if PROJ-6 misses the Lag target)
  - PROJ-9 (needs PROJ-6)
  - PROJ-11 (needs PROJ-4)
  - PROJ-8 (needs PROJ-7)
  - PROJ-18 (needs PROJ-4; earlier if audio stops on locked Android phones without HTTPS; iPhone is fine)
  - PROJ-19 (needs PROJ-5)
- **P2 (M3: language switching and alternative engines):**
  - PROJ-12 (needs PROJ-7)
  - PROJ-13 (needs PROJ-2 for the benchmark comparison)
- **P3 (M4: local and offline, once GPU hardware is available):**
  - PROJ-14
  - PROJ-15 (needs PROJ-14)
  - PROJ-16 (needs PROJ-14, PROJ-2)

Project setup (scaffolding, LiveKit container, environment variables) is not a feature; it is part of `/init`.

## Open checks before the first event

Left over from the PROJ-4 review (merged 2026-12-30) and the PROJ-5 review (merged 2026-12-31). Tick them off here.

- [ ] **Android phone (PROJ-4, AK-38, AK-39):** Chrome in the venue Wi-Fi over plain HTTP: sound through headphones, and sound keeps playing with the screen locked for 10 minutes. Passed on an iPhone (Safari) on 2026-12-30. If sound stops on Android, PROJ-18 moves up.
- [ ] **Full load test (PROJ-4, AK-32):** 200 Listeners for 5 minutes on the event machine, with the venue setup from `docs/venue.md`. So far only 40 Listeners for 25 s on a Mac (0.00 % loss).
- [ ] **Audio input disconnected during a Session (PROJ-5, AK-29, AK-52):** with the real mixer or a USB microphone: unplug it while a Session runs; the Session ends and names the device. Plug it back in, "Reload devices", start again without restarting the app. So far only tested with a simulated device; the Mac's built-in microphone passed a 6.7-minute Session on 2026-12-31.
- [ ] **Time "Resume translation" again (PROJ-5, AK-55):** 11.6 s in the microphone test on 2026-12-31, with placeholder engines. This follows from the spec: the Segment in progress does not count, then two successful Segments of up to 5 s each. Measure it again with the first real engines (PROJ-6); if it is too long for the Operator, shorten the return for the manual case.

## Carry-overs for upcoming specs

Found in reviews; `/write-spec` must cover them in the named feature.

- **PROJ-3 (from the PROJ-1 review, 2026-12-17):** the stage time limit applies only to the stages inside the cascade engine, not to the Language Channel engine as a whole. A channel engine that never answers (e.g. a future alternative engine, PROJ-13) blocks playback for good: the Session goes silent and never ends. PROJ-3 needs a time limit around the whole Language Channel engine, with Passthrough while it fails. _Covered by the PROJ-3 spec (AK-3, AK-4)._
- **PROJ-2 (from the PROJ-1 review, 2026-12-17):** with zero engine time, the example Session already reaches a start-based Lag of up to 5.5 s, because Segments run up to the 5 s forced cut (and sentences of ~3.7 s). Real engines add 1–2 s, so median ≤ 3 s and p95 ≤ 5 s look out of reach with the current Segmentation values. The replay report must show Lag broken down by Segment length and cut reason, to decide shorter limits (e.g. a forced cut at ~3 s) in PROJ-10.
- **PROJ-2 follow-up (from the PROJ-3 spec, 2026-12-17):** PROJ-3 adds the Segment status `passthrough` and Passthrough periods per channel. Once both PROJ-2 and PROJ-3 are merged, the Lag report must count `passthrough` Segments separately (not in the Lag statistics, not as `failed`) and show Passthrough periods and their total duration. _Covered by the PROJ-3 spec (AK-30 to AK-33)._
- **PROJ-5 (from the PROJ-4 spec, 2026-12-30):** PROJ-4 serves the Listener page only while the `session` command runs. PROJ-5 must run the web app permanently, let the Operator start and stop the Session in the browser, and show Listeners who arrive early "The Session hasn't started yet". _Covered by the PROJ-5 spec (AK-1, AK-24 to AK-26, AK-44)._
- **PROJ-7 (from the PROJ-5 spec, 2026-12-30):** PROJ-5 plays the original at normal volume when the Source Language equals the Target Language, but only for one channel, and nothing is recognized or written to the transcript meanwhile. PROJ-7 must extend this per Language Channel, so the other channels are translated and the transcript continues.
- **PROJ-7 (from the PROJ-5 spec, 2026-12-30):** Listeners should be able to choose the Speaker's original audio themselves, as an extra entry "Original" in the channel list (e.g. for people who sit far away or are hard of hearing). PROJ-5 only gives the Operator a button that switches the whole Language Channel to the original.
