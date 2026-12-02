# ASH v0.1: what it can do

Status as of Dec 2, 2026. ✅ built and tested here · 🟡 built, not yet run on a real device or real API · ⏳ needs something from you.

## Talking to ASH
| Capability | Status |
| --- | --- |
| Terminal chat (`ash chat`), with `/mem`, `/search`, `/pending`, `/confirm`, `/forget`, `/audit` commands | ✅ |
| Typed chat from the Android app and the PWA | ✅ PWA tested in a browser · 🟡 Android |
| Tap-to-talk: record → Groq Whisper → reply card, spoken aloud on the phone | 🟡 |
| Passive mode: mic stays on with a permanent notification; speech cut on the phone and sent to the brain; ASH replies only when addressed | 🟡 |
| Addressee check: "Ash, …", "…, Ash", follow-up window, someone else's name first → stays quiet; unclear cases go to a small model; unsure → silent | ✅ |
| Follow-up mode: 8 s after a reply, no wake word needed | ✅ |
| Mood adaptation (rushed / relaxed / stressed / serious) in one editable prompt file, `brain/prompts/personality.md` | ✅ |

## Memory
| Capability | Status |
| --- | --- |
| Raw buffer: full transcript, encrypted, searchable ("what did she say about the deadline?"), deleted after 7 days | ✅ |
| Extractor: pulls people, promises, events and facts from the transcript every 2 minutes, each linked to the line it came from; skips duplicates | ✅ (scripted model) · ⏳ real Groq |
| "Ash, remember that …" → saved directly | ✅ |
| People: relation, details, phone/email, last mentioned; contacts sync from the phone | ✅ |
| 90-day review: people not mentioned in 90 days get flagged; keep or drop in the app; unreviewed ones are deleted 14 days later (synced contacts are exempt) | ✅ |
| Search: keyword search built in; semantic search with Chroma optional (stores embeddings only) | ✅ keyword · 🟡 Chroma |
| Everything encrypted at rest with your master key; only index columns are plaintext | ✅ |

## Secrets vault
| Capability | Status |
| --- | --- |
| "Keep that private" → moves the last item or what was just said into the vault and out of the buffer and memory | ✅ |
| Extractor auto-flags confidences ("don't tell anyone", "between us", …), with a keyword backstop that works even when the model is down | ✅ |
| Unlock: fingerprint/PIN releases a phone-held secret → HMAC challenge → one-use, 60-second token | ✅ brain · 🟡 phone |
| Never spoken, never in reminders, never in notifications | ✅ |

## Forget
| Capability | Status |
| --- | --- |
| "Ash, forget that" = the last item saved or quoted (or what you just said); handled without a model call | ✅ |
| Cascades: the transcript line, records and vault entries derived from it all go | ✅ |
| Forget from the API / app by item | ✅ |

## Proactivity
| Capability | Status |
| --- | --- |
| A day before anything is due (your promises, promises to you, reminders) | ✅ |
| Earlier nudge (within 3 days) when you seem free: 2 min of quiet, and if the phone reports, screen on, idle app, not in a call | ✅ brain · 🟡 phone activity |
| At the due time if still open | ✅ |
| Morning briefing at 08:00 (only in the 3 hours after), no model call needed | ✅ |
| Notification buttons: Done / Snooze in the app | ✅ PWA · 🟡 Android |
| Delivery: live connection → local notification; push/ntfy fallback with generic text by default | ✅ live · ⏳ push setup |

## Tools
| Tool | Confirm first? | Status |
| --- | --- | --- |
| Reminders and promises (create, list, done, move date) | No | ✅ |
| Web search (Brave), summarised with sources | No | 🟡 · ⏳ key |
| SMS: sent directly from your number after you tap Send; falls back to the Messages app if needed | Yes | 🟡 |
| Email via Gmail | Yes | 🟡 · ⏳ Gmail setup |
| WhatsApp: drafted, opens WhatsApp pre-filled, you tap send | You send it | 🟡 |
| Recipient safety: unknown or ambiguous names are refused and ASH asks; drafts expire after 15 minutes | — | ✅ |

## Privacy and operations
| Capability | Status |
| --- | --- |
| Router: private requests labelled `local`, everything else `cloud`; rule zero enforced when interim mode is off | ✅ |
| Interim cloud mode: private requests allowed on Groq, each one logged (`/audit`, count in Status) | ✅ |
| Groq rate limit / outage → Ollama fallback (non-private) and backoff | ✅ |
| Brain reachable only over Tailscale HTTPS; bearer token on every request | ✅ code · ⏳ your tailnet |
| Token usage per day per model (`/usage`) | ✅ |
| Opt-in daily encrypted backups | ✅ |
| Docker image + compose with a Tailscale sidecar | ✅ files · not built here (no Docker daemon) |

## Things you should know
- **I wrote the four core pieces** (router, orchestrator loop, extractor, scheduler), because you asked for everything
  built. Each is one file you can rewrite: `brain/ash/router.py`, `orchestrator.py`, `extractor.py`, `scheduler.py`.
  The 48 tests will tell you if a rewrite breaks behaviour.
- **Never run against real Groq or a real phone.** Every model call was tested against a scripted stand-in.
  The first real session may need prompt or model tweaks, especially tool calling and the extractor's JSON.
- **The Android app was not compiled here.** It typechecks, and the native project generates cleanly
  (permissions, microphone foreground service and the local SMS/activity module all wire up). Watch two things on
  first run: whether passive mode keeps streaming with the screen off, and the native module build.
- **No on-device wake word yet.** Passive mode sends all speech segments to the brain (and Groq) to check for
  "Ash". The app shows a warning while it's on. Test with your own voice only (spec: interim cloud mode).
- **Ollama and local Whisper are coded, not exercised.** They switch on with config when you have hardware.

## Main endpoints (all need `Authorization: Bearer <ASH_API_TOKEN>`)
`POST /chat` · `POST /audio` · `POST /audio/pcm` · `POST /heard` · `WS /ws?token=` · `GET /notifications` ·
`GET /actions/pending` · `POST /actions/{id}/confirm|cancel|report` · `POST /vault/challenge|unlock|query` ·
`GET /memory/{person|commitment|event|fact}` · `GET /memory-search?q=` · `POST /forget` ·
`POST /commitments/{id}/status/{done|cancelled|open}` · `POST /commitments/{id}/snooze?hours=` · `GET /review` ·
`POST /review/{id}` · `POST /contacts` · `POST /activity` · `POST /devices` · `POST /extract` · `GET /briefing` ·
`GET /status` · `GET /audit` · `GET /usage` · `POST /ingest` · `POST /tts` · `GET /health`
