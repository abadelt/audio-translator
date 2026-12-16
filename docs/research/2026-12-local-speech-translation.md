# Local streaming speech translation: state of the art (researched 2026-12-16)

Context: one Speaker, many Listeners, de⇄en (optionally fr, nl), ≤ ~3 s lag, local/on-prem preferred.
Findings come from a web research pass; items marked **unverified** need checking before they drive a decision.

## Bottom line

No open end-to-end speech-to-speech model covers de⇄en in both directions with a commercial-use license.
The best one, Kyutai Hibiki-Zero, only translates into English and is non-commercial. The practical local
answer is a cascade (streaming ASR → LLM/MT → streaming TTS), estimated at ~2–3.5 s lag on one NVIDIA GPU.

## 1. End-to-end streaming speech-to-speech

| Model | Pairs | Latency / quality | License | Hardware |
|---|---|---|---|---|
| Kyutai Hibiki-Zero 3B (Feb 2026) | fr, es, pt, de → **en only** | de→en: ASR-BLEU 28.6, LAAL 2.8 s (short-form); 5.9 s on long-form | weights CC BY-NC-SA 4.0 | 8–12 GB VRAM |
| Meta SeamlessStreaming (2023) | 101 → 36 | de→en ASR-BLEU 24–27, LAAL 3.0 s (short) / 7.3 s (long); poor German audio quality | CC-BY-NC 4.0 | GPU |
| Tencent Hy-SimulMT-30B-A3B | zh⇄en only | ~3 s | Apache 2.0 | – |

Sources: https://arxiv.org/html/2602.11072, https://github.com/kyutai-labs/hibiki-zero, https://huggingface.co/facebook/seamless-streaming

## 2a. Streaming ASR

| Model | Streaming | German | License |
|---|---|---|---|
| Mistral Voxtral Mini 4B Realtime 2602 | native, 80 ms–2.4 s delay | WER 6.19% @480 ms, 4.87% @960 ms; fr, nl supported | Apache 2.0, ≥16 GB VRAM |
| NVIDIA Nemotron 3.5 ASR Streaming 0.6B | cache-aware, 80–1120 ms chunks | de 8.3%, fr 9.0%, nl 11.5% WER; punctuation built in | OpenMDW-1.1 (commercial OK) |
| NVIDIA Canary-1B-v2 | chunked | 25 EU languages, also X⇄en speech translation | CC-BY-4.0 |
| Qwen3-ASR 1.7B/0.6B | streaming + offline | de supported, WER **unverified** | **unverified** |
| Whisper large-v3 + SimulStreaming (AlignAtt) | policy wrapper | good | MIT |

Sources: https://huggingface.co/mistralai/voxtral-mini-4b-realtime-2602, https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b, https://github.com/ufal/SimulStreaming

## 2b. Machine translation

| Model | Quality | License |
|---|---|---|
| Google TranslateGemma 4B/12B/27B (Jan 2026) | WMT24++ MetricX 5.32 / 3.60 / 3.09 | Gemma terms (verify) |
| Gemma-4 E4B-it | best IWSLT'26 en→de simultaneous system: BLEU 28.8 at ~2 s | Gemma terms |
| Tencent HY-MT1.5 / Hy-MT2 | strong (self-reported) | license reportedly excludes the EU (**verify**) |
| Unbabel Tower+ | strong | CC-BY-NC-SA |
| MADLAD-400 | older | Apache 2.0 |
| NLLB-200 | older | CC-BY-NC |

Per-segment latency for a 4–12B model on vLLM: estimated 100–400 ms (**not measured**).

## 2c. Streaming TTS

| Model | de / fr / nl | First audio | License |
|---|---|---|---|
| Qwen3-TTS 0.6B/1.7B | de, fr; **no nl** | ~100 ms | Apache 2.0 |
| Kyutai Pocket TTS 100M | de, fr, nl (nl partly verified) | ~200 ms, runs on CPU | CC-BY-4.0 |
| NVIDIA Magpie TTS Multilingual 357M | de, fr; no nl | 78 ms (A100) | NVIDIA Open Model License |
| Piper | de, nl voices | very fast on CPU | GPL-3.0 code, per-voice licenses |
| Chatterbox Multilingual V3 | de, fr, nl | – | MIT, unmaintained since Aug 2026 |
| Kokoro-82M | no de/nl | fast | Apache 2.0 |

## 2d. VAD and simultaneous-translation policies

- Silero VAD v6: 32 ms chunks, under 1 ms per chunk on CPU, MIT.
- LocalAgreement (whisper-streaming): ~3.3 s; AlignAtt (SimulStreaming): ~1–2× chunk length; LocalAgreement is also used for LLM MT.

## 3. Cloud fallbacks

OpenAI gpt-realtime-translate (~0.8 s to first speech in one study), Google Gemini Live Translate, Azure Live Interpreter,
DeepL Voice (speech output in beta), ElevenLabs Realtime Translation (alpha). No vendor publishes millisecond latency figures.

## 4. Latency achieved in practice

- IWSLT'26 en→de text (Qwen3-ASR + Gemma-4 E4B, one A40): 1.63 s lag / BLEU 28.8, or 3.14 s / BLEU 32.6.
- X-Translator open speech-to-speech cascade (RTX 3090): first output after 2.6–4.1 s, average lag 6–9 s.
- **Key risk:** in long-form speech, lag builds up over time, because spoken output can't go faster than speech
  and German renderings are longer than English. Holding ≤ 3 s needs condensed translation and/or faster TTS playback.
- Estimated budget at the start of a sentence: ASR 0.5–1 s + segment wait 0.5–1.5 s + MT 0.1–0.4 s + TTS 0.1–0.2 s ≈ 1.5–3 s.

## 5. Hardware

- One NVIDIA 24 GB card (RTX 4090/5090) fits ASR + MT (4–12B, quantized) + TTS; mature serving stack (vLLM, NeMo).
- Apple Silicon: mlx-audio supports most of these models; feasible for one Speaker but **unbenchmarked**.
