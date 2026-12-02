# Project ASH — Software Spec v1.1

Dec 2, 2026 · MB

## What changed from v1

- **Speech-to-text is split by mode:** Groq Whisper in active mode, local faster-whisper in passive mode.
- **Secrets leave the buffer:** flagging something as secret moves that transcript span out of the buffer and into the vault.
- **Addressee check is local:** rules first, Ollama only when the rules can't decide.
- **Vault unlock defined:** phone biometric → short-lived, single-use signed token from the brain.
- **Forget is defined:** "that" is the last item saved or quoted, and deletion cascades to everything derived from it.
- **Wake word runs on the phone:** audio only leaves the phone after "Ash".
- **Long-term facts about other people expire:** review or expire after 90 days without mention.
- **Settled:** records in SQLite + Chroma; web search via Brave (free tier); "free" means 2 minutes of quiet.
- **Interim cloud mode:** no local hardware yet, so the brain runs in the cloud for now, with **Groq as the only model backend**, and the private-data rule is temporarily relaxed (see Interim cloud mode).
- **Build notes added:** Expo dev build, Usage Access permission, Tailscale HTTPS certificates.

## Overview

ASH is a voice-first personal assistant that listens, remembers what matters, and reminds you before things slip. v1 is software only: an Android app talking to a brain on Meji's own machine (in the cloud for now, see Interim cloud mode). Glasses, ring and wristband come later as extra clients of the same brain.

**v1 goal:** say something to ASH (or let her overhear it), and days later she surfaces the right promise, person or detail at the right moment.

**How to use this spec with the coding assistant:** the assistant scaffolds the project, boilerplate and integrations. Meji writes the core logic himself: the orchestrator loop, the router, the memory extractor and the proactivity scheduler. Build one milestone at a time (see Build plan).

## Decisions log

| Area | Decision |
| --- | --- |
| Name and wake word | ASH, wake word "Ash", plus follow-up mode when she senses she's being spoken to |
| Main client | Android native app (Expo / React Native, custom dev build) with an active/passive listening toggle |
| Second client | iPhone 12 PWA, active (tap-to-talk) mode only, for demos |
| Brain host | Cloud for now (interim cloud mode); Meji's own machine once the hardware exists |
| AI backends | Ollama (local) + Groq (cloud), one OpenAI-compatible client, routing between them |
| Speech-to-text | Groq Whisper in active mode; local faster-whisper in passive mode |
| Wake word | openWakeWord, running on the phone |
| Language | English only, input and output |
| Memory | Two layers: 7-day encrypted raw buffer + extracted facts (with a 90-day review rule for facts about other people) |
| Storage | SQLite for records, Chroma for vectors, all local files |
| Secrets | Locked vault for private info and other people's confidences; flagged spans are removed from the buffer |
| Proactivity | Notifications only, a day before due or earlier when you seem free |
| Busy detection | Conversation activity + phone activity; calendar later |
| v1 tools | Send messages, web search (Brave), reminders |
| Message safety | Every message is shown for confirmation before sending |
| Personality | Calm, sharp, dry wit, adapts to your mood |

## Architecture

```
 ┌──────────────────────────┐      ┌──────────────────────┐
 │ Android app (primary)    │      │ iPhone 12 PWA        │
 │ • wake word (on-device)  │      │ • tap-to-talk only   │
 │ • mic, notifications     │      │                      │
 │ • SMS, confirm sheet     │      │                      │
 │ • biometric unlock       │      │                      │
 └────────────┬─────────────┘      └──────────┬───────────┘
              │       Tailscale (HTTPS, no open ports)
              └───────────────┬───────────────┘
                              ▼
 ┌────────────────────────────────────────────────────────┐
 │ Brain (cloud for now → Meji's own machine later)       │
 │ STT → addressee check → orchestrator → router → tools  │
 │ Memory: buffer (7d, encrypted) · records (SQLite)      │
 │         vectors (Chroma) · vault (encrypted)           │
 │ Scheduler → notifications                              │
 └──────────────┬──────────────────────────┬──────────────┘
                ▼                          ▼
        Ollama (local)              Groq (cloud)
        all private data            non-private only
```

