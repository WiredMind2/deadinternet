# Dead Internet

A local lab for short vertical video. It makes each video as a faceless edit or with an AI presenter, then waits for approval before a post to TikTok, Reels, or YouTube Shorts. Each video is an experiment. Revenue and clicks are the score. Views are a clue.

## Run

```powershell
python -m pip install -e ".[dev]"
python -m pytest
python -m deadinternet
```

The dashboard is in `web/`. CI runs the backend suite and the dashboard build. Coverage on the `deadinternet` package must stay at 85% or higher. The API listens on `127.0.0.1:8000`. Avatar renders need `AVATAR_API_KEY`. Faceless renders need `ffmpeg` on `PATH`.

### Backup and export

`data/` holds the only copy of the lab, so back it up: `python -m deadinternet --backup`
snapshots the database (via sqlite's backup API, so the copy is consistent while the
servers run) and the media tree into `data/backups/deadinternet-<timestamp>/`, keeping
the newest 14. `GET /export` on the admin API returns every table as one JSON document
a fresh lab could be rebuilt from. Both refuse loudly when `data/deadinternet.sqlite`
is missing instead of writing an empty-looking backup.

### Dashboard

```powershell
cd web
npm ci
npm run dev
```

Then open the printed `localhost` URL. `npm ci` is required once per clone: a stale or
partial `node_modules` makes `vite` fail with "'vite' is not recognized". The dev server
binds `localhost`, not `127.0.0.1`, and proxies API calls to the backend.

### Faceless TTS

Faceless renders speak each storyboard beat through a local TTS command. Set
`DEADINTERNET_TTS_COMMAND` to a command that reads the spoken line on stdin and
writes WAV bytes on stdout (anything ffprobe can measure works too). The command
runs through the system shell once per beat, bounded by the same 10-minute
timeout as ffmpeg; a non-zero exit, an empty stdout, or a timeout lands the
render in `render_failed` naming the command. `DEADINTERNET_TTS_COMMAND` wins
over `DEADINTERNET_TTS_API_KEY` — a key alone still has no wired provider, and
with neither set the render fails naming the TTS environment.

Windows voices: PowerShell + System.Speech (verified end to end on this
machine, including accented text — the synthesizer needs a seekable stream, so
it writes into a `MemoryStream` that is then dumped to stdout, and stdin is
decoded as UTF-8 explicitly: plain `[Console]::In` would use the console code
page and garble accents):

```powershell
$env:DEADINTERNET_TTS_COMMAND = 'powershell -NoProfile -Command "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $m = New-Object System.IO.MemoryStream; $s.SetOutputToWaveStream($m); $t = [System.IO.StreamReader]::new([System.Console]::OpenStandardInput(), [System.Text.Encoding]::UTF8).ReadToEnd(); $s.Speak($t); $s.Dispose(); [Console]::OpenStandardOutput().Write($m.ToArray(), 0, $m.Length)"'
```

espeak-ng: per its man page, `--stdin` reads the text from stdin and `--stdout`
writes WAV to stdout, so no `/dev/stdout` trick is needed (`/dev/stdout` is not
portable to Windows). Not exercised on this machine:

```powershell
$env:DEADINTERNET_TTS_COMMAND = 'espeak-ng --stdin --stdout -v en-us'
```

Piper: per the maintained [piper1-gpl CLI](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md),
`-m` picks the voice and `-f -` writes a complete WAV file to stdout. Not
exercised on this machine:

```powershell
$env:DEADINTERNET_TTS_COMMAND = 'piper -m en_US-lessac-medium.onnx -f -'
```

### Known issue: Python 3.14 and langchain

On Python 3.14 the suite passes but `langchain-core` warns that its Pydantic V1 shim
"isn't compatible with Python 3.14 or greater". The live suggest agent boots and its
offline tests pass, but a real model call on 3.14 is unverified. Treat 3.12 or 3.13 as
the safe interpreters for live `Suggest` until langchain drops the shim.
