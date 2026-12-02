# What you need to connect

In order. Items 1–3 get ASH talking; the rest switch on features.

## 1. Groq API key (required)
- Create a key at console.groq.com → API Keys.
- `.env`: `ASH_GROQ_API_KEY=gsk_...`
- Check the current model list and limits, then set if needed: `ASH_GROQ_MODEL`, `ASH_GROQ_FAST_MODEL`,
  `ASH_GROQ_STT_MODEL`. Defaults: `llama-3.3-70b-versatile`, `llama-3.1-8b-instant`, `whisper-large-v3-turbo`.
- First test: `ash chat -v`, then ask for a reminder. If tool calling misbehaves, try another model.

## 2. Secrets (required)
- `ash keygen --write .env` adds:
  - `ASH_MASTER_KEY`: encrypts everything at rest. **Back it up somewhere safe.** Lose it and the data is unreadable.
  - `ASH_API_TOKEN`: every client sends this.
  - `ASH_VAULT_DEVICE_SECRET`: pasted once into the Android app, stored behind your fingerprint.

## 3. A cloud host for the brain (required, your choice)
Any small Linux VM or container host that can run Docker and keep a volume. 1 vCPU / 1 GB RAM is enough while
Groq does the model work.
- `cd deploy && cp ../brain/.env.example .env`, fill it in.
- Add a Tailscale auth key (step 4) as `TS_AUTHKEY=` in the same `.env`.
- `docker compose up -d --build`.
- No ports are opened. The brain is only reachable on your tailnet.

## 4. Tailscale (required for phones)
- Create a tailnet (free) at tailscale.com and install Tailscale on the Android phone and the iPhone.
- Admin console → DNS: turn on **MagicDNS** and **HTTPS certificates** (the PWA needs HTTPS for the mic).
- Settings → Keys → generate an auth key (reusable off, ephemeral off) → `TS_AUTHKEY`.
- The brain appears as `https://ash.<your-tailnet>.ts.net`. Use that URL in the app and the PWA.

## 5. Brave Search (for web search)
- api-dashboard.search.brave.com → free plan → API key.
- `.env`: `ASH_BRAVE_API_KEY=...`

## 6. Android app (build it)
This sandbox couldn't reach Google's Android SDK host, so the APK is built on your side, by either route:
- **EAS (cloud, free tier):** `cd mobile && npm install && npx eas-cli@latest login && npm run build:apk`.
  The first build asks to create an EAS project. Download the APK and install it.
- **Local:** install Android Studio, then `cd mobile && npm install && npx expo run:android` with the phone plugged in.

Then on the phone:
- Settings tab → brain URL + API token → Save & test.
- Paste the vault secret → Save (it asks for your fingerprint).
- **Usage access** → allow ASH (for "are you free?" detection).
- **Sync contacts** (so "text Tunde" resolves the right Tunde).
- Allow notifications, microphone and SMS when asked.

## 7. Gmail (optional, for "email X")
1. console.cloud.google.com → new project → enable the **Gmail API**.
2. OAuth consent screen: External, add yourself as a test user, scope `https://www.googleapis.com/auth/gmail.send`.
3. Credentials → OAuth client ID → Desktop app → note client ID and secret.
4. Get a refresh token once, for example with Google's OAuth Playground (gear icon → use your own client
   credentials → scope `gmail.send` → authorize → exchange code → copy the refresh token).
5. `.env`: `ASH_GMAIL_CLIENT_ID`, `ASH_GMAIL_CLIENT_SECRET`, `ASH_GMAIL_REFRESH_TOKEN`, `ASH_GMAIL_SENDER`.

## 8. Push notifications when the app is closed (optional)
The live connection covers notifications while the app (or passive mode) is running. For closed-app delivery:
- **Expo push:** link the app to an EAS project (`extra.eas.projectId` in `mobile/app.json`) and upload Firebase
  (FCM) credentials in EAS. Pushes only say "You have a reminder" unless `ASH_PUSH_CONTENT=full`.
- **or ntfy:** install the ntfy app, subscribe to a long random topic, set `ASH_NTFY_URL=https://ntfy.sh/<topic>`.

## 9. Wake word model (later: needed to leave interim mode)
Passive mode currently sends every speech segment to the brain, which checks for "Ash" in the transcript.
To keep audio on the phone until "Ash" is heard:
1. Train a custom openWakeWord model for "Ash" (their training notebook; record 50–100 samples of your voice,
   plus negatives like "cash", "smash", "ask").
2. Add `onnxruntime-react-native` to the app and implement `WakeWordDetector` in
   `mobile/src/voice/wakeword.ts` (melspectrogram → embedding → your model, on 16 kHz frames).
3. Set a high threshold. Only segments where it fires (or inside the follow-up window) are uploaded.

## 10. Local models (later: leaving interim cloud mode)
On a machine you own: install Ollama, pull a model with tool calling (test it first), then:
`ASH_OLLAMA_ENABLED=true`, `ASH_OLLAMA_BASE_URL=http://<machine>:11434/v1`, `ASH_OLLAMA_MODEL=...`,
`pip install -e ".[local-stt]"` for faster-whisper, and finally `ASH_INTERIM_CLOUD=false`.

## Optional extras
- `pip install -e ".[vectors]"` → semantic memory search with Chroma (stores embeddings only, not text).
- `ASH_PIPER_VOICE=/path/voice.onnx` + the `piper` binary → server-side TTS (the phone speaks otherwise).
- `ASH_BACKUP_KEEP=7` → daily encrypted DB backups. Off by default: a backup keeps forgotten items until it rotates out.