The phones capture audio and show results. All the thinking, memory and tool use happens in the brain, which picks Ollama for anything private and Groq for everything else.

## Clients

The clients are thin: they capture audio, show results and notifications, and send everything else to the brain.

**Android app (primary)**

- Expo / React Native as a **custom dev build** (not Expo Go), because it needs native modules: foreground service, background mic, SMS sending and on-device wake word. Built as an APK and installed directly. No paid account needed.
- **Active mode:** tap (or say "Ash") to talk.
- **Passive mode:** a foreground service keeps the mic on in the background, with a permanent notification while listening. It must be started while the app is open (Android 14+ rule).
- **Wake word on-device:** openWakeWord runs on the phone (ONNX runtime). Audio is only streamed to the brain after the wake word fires, or during the follow-up window.
- Receives replies, shows notifications.
- Handles on-device actions the brain asks for: send SMS, open WhatsApp with a pre-filled message, show a confirm sheet.
- Unlocks the secrets vault with a fingerprint or PIN (see Vault unlock).
- Reports phone activity for busy detection; needs the **Usage Access** permission.

**iPhone 12 PWA (secondary)**

- Added to the home screen. Active mode only, because iOS stops a PWA's mic in the background.
- Served over HTTPS using Tailscale certificates (`tailscale serve` / MagicDNS), because browsers only allow mic access on HTTPS.
- Same brain API. Used for demos and as a backup client.

## AI backends and routing

Ollama and Groq both expose OpenAI-compatible APIs with tool calling. The brain uses one client and swaps the base URL and model, so tool definitions are shared.

| Route to | When |
| --- | --- |
| Ollama (local) | Anything touching memory, the buffer, the secrets vault, people's details, passive-mode audio or the addressee check |
| Groq (cloud) | Fast general replies, web search summaries, harder reasoning with no private data, active-mode speech-to-text |
| Fallback | Groq rate-limited or offline → Ollama. Ollama too slow → Groq, but only for non-private requests |

**Router (Meji writes):** a function that takes a request and its context and returns `local` or `cloud`. Rule zero: private data never goes to the cloud.

### Interim cloud mode

There is no local hardware yet, so for now everything runs in the cloud and private data **does** leave Meji's machine. This is a known, temporary exception to rule zero, not a change to it.

