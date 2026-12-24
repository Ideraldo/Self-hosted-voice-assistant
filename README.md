# Ideraldinho: a self-hosted voice assistant

A small box on my desk that answers to its own name, in Brazilian Portuguese and
in my own voice. It started as a replacement for a bedroom Alexa.

The box is an ESP32-S3 with a 2.16" screen, two microphones and a speaker. It
hears its name, records, plays the answer and draws a face. Everything heavier
(speech to text, the language model, the voice, the secrets) runs in **my own
gateway**, a container on a small VPS. A phone can talk to the same gateway from
a web page.

Two rules have held since the first commit: **the device and the gateway are
separate processes that only share a message contract**, and **alarms and timers
always run on the device**, so they ring with the internet down.

## Architecture

<img src="docs/img/arquitetura-alto-nivel.en.svg" alt="High-level architecture: the desk box sends the recorded voice to the gateway and gets text back, talks over a text-only WebSocket, and gets each sentence back as audio. The gateway reaches Claude Haiku, Spotify, a finance app over MCP, the weather and web search. A phone uses the same three endpoints." width="100%">

One turn, from top to bottom:

1. The box hears "Ideraldinho". **No audio leaves it before that**: the wake word
   runs on the chip. A tap on the screen works too.
2. It records until you stop talking and sends the audio to `/stt`. Text comes
   back.
3. The text goes over the WebSocket. The model answers, or picks a tool, and
   **code runs the tool**. A timer goes back down the same wire, because the box
   is what keeps it.
4. Each sentence goes to `/tts` as soon as it is written, and plays while the next
   one downloads.

Audio goes to my gateway and nowhere else. Outside services only ever get text:
the transcription and the voice are both mine.

<details>
<summary>The detailed view: every module on both sides</summary>

The subtitle of each card is the file it lives in. Black arrows are local calls or
plain HTTPS, blue crosses the network between the box and the gateway, purple is
MCP, and dashed is optional.

**The desk box** ([`firmware/`](firmware)):

<img src="docs/img/arquitetura-caixinha.en.svg" alt="The modules of the firmware: microphones, wake word, end of speech, turn loop, face, timers and alarms kept in flash, the single way out to the gateway, reply voice, speaker, battery and buttons, first setup and self-update" width="100%">

**The gateway** ([`gateway/`](gateway)):

<img src="docs/img/arquitetura-gateway.en.svg" alt="The modules of the gateway: the Session with its history and timings, the LLM provider with an optional fallback, speech to text, text to speech, and the schedule, music, search, weather and finance tools with the outside service each one reaches" width="100%">

**Where it runs:**

<img src="docs/img/implantacao.en.svg" alt="Deployment: at home, the desk box, a phone and an Echo or PC for music; on the VPS, Caddy in front of the gateway container and a volume with tokens, voices and models; GitHub publishes the firmware the box updates itself from" width="100%">

</details>

More diagrams, such as one turn end to end, the wire protocol, the tool loop and
what happens when the connection drops, are in
[`docs/arquitetura.md`](docs/arquitetura.md).

## What it does

