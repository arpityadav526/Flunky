# Voice input verification — December 1, 2026

Local platform: macOS Apple Silicon, Python 3.13.

- Full suite: 711 passed, 5 PostgreSQL-only checks skipped; coverage 93.69%.
- Ruff checks/format, mypy, and wheel build passed.
- Downloaded and loaded the multilingual `base` model with `ai voice-setup`.
- Generated a short PCM WAV using macOS speech synthesis, then ran the actual
  `ai voice ... --audio ... --preview --language en` command against ChurnGuard.
  Expected and observed transcript: “Run the tests for my project and explain any failures.”
- Microphone enumeration detected the MacBook Air input and an iPhone input.
- Tests cover capture cleanup, recording stop, overflow/permission errors, silence,
  transcript editing, explicit send/cancel, offline model loading, and audio decoding.
- Added optional voice CI checks on Linux, macOS, and Windows. Hosted results are
  not yet verified for these unpushed changes.

The first real-audio run exposed faster-whisper 1.2.1's incompatibility with PyAV
19. Pinning PyAV below 19 fixed it; a real decoder test guards that dependency.

Limitations: the real transcription test used synthesized speech, not the user's
microphone. Live permission prompts, accents, and room noise still need a user
trial. This implements voice input with transcript review, not spoken replies or
background wake-word listening. No ChurnGuard source or data was changed.