- **The router is still built and still labels every request `local` or `cloud`.** A single config flag (`INTERIM_CLOUD=true`) lets `local` requests run on a cloud backend. Turning the flag off restores rule zero with no code changes.
- **Groq only:** all model calls and speech-to-text (active and passive) go to Groq. Ollama and local faster-whisper are not used until there's local hardware. Private data therefore goes to a third party, which is why the limits below matter.
- **The Ollama path is still coded and tested** against the same OpenAI-compatible client (e.g. a tiny model on any spare machine), so switching back is a config change, not a rewrite.
- **Embeddings for Chroma** run on the brain host itself (Chroma's default small CPU model), so no extra embedding service is needed.
- **Every request the flag lets through is logged** as an interim exception, so it's clear what went out.
- **Passive mode stays limited:** while the flag is on, passive listening is only tested with Meji's own voice or recorded test audio, not real conversations with other people. Overhearing other people and sending it to the cloud is the riskiest part of the whole project.
- **The vault holds test data only** while the flag is on.
- Leaving interim mode is a blocker for any real-world passive use, and for any public or commercial use.

Check Groq's current model list and rate limits before choosing models, and test tool calling on both backends early. During interim cloud mode only Groq models are in use.

## Voice pipeline

1. **Wake word "Ash" (on the phone):** custom openWakeWord model trained on Meji's voice. It needs a high confidence threshold, because a short word like "Ash" fires easily ("cash", "smash").
2. **Follow-up mode:** after ASH replies, she keeps listening for a few seconds without needing the wake word.
3. **Addressee check (local only):** in passive mode, the brain decides whether a sentence was aimed at ASH or at someone else.
   - Rules first: wake word heard, inside the follow-up window, or a sentence clearly addressed to her.
   - Only when the rules can't decide, a small local Ollama call.
   - If still unsure, she stays quiet and never jumps into your conversations.
4. **Speech-to-text:** Whisper, English only.
   - **Active mode:** Groq-hosted Whisper for speed, with local faster-whisper as a fallback.
   - **Passive mode:** local faster-whisper only. Overheard audio includes other people and never goes to the cloud.
   - Test with Meji's accent in week one.
5. **Brain:** orchestrator, router, tools, memory.
6. **Reply:** a text card in the app by default. Text-to-speech (Piper, upgradeable to Kokoro) when in active mode or when asked to speak.

## Memory system

Memory has two layers plus a vault. Everything is stored on Meji's own machine (in the cloud during interim cloud mode).

**Layer 1: raw buffer (catches what you miss)**

- Full transcript with timestamps, encrypted at rest.
- Kept for **7 days**, then deleted automatically.
- Searchable on request: "what did she say about the deadline?"
- Never contains vault material: flagged spans are moved out (see Secrets vault).

**Layer 2: long-term memory (what matters)**

- The **extractor (Meji writes)** reads new buffer text and pulls out facts, each linked to the moment it came from.
- "Ash, remember that" saves something directly.
- **90-day rule:** facts about other people who haven't come up in 90 days are flagged for review. Meji keeps or drops them; anything left unreviewed expires.

| Record | Holds |
| --- | --- |
| Person | Name, how you know them, details, history, open loops, last mentioned |
| Commitment | Who promised what, to whom, due date, status |
| Event | What happened, when, who was there |
| Fact | Numbers, preferences, anything else worth keeping |

Every record and embedding stores a link to its source (buffer span or direct save), so it can be traced and deleted.

**Storage:** SQLite for the records above, Chroma for the vector store. Both are local files and can be encrypted at rest.

**Secrets vault**

- Holds Meji's private info and other people's confidences. Each confidence is tagged with who said it.
- Flagged by Meji ("keep that private") or by the extractor when it hears cues like "don't tell anyone".
- **On flagging, the transcript span is moved from the buffer into the vault**, so a buffer search can't surface it.
- Never spoken aloud or shown unless Meji asks *and* unlocks with fingerprint/PIN (later: the ring).
- Never used by proactivity. Never routed to Groq.

**Vault unlock**

1. Meji asks for a vault item.
2. The brain asks the phone for a biometric/PIN check.
3. On success, the phone requests a token; the brain issues a signed token valid for **~60 seconds and one request**.
4. The brain only releases vault content against a valid, unused token.

**Forget command**

- "Ash, forget that" means **the last item ASH saved or quoted**. ASH says what she's about to delete.
- Deletion **cascades**: the buffer span, any records, embeddings and commitments derived from it, and the vault entry if there is one.
- Works everywhere: buffer, memory and vault.

## Proactivity and notifications

ASH speaks first only through phone notifications, never out loud.

**When she notifies**

- A day before anything is due: your promises, others' promises to you, tasks, deadlines.
- Earlier than that if she detects you're free, so you get the nudge when you can act on it.
- At the due time if it's still open.

**How she knows you're free (v1)**

- Conversation activity: the buffer has been quiet for **2 minutes**.
- Phone activity: screen on and idle browsing, not in a call (via Usage Access).
- Later: read-only calendar gaps.

**Scheduler (Meji writes):** checks open commitments regularly, applies the timing rules above, and sends the notification. It never includes vault items.

## v1 tools

Each tool is a small, self-contained plugin with a name, description and input schema the model can call. MCP servers are a good fit.

| Tool | How it works | Confirm first? |
| --- | --- | --- |
| Send SMS | Sent directly from the Android app (SMS permission) | Yes |
| Send email | Gmail API | Yes |
| WhatsApp message | ASH drafts it, opens WhatsApp pre-filled, Meji taps send. No unofficial bots, because they risk a number ban | You send it yourself |
| Web search | Brave Search API (free tier), summarised via Groq | No |
| Reminders | Stored as commitments, fired by the scheduler, shown as notifications | No |

The confirm sheet shows recipient and text, with Send / Edit / Cancel. A misheard name must never message the wrong person.

## Personality

ASH is calm and sharp, with dry wit. She's helpful first, and the charm sits on top. She reads Meji's mood from his words and tone and adjusts:

| Mood | How ASH responds |
| --- | --- |
| Rushed | Short, straight to the point |
| Relaxed | Playful, some banter |
| Stressed | Gentle, no jokes, just help |
| Serious topic | Plain and clear |

She never fakes emotion or overdoes the personality. She refers to herself as ASH. All of this lives in one system prompt file, so it's easy to tune.

## Privacy and safety

ASH hears other people, so these rules are hard requirements, not nice-to-haves.

- **Visible listening:** the passive-mode notification is always on while the mic is live.
- **Minimal capture:** the wake word runs on the phone; audio only leaves the phone after "Ash" or in the follow-up window.
- **Local by default:** the brain runs on Meji's own machine (except in interim cloud mode, see above). The buffer, memory and vault stay there. Private data, passive-mode audio and the addressee check are never routed to Groq.
- **Encryption:** the buffer, records and vault are encrypted at rest. Brain access is only over Tailscale (HTTPS), with no open ports.
- **Auto-delete:** the raw buffer is deleted after 7 days. Facts about other people are reviewed or expire after 90 days without mention.
- **Vault isolation:** secret spans are removed from the buffer; vault content needs a fresh biometric token.
- **Forget on demand:** "Ash, forget that" works everywhere and cascades to derived data.
- **Confirm before acting:** no message is sent without Meji's OK.
- **Legal check:** Nigeria's Data Protection Act 2023 covers recording and processing other people's data. Get a lawyer's view before any public or commercial use, including on long-term retention of facts about other people.

## Build plan

Each milestone ends with something working that you can test. Finish one before starting the next.

1. **Brain skeleton:** a terminal chat with Ollama and Groq behind one client. *Meji: router.*
2. **Tool calling:** a reminders tool and web search (Brave) working end to end. *Meji: orchestrator loop.*
3. **Memory v1:** the buffer store, the extractor, and person/commitment records in SQLite + Chroma, with source links. Test it by typing transcripts. *Meji: extractor.*
4. **Scheduler:** due-date and free-time notifications (to the terminal or a test push). *Meji: scheduler.*
5. **Android app, active mode:** custom dev build, tap to talk, Groq Whisper, replies, notifications, over Tailscale.
6. **Passive mode:** foreground service, on-device wake word "Ash", follow-up mode, local faster-whisper, addressee check.
7. **Messaging:** SMS, email and WhatsApp pre-fill with the confirm sheet.
8. **Vault and forget:** biometric unlock with signed tokens, secret flagging with buffer removal, the cascading forget command, the 90-day review.
9. **Personality pass:** tune the prompt, mood adaptation, TTS voice.
10. **iPhone PWA:** active-mode client for demos, served over Tailscale HTTPS.

**Split of work:** the coding assistant does project setup, API clients, the Expo app shell, the foreground service, the database schema, Tailscale and config. Meji writes the four core pieces marked above and reviews everything else.

## Out of scope and open questions

**Not in v1:** glasses, ring and wristband; Yoruba and pidgin; calendar; smart home; funding.

**Settled in v1.1**

- [x] Where does the brain run: in the cloud for now (interim cloud mode); Meji's own machine once the hardware exists.
- [x] Interim model backend: Groq only.
- [x] How quiet counts as "free": 2 minutes of silence.
- [x] Which database: SQLite for records, Chroma for vectors.
- [x] Which web search API: Brave (free tier).

**Still open**

- [ ] Local hardware: what machine replaces the cloud, and when? Its GPU and RAM decide which Ollama models are realistic.
- [ ] Where does the brain process itself run during interim cloud mode (which cloud host)?
- [ ] Which Groq and Ollama models? Pick them after testing tool calling.
- [ ] How long is the follow-up window after a reply (seconds)?