| | How it works | Read more |
|---|---|---|
| Answers to its name | "Ideraldinho", detected on the chip. A button switches to tap only | [firmware](docs/firmware.md#atender-pelo-nome) |
| Talks like a person | Claude Haiku with a personality; the microphone reopens when it asks something | [gateway](docs/gateway-e-modelo.md) |
| Timers, alarms, reminders | understood by the model, kept and rung by the box, repeating ones included | [firmware](docs/firmware.md#timer-alarme-e-lembrete) |
| Music | Spotify by artist, album, playlist or song. It plays on an Echo, a PC or a phone, not on the box | [spotify](docs/spotify.md) |
| Money | answers questions about my finance app and logs an expense. Nothing is written without a spoken "yes" to the amount read back | [next steps](docs/proximos-passos.md) |
| Weather, date and time | Open-Meteo, no key needed | [gateway](docs/gateway-e-modelo.md) |
| Web search | DuckDuckGo or Brave. The free one sometimes refuses a datacenter address | [gateway](docs/gateway-e-modelo.md) |
| A face | eyes and mouth on the whole screen, one color per state | [firmware](docs/firmware.md#uso) |
| Updates itself | "Ideraldinho, se atualiza" pulls the firmware CI published, and rolls back if it fails | [firmware](docs/firmware.md#atualizar-pelo-wi-fi) |

## Documentation

Start here, then follow the topic:

| Document | What it holds |
|---|---|
| [`docs/ultraplan-v3-assistente-voz-portatil.md`](docs/ultraplan-v3-assistente-voz-portatil.md) | the specification, never rewritten |
| [`docs/decisions.md`](docs/decisions.md) | where the build diverged from it, and why |
| [`docs/diario-de-bordo.md`](docs/diario-de-bordo.md) | the narrative: doubts, attempts, what broke |
| [`docs/repository-structure.md`](docs/repository-structure.md) | what each folder is for |
| [`docs/firmware.md`](docs/firmware.md) | the desk box (ESP32-S3): what to buy, flashing, first setup, buttons, what went wrong |
| [`docs/arquitetura.md`](docs/arquitetura.md) | the whole application in diagrams: modules, a turn, the protocol, deployment |
| [`docs/proximos-passos.md`](docs/proximos-passos.md) | the work queue: what comes next, and what waits for a decision |

Per topic:

| Topic | Document |
|---|---|
| Offline timers, alarms, the intent router | [`docs/nivel-0-offline.md`](docs/nivel-0-offline.md) |
| Gateway, container, model choice, web search | [`docs/gateway-e-modelo.md`](docs/gateway-e-modelo.md) |
| Observability, LLM costs and evals: a study guide | [`docs/observabilidade.md`](docs/observabilidade.md) |
| The web client: talking to it from a phone or a browser | [`docs/cliente-web.md`](docs/cliente-web.md) |
| Deploying the gateway to a VPS: TLS, token, DNS, firewall | [`docs/deploy-vps.md`](docs/deploy-vps.md) |
| Music: `tipo`, playlists, devices, scopes | [`docs/spotify.md`](docs/spotify.md) |
| Wake word: threshold, training, results | [`docs/wake-word.md`](docs/wake-word.md) |
| The face: themes, states, cost | [`docs/rosto.md`](docs/rosto.md) |
| Voice, speaker recognition, fine-tuning | [`docs/voz-e-locutor.md`](docs/voz-e-locutor.md) |
| Measured STT/TTS numbers | [`lab/RESULTS.md`](lab/RESULTS.md) |
| Every bench command and flag | [`lab/docs/comandos.md`](lab/docs/comandos.md) |

The docs are in Portuguese; the code, the folder names and this page are in
English.

## Layout

```
firmware/    the desk box: C on ESP-IDF, for the Waveshare ESP32-S3-Touch-AMOLED-2.16
  main/          wake word, recording, playback, face, timers, self-update
  simulador/     draws the same face on a PC, as GIFs
gateway/     the server, in Docker on a VPS
  api/           WebSocket, token auth, the turn loop
  llm/           one interface: Anthropic, OpenAI-compatible, Ollama, fallback
  stt/  tts/     faster-whisper and Piper, for clients that cannot run them
  tools/         music, finances (MCP), search, weather; schedules are only declared
  conversation/  personality, history and context assembly
  web/           the page the phone opens at /app
  data/          tokens, voices and models, gitignored
device/      the first client: a PC with a microphone, everything offline but the LLM
common/      shared message schemas: the contract, never logic
lab/         benches and training: STT, TTS, LLM, wake word, my voice (not production)
scripts/     dev tools
docs/        the plan, the decision log, the diary, the topic guides
```

`docs/repository-structure.md` explains why each boundary is where it is.

## Running your own

**The real thing: a VPS and a box.**

1. Put the gateway on a server with
   [`docs/deploy-vps.md`](docs/deploy-vps.md). You need a domain and one LLM key.
   1 vCPU and 4 GB are enough.
2. Open `https://your-domain/app` on a phone and talk to it. No hardware needed so
   far.
3. Buy the board and flash the published binary with
   [`docs/firmware.md`](docs/firmware.md). Wi-Fi, address and token go in through
   a setup page on the box, never in the binary.

Music and finances are optional, and each needs one authorisation step. Without
it, the model is never told the tool exists.

**On one PC, for development.** `device/` is a complete client that transcribes
and speaks locally, so only text leaves it. With Ollama, nothing leaves the
machine at all.

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3:8b                                    # the LLM the .env points at

ollama serve                                            # or the Ollama app
.\.venv\Scripts\python.exe -m uvicorn gateway.main:app  # terminal 2
.\.venv\Scripts\python.exe -m device.main               # terminal 3
```

| Flag | What it does |
|---|---|
| `--text` | keyboard instead of microphone, and no STT loaded |
| `--verbose` | prints what was heard and how long each stage took |
| `--rosto` | opens the face in a browser too |

`--text` is the first debugging move: if the answer is wrong with typed input, the
problem is not the microphone. `AUDIO_INPUT_DEVICE` picks the microphone (a name
fragment is enough). `.env.example` documents every variable.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

They need no microphone, model or network. The parts of the firmware that are pure
arithmetic (end of speech, wake word, schedule, audio compression) are compiled and
tested on the PC too. CI runs the suite, boots the production compose, and builds
the firmware; on `main` it also publishes the binary the box updates from.

How well it **talks** is a separate question. `lab/run_conversa.py` runs whole
conversations against the real model and flags silly refusals, long answers and
missing facts.

## What comes next

- **Web search that always works**, with a Brave key.
- **A wake word trained on more voices**, measured in a real room for false
  positives per hour.
- **Translator mode**: speak Portuguese, have it speak English or Chinese, and the
  reverse. The candidate is opus-mt on CTranslate2.

The full queue is in [`docs/proximos-passos.md`](docs/proximos-passos.md).
