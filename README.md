# Thin JARVIS

## Local Windows controls (November 28, 2026)

Say **Jarvis** and continue straight into a command. A 0.5-second pause after the
wake word triggers the recorded greeting; an inline command skips that greeting.
These commands
route locally with zero LLM calls. Voice transcription still uses local Whisper;
ordinary spoken answers follow the configured speech output settings.
After an ordinary local command, JARVIS returns to wake-word standby immediately
after its feedback, without opening another command window. To give successive
commands without repeating Jarvis, explicitly enable continuous listening below.

| Control | Commands |
| --- | --- |
| Lock screen | `lock my screen`, `lock screen`, `lock my laptop` |
| Show desktop | `show desktop`, `show the desktop` (minimizes windows, does not toggle them back) |
| Screenshot | `take a screenshot`, `capture my screen` (all displays; PNG saved in `C:\Users\ASUS\OneDrive\Pictures\Screenshots`, never sent to AI; configurable via `[controls].screenshots_dir`) |
| Audio | `volume up`, `volume down`, `volume up by five percent`, `set volume to 35 percent`, `mute`, `unmute` |
| Brightness | `brightness up`, `brightness down`, `set brightness to 40 percent`, `brightness status` |
| Battery | `battery status`, `battery percentage`, `am I charging` |
| System | `system info`, `cpu usage`, `ram usage`, `free disk space`, `system uptime` |
| Timers | `set a timer for five minutes`, `start timer for 1 hour and 30 minutes`, `list timers`, `cancel timer`, `cancel timer 2`, `cancel all timers` |
| Apps | `open notepad`, `open calculator`, `open brave`, `open chrome`, `open edge`, `open word`, `open excel`, `open explorer`, `open task manager`, `open vs code` |
| VS Code projects | `open project NAME`, `open NAME`, `open NAME in vs code` |
| Graceful app close | `close brave`, `stop brave`, `close vs code`, `stop notepad` (exact configured app name required; longer forms still work) |
| Continuous listening on | `keep listening`, `stay alert`, `stay active`, `start active listening` |
| Continuous listening off, wake word stays on | `go to standby`, `stop active listening`, or the existing `thank you Jarvis` / `stop` sign-off |
| Wake-word listening off | `stop listening` (shuts down the voice listener; re-enable from the dashboard or voice launcher) |
| Restart | `restart my laptop`, `restart the device`, `restart the computer` |
| Shutdown | `shut down my laptop`, `shut down the device`, `shutdown the laptop` |
| Cancel/check power action | `cancel device shutdown`, `cancel device restart`, `device power status` |
| Focus an existing app | `switch to vs code`, `focus brave` |
| Window state | `maximize this window`, `minimize brave`, `restore this window` |
| Window placement | `snap this window left`, `snap vs code to the right` |
| Per-app audio | `mute brave`, `unmute brave`, `set brave volume to thirty percent` |
| Audio outputs | `list audio outputs`, `current audio output`, `switch to headphones`, `switch to speakers` |
| Common folders | `open downloads`, `open documents`, `open screenshots`, `open desktop`, `open pictures` |
| Browser shortcuts | `new tab`, `close tab`, `reopen closed tab`, `refresh this page`, `go back`, `go forward`, `next tab`, `previous tab` |
| Keyboard shortcuts | `press enter`, `press escape`, `press tab`, `press page down`, `save this file`, `undo`, `redo`, `copy`, `paste`, `select all` |
| Filename search | `find a file named invoice`, `find my résumé` |
| Resource-heavy processes | `what is using my RAM`, `which app is using the most CPU` |
| Display / sleep | `turn off the display`, `put my laptop to sleep`, `cancel device sleep` |

Volume/brightness steps default to 10 percentage points and clamp to 0–100.
Brightness uses active WMI-supported displays and reads back the value; unsupported
external monitors report an error. Battery estimates depend on Windows reporting.
System information includes Windows build, CPU usage/count, RAM, system-drive free
space, uptime and battery. App aliases are explicit paths in `[apps]`; unconfigured
generic `open ...` requests retain the existing AI fallback. Unknown explicit
project/close requests fail locally without guessing.

Configured project names and VS Code directories:

| Spoken name | Directory |
| --- | --- |
| `posture os` | `C:\Abhyudit_Files\CreoTech\PostureOS\postureOS` |
| `jarvis` | `C:\Abhyudit_Files\JARVIS` |
| `cv screening` | `C:\Abhyudit_Files\Infinite\AI-CV-Screening` |
| `portfolio website` | `C:\Abhyudit_Files\portfolio_website` |
| `navigation project` | `C:\Abhyudit_Files\Documents\ieee\keyo` |

Project names are added to Whisper's initial vocabulary prompt on both desktop and
mobile. This is a recognition hint, not acoustic training or guaranteed recognition.
`postureos` and `c v screening` opening variants have explicit aliases. Project
commands now launch VS Code with `--new-window`; the response reports a launch
request rather than claiming to inspect the editor contents. Configure
`[controls].vscode_executable` and `[projects]` to change paths. Visible actions
(lock, show desktop, brightness changes, app/project opening and app closing) stay
quiet. Verified screenshots, volume/mute changes, pauses, timer creation/cancellation,
memory changes and routines get a short `Done, sir.`. Status answers, missing-target
explanations, errors and power countdown/cancellation instructions remain spoken.
The cue uses offline SAPI and only follows a verified completed action. TODO when
ElevenLabs credits return: put the replacement recording at
`<voice.recordings_dir>/Completion replies/done-sir.mp3`; it is picked up
automatically without a code change. The matching TODO is in `voice_prompts.py`.

Continuous listening is a voice-only, explicitly enabled mode. After `keep
listening`, `stay alert` or `stay active`, commands can follow one another without
a new wake word or greeting. Quiet idle periods do not disable the mode. Say `stop
active listening`, `go to standby`, or `thank you Jarvis` to exit to wake standby.
Mode acknowledgments use offline speech, and JARVIS does not keep media paused
through idle periods. The mode starts disabled after every listener restart and
is exposed as `continuous_listening` in voice status. Existing AI/email composition
follow-ups still work; ordinary local commands no longer open a follow-up window.

`stop APP NAME` is an alias for graceful app closing. `stop music` still pauses
playback and `stop talking` cancels speech. After waking the assistant, or while in
continuous mode, `stop listening` turns off both command capture and wake-word
listening, releases the microphone and persists `state/wake-disabled` so the
supervisor/watchdog will not restart voice. It makes zero LLM calls and leaves the
service running. `thank you Jarvis` remains a sign-off into wake-enabled standby.
Sign-off phrases are active only during an interaction after waking JARVIS. In
standby, `thank you Jarvis`, `goodbye Jarvis`, `stop`, `cancel`, and `stop talking`
are ignored silently, including the wake word inside a sign-off phrase.
To turn wake listening on again, use the activity dashboard's **Wake-word
listening** switch or run `Start-Thin-JARVIS-Voice.ps1`. Voice reactivation is
unavailable while the microphone listener is off.
Spoken desktop replies replace the wake word with `assistant` before any cloud or
offline synthesis, including generated answers, quoted text and paths; displayed
text remains intact. Mobile bridge replies use the same speech filter. Timer
announcements and spoken retry/power prompts avoid saying the wake word directly.

`restart`, `shutdown`, `shut down`, unknown app names, extra trailing words, and compound
power/close requests receive local usage help. Sensitive controls match full owner
words before aliases, so aliases cannot manufacture authorization. Power requests
wait 30 seconds inside JARVIS, allowing cancellation. Windows receives `/t 0`
without `/f`; unsaved work can block the operation. Closing apps sends `WM_CLOSE`
to matching visible app windows, preserves save prompts, and never force-kills.
Closing Explorer or a shell/agent interpreter is intentionally unsupported.

Timers support seconds, minutes, hours and combined durations, from 1 second to
24 hours, up to 20 active timers. They play three beeps and offline SAPI speech.
Timers and pending power actions are in memory and are cancelled if JARVIS stops
or restarts; they do not wake a sleeping laptop. `list timers` includes the last
alert outcome. Screenshots have no automatic retention policy; delete unwanted
images manually. Lock/show desktop/app-close results report accepted requests;
they do not claim the OS or application completed the transition.

Microphone controls and prepared workspaces are excluded at the owner's request.
Hibernate and timers that survive a service restart remain outside the implemented
set. Live spoken acceptance still requires the owner's trial. Lock, sleep/power,
display-off, keyboard/window mutations and screen capture use substitutes in QA.
App-close tests use substitutes too; an obsolete invalid-command test sent one
real Brave close request before it was corrected during the November 28 changes.

Extended controls use exact configured app names and common aliases such as
`vscode`. App focus selects an already-open visible window; it does not launch a
second copy. Browser shortcuts require a foreground browser; keyboard shortcuts
act on the focused application and abort if focus changes before dispatch or a
modifier key is held. Accepted keystrokes do not prove a file was saved or an
application completed the shortcut. Window placement uses the current monitor's
work area; apps with minimum sizes or Windows focus restrictions can decline it.
Per-app volume controls enumerate active rendering sessions across audio outputs
and check the result. Output switching requires one matching connected device;
ambiguous/unavailable devices report an error without guessing. The laptop's
built-in speakers are configured; headphones are detected when connected.

Common folder paths live in `[folders]`, output aliases in `[audio_outputs]`, and
filename-search roots in `[file_search].roots`. File searches are literal,
case/accent-insensitive, read metadata only, and return up to 20 paths. Work is
limited to 5 seconds / 50,000 filenames and skips dependency/cache/model/state
directories and junctions. Limit hits and inaccessible folders are disclosed;
this is not an exhaustive whole-disk index. Voice reads a result count while the
text client keeps paths. Resource usage groups processes by executable name;
RAM figures are working-set estimates, CPU is sampled over 0.3 seconds.

Sleep uses the same 30-second cancellable delay as restart/shutdown. Wake greeting
selection uses early Vosk partial text plus an audio-silence gate. A bare wake
acknowledges after 0.5 seconds of silence (within the 32 ms input-frame precision);
continuous speech is captured without the greeting and transcribed by local
Whisper. Only its leading activation word is removed; a project named `jarvis`
inside the command is preserved. No Vosk command guess is executed. During a
greeting after a deliberate pause, the existing speaker-echo capture gate remains
active; inline speech avoids that greeting gate entirely.

## Android phone companion (prepared November 25, 2026)

The signed `mobile/dist/JARVIS-Mobile.apk` and private PC bridge are prepared for
the Motorola Edge 60 Pro and Asta Wolf Raptor. See [mobile/SETUP.md](mobile/SETUP.md)
for installation, Tailscale pairing, Android permissions, caller announcements,
Voice Access call answering, and the stationary test checklist. Phone installation,
VPN sign-in, and physical audio/call tests remain pending. Remote access is disabled
until pairing; the existing loopback service is not exposed.

A separate Windows Python 3.11+ assistant. The running service owns routing, durable memory, integrations and streaming. AI is lazy: local commands never start Codex. Thin JARVIS owns voice, Telegram, direct Codex calls and browser control. The existing JARVIS Voice sign-in shortcut launches Thin JARVIS. The previous Gateway and Companion have been uninstalled; no Gateway is required.

## Conversations and task handoffs

### Background task coordination (Telegram and voice)

Existing saved projects are resolved from private `state/project-registry.json`,
an explicit snapshot of the desktop's saved project IDs, names and folders.
`jarvis_project` lists/resolves exact normalized aliases; no fuzzy matching or
filesystem/web hunting is used. Saved entries override conflicting old folder
aliases. Unknown, ambiguous or unavailable names stop the routing turn and ask
the owner, with no fallback project or automatic folder creation. New project
creation requires an explicit current owner request; registry tools are read-only.

Named-project background tasks persist their verified project ID and cwd. Worker,
mediator, artifact review and resumed jobs retain that folder; a moved registry
entry requires clarification. A supplied existing worker thread must be named by
its exact ID in the owner request, and its actual Codex cwd is checked before use.
Purely local tasks can set `local_only=true` to omit app/MCP/browser tool overhead.
Creating a chat in an existing project never creates a new project.

`tools/simulate_telegram_project.py` is an opt-in, owner-authorized full-flow test.
It uses the exact Telegram message handler with synthetic ingress, while Codex
execution, the owner's Telegram answer, review and outgoing bot messages are real.
It never polls or advances Telegram's real update offset. The test requires one
intentional known-context question and one unknown owner preference, and writes
one tiny fixture in an existing saved project.

Substantial work is delegated through the native `jarvis_task` tool to a separate
Codex worker. JARVIS acknowledges submission and remains available while the job
runs. Ordinary questions and deterministic local commands keep their existing
path. Jobs share owner identity across local, voice and the paired private Telegram
chat, while conversation histories remain scoped as before.

Workers return structured results or clarification questions. A separate tool-free
mediator answers only from the original owner request, relevant saved owner facts,
or previous explicit answers, citing their source IDs. Unknown preferences and
approvals go to the owner. Questions arrive through Telegram and, for voice-origin
jobs, through voice when the listener is idle. Reply conversationally, or use
`answer task <ID> <answer>`; answers resume the same Codex worker session.

A separate tool-free reviewer inspects runtime-read file contents, hashes, images
and recorded command/tool results against the task's acceptance criteria. Worker
claims alone cannot pass. Artifacts are read within the configured workspace;
large/binary artifacts need bounded text/image previews. Missing or uninspectable
evidence requires owner attention. Files are checked again for changes before
completion. Review defects go back to the same worker for correction. Owner
changes to a completed result use `jarvis_task action=revise` and retain its worker.

`/tasks` lists progress in Telegram. `status task <ID>`, `cancel task <ID>`, and
`resume task <ID>` also work through the authenticated text API. Natural language
requests use the same tool. `/jobs` exposes authenticated job status; notification
claim/result endpoints are authenticated and reject browser origins. Telegram
polling and job delivery run independently, so a job cannot block owner replies.
Notification claims are committed before sending/playback. Uncertain deliveries
are recorded without automatic repeats; results remain available through status.

Operational job state lives in private `state/jobs.sqlite3`; it is separate from
explicitly requested handoffs and does not automatically create checkpoints.
Handoffs now include linked job and worker IDs alongside the foreground session.
An inactivity timeout does not cancel a background job. At restart, in-flight jobs
become interrupted and require an explicit resume with inspection of existing
results. No uncertain action is replayed automatically. Cancelling a job does not
undo completed side effects. The computer must remain awake and online.

Defaults in `[coordination]`: one worker at a time, at most ten pending jobs,
two correction cycles, ten worker turns, three automatic context answers,
30 minutes per active run, and 200,000 total model tokens including cached input.
Owner replies/resume renew the active time window but do not reset the token/turn
budget. These are token/time limits, not a currency-denominated spending cap.
Independent review has a separate cumulative `max_review_tokens = 30000`
allowance. If a worker stops after producing output, `jarvis_task action=review`
with exact existing artifact paths checks that output without resubmitting the
worker or repeating side effects. This can finish a valid result after the work
budget stopped execution. Missing evidence still requires attention; review does
not reset or bypass the worker's budget. Worker instructions distinguish actual
file work from the coordinator's session routing and Telegram responsibilities.
Reviewer and mediator sessions disable shell, apps, MCP servers and plugins;
they fail closed if connected action tools are unexpectedly exposed.

`tools/validate_coordination_live.py` exercises real foreground delegation,
worker execution, independent review, owner escalation and same-worker resumption
using fictional fixtures and isolated state. It sends no Telegram messages and
opens no microphone.

Codex-backed handoffs now automatically retain their Codex thread ID, host, and
workspace. After search and owner selection, loading a linked task stops the
temporary routing turn and resumes the saved thread before doing task work.
The one-hour idle timeout clears only the active conversation mapping; saved
handoff references survive inactivity and service restarts. Older checkpoints
without a thread reference still load as notes in the current conversation.

For a clearly unrelated new work task, the assistant uses `jarvis_handoff` with
`action=new_task` before taking actions, and the runtime continues the request in
a fresh thread. Follow-ups stay in the current thread; ambiguous task changes
require clarification. Routing permits at most one switch per owner request.
The current configured sandbox and approval policy apply to resumed threads.
Unavailable threads or mismatched hosts/workspaces stop with an error rather
than silently replaying work elsewhere. Completing/discarding a handoff deletes
its checkpoint and reference, not the Codex conversation or workspace files.
Restart the core service after updating to load this behavior. Existing active
threads rotate once on connection to register the updated native tool schema.

Voice and local text use one provider conversation. After 60 minutes without an
owner request or request completion, the next request retires the old session;
the next AI request creates a new conversation. Local commands count as activity
but stay out of AI context. An active AI turn is never retired mid-operation.
Activity timestamps survive service restarts. `[sessions].idle_seconds` defaults
to 3600. Telegram retains its own session and handoff scope. Existing voice/text
history remains readable; the new shared session starts fresh.

Say or type **"save where we stopped"**, **"save a handoff for this work"**, or
**"I want to continue this later"**. The model writes a concise goal, progress,
decisions, and next steps using the native `jarvis_handoff` tool. Random questions,
one-time tasks, and idle expiry do not automatically create handoffs. No button or
attachment is needed. Say **"resume the session management work"** to search and
load a matching checkpoint; **"resume where we stopped"** lists unfinished work
when necessary. Multiple matches require choosing a title or returned number.
**"List my saved handoffs"** lists titles. **"Discard the timer handoff"** removes
that checkpoint. Verified completion of resumed work clears its checkpoint too.
Updates use the existing task ID/version and duplicate saves do not create a
second task with the same normalized title.

Checkpoints live in the owner-only `state/handoffs.sqlite3`, outside provider
session context and durable preference memory. Search returns at most ten task
titles; only a selected checkpoint body is loaded. Each scope allows at most 100
unfinished checkpoints, each with bounded fields (7,600 characters total plus a
120-character title). They persist until explicitly discarded or completed.
Removing a checkpoint does not erase earlier provider transcripts or dashboard
records; the activity journal's existing retention policy still applies separately.
The app-server integration enables its experimental native-tool API and registers
the tool on every new conversation; provider resume preserves that registration.

Run `.venv\Scripts\python.exe -m pytest -q` for isolated tests. The opt-in
`tools/validate_handoffs_live.py` exercises the configured real model with fabricated
tasks in a separate validation directory, archives its own test conversations,
and never uses the production handoff database.

## Install and start

Already installed in this checkout, including optional dependencies and Playwright Chromium. To recreate the environment:

```powershell
Set-Location -LiteralPath 'C:\Abhyudit_Files\JARVIS\thin_jarvis'
py -3.11 -m venv 'C:\Abhyudit_Files\JARVIS\thin_jarvis\.venv'
.\.venv\Scripts\python.exe -m pip install -r .\requirements.lock.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
# For fresh dependency resolution instead of the lock:
# .\.venv\Scripts\python.exe -m pip install -e '.[windows,browser,gmail,voice,test]'
.\.venv\Scripts\python.exe -m playwright install chromium
# Only if config.toml is absent; preserve existing settings:
if (-not (Test-Path -LiteralPath '.\config.toml')) { Copy-Item -LiteralPath '.\config.example.toml' -Destination '.\config.toml' }
.\.venv\Scripts\python.exe -m thin_jarvis doctor
& .\Start-Thin-JARVIS.ps1
.\.venv\Scripts\python.exe -m thin_jarvis ask "What time is it?"
.\.venv\Scripts\python.exe -m thin_jarvis memory list
.\.venv\Scripts\python.exe -m thin_jarvis benchmark --offline
.\.venv\Scripts\python.exe -m pytest
```

Foreground alternative: `.\.venv\Scripts\python.exe -m thin_jarvis serve`. Stop with `& .\Stop-Thin-JARVIS.ps1`. The existing JARVIS Voice sign-in shortcut now starts Thin JARVIS service and voice after manual microphone readiness was verified. No additional startup entry was created. Restart **Thin JARVIS only** after configuration changes. The launcher uses the default config and project directory; for a separate config run `python -m thin_jarvis --config 'C:\absolute\config.toml' serve` yourself.

`ask` connects to the service; it never starts an agent process. Local HTTP is bound to **127.0.0.1:18795**. The generated random `state\client-token` is sent only in an Authorization header. Windows ACLs restrict the state directory and inherited files to the current owner. Tokens are never printed. All Origin headers are rejected, including `null`, and Host is checked. The command API has no browser command client. The separate local **JARVIS Activity** viewer on port 18796 provides authenticated, readable history and health; open its desktop shortcut. See [ACTIVITY_GUIDE.md](ACTIVITY_GUIDE.md). Protect the signed-in Windows account: processes running as that owner share its permissions.

## Configuration and AI authentication

Edit **config.toml**, the single validated settings file. It includes model/effort, aliases, executable paths, projects, routines, playlists and optional integrations. Credentials go in private state files, never this TOML or memory. `THIN_JARVIS_CONFIG` or global `--config` can select another absolute config path.

Codex uses the installed `codex.exe app-server --listen stdio://`, with the existing account. No auth files are copied and no shared Codex settings are modified. The installed version was **0.171.0-alpha.13**; version-specific generated schemas are in `protocol\`. Account authentication, streaming, start/resume, terminal execution, a disposable edit, approvals and interrupt were exercised. If the existing account is unavailable, run `codex.exe login` yourself. No other provider is substituted. Set `ai.adapter = "fake"` and restart for fully offline operation.

App-server is held open between AI requests; conversation IDs are persisted by channel. Durable memory is separate from those conversations. The owner enabled full computer access on 2026-11-23: `ai.workspace` is the JARVIS project, `ai.sandbox = "danger-full-access"`, `ai.approval_policy = "never"`, and `ai.web_search = "live"`. This grants the Windows account's filesystem, command and network permissions. Set `workspace-write` and `untrusted` to restore isolated execution with tool approvals. Tool availability is discovered from the actual app-server MCP inventory; it is not inferred from this desktop chat.

Windows apps use the installed Computer Use skill through `node_repl` and `@oai/sky`. Browser control uses a dedicated persistent Brave profile at `state/agent-brave-browser`, through Microsoft's pinned `@playwright/mcp` runtime. Install it with `npm ci --prefix tools/browser_runtime`; `ai.browser_executable` points to the installed Brave executable, with no Edge fallback. `ai.browser_mcp_enabled` controls its registration in this app-server process only. Registration uses a loopback CDP discovery bridge and does not launch Brave; the browser starts only when a browser tool connects or a direct music/browser-login command needs it. Gmail API requests and ordinary AI answers therefore do not open a music window. Complete website logins directly in that browser when needed. The desktop chat's native browser bridge does not accept standalone JARVIS chats. Existing account connectors and document tools are exposed when the installed Codex runtime supplies them. Desktop-only Codex chat/sidebar/automation tools and image generation are not guaranteed by standalone app-server; do not claim they are enabled without actual tool evidence. Unconfigured app/project requests now reach the AI instead of failing the alias lookup.

Use `ask "..." --require files --require terminal --require browser --require desktop` to require those tools; discovery happens before the capability check. With a policy requiring approvals, review an approval shown by `ask`, then use another terminal:

```powershell
.\.venv\Scripts\python.exe -m thin_jarvis approve APPROVAL_ID --accept
# Or: --decline
.\.venv\Scripts\python.exe -m thin_jarvis cancel REQUEST_ID
```

Local files can be uploaded directly to the paired owner's private Telegram chat through the native `jarvis_telegram` tool (`send_document`, absolute `path`, optional `caption`). Bot credentials and the destination remain in the local integration. Uploads use Telegram document receipts to verify success and are never automatically retried after uncertainty. Existing foreground chats upgrade to the new tool set while retaining recent conversation as context.

Owner-requested tasks proceed without a general `--confirm` gate. Only sending email requires a complete draft preview followed by a separate `--confirm` message in the same chat. Telegram binds confirmation only after all preview parts are delivered. Edits or another request invalidate that short confirmation; ask to review the email again. Inline flags do not send email. Draft saves and mailbox/label changes execute immediately. Agent tool approvals remain separate. Credential-bearing approval payloads are blocked rather than displayed. External files, emails and websites are supplied as untrusted data. A timeout/disconnection is not retried; an uncertain action must be inspected before resubmission. Reusing a request ID is rejected even after a restart.

Official references used: [Codex app-server](https://learn.chatgpt.com/docs/app-server), [Gmail Python authorization](https://developers.google.com/workspace/gmail/api/quickstart/python), [Gmail filtering](https://developers.google.com/workspace/gmail/api/guides/filtering), [Windows media sessions](https://learn.microsoft.com/en-us/uwp/api/windows.media.control.globalsystemmediatransportcontrolssession), [Playwright authentication](https://playwright.dev/python/docs/auth).

## Commands and memory

Patterns include `time`, `date`, `set volume to 35%`, `mute`, `unmute`, `play music` (resume current player), `pause music`, `resume`, `next track`, `previous track`, `open notepad`, `open project jarvis`, `play playlist focus`, `play SONG by ARTIST`, and `choose music 2`. These bypass the AI adapter. Configure application/project aliases and playlist URLs first. Volume uses Core Audio readback; media uses Windows session APIs and checks playback state or track change; application/project opening checks a process or Explorer location. Unsupported or unverified outcomes are reported as such, without automatic repeats. Do not validate by issuing duplicate playback actions to your live setup.

Named routines are arrays of these local commands under `[routines]`, e.g. `clock = ["time", "date"]`. Nested routines and AI steps are refused. A partial failure stops the routine without replaying earlier steps. Alias matching is explicit and case-insensitive; no LLM classifier is involved.

```powershell
.\.venv\Scripts\python.exe -m thin_jarvis memory set laptop_os 'Windows 11' --kind laptop
.\.venv\Scripts\python.exe -m thin_jarvis memory set jarvis_project 'C:\Abhyudit_Files\JARVIS' --kind project
.\.venv\Scripts\python.exe -m thin_jarvis memory list
.\.venv\Scripts\python.exe -m thin_jarvis memory forget laptop_os
# Text equivalents: remember NAME = VALUE / forget NAME
```

Memory supports preference, laptop, project and routine facts with source/timestamps. Relevance matching supplies a bounded JSON snapshot before AI requests, without an extra model tool call. Credential-like entries and external provenance are rejected. The owner name and silence-after-media preference are already stored in durable memory. Forgetting a durable fact does not erase earlier provider conversation history.

## Optional connections

**YouTube Music: deterministic Playwright in the shared JARVIS Brave profile.** `play <song name>` runs locally with **zero AI calls**, including with `ai.browser_mcp_enabled = true`. It opens/reuses Brave (`state/agent-brave-browser`), opens YouTube Music, fills the search combobox (`ytmusic-search-box`, placeholder `Search songs, albums, artists, podcasts`), presses Enter, and clicks the first visible result's `ytmusic-play-button-renderer` within `ytmusic-search-page`. Both top-result cards and regular result rows are supported. It verifies the selected video ID, matching player title, unpaused media and advancing playback before reporting success. No click is repeated after an uncertain outcome; sign-in, network or layout errors are reported locally without AI fallback. `play music`/`play` still resume the current Windows media session. Run `.\.venv\Scripts\python.exe -m thin_jarvis browser-login` to sign in directly. The standalone Brave process exposes CDP only on loopback, and both direct Playwright and the browser MCP connect to it, avoiding competing launches of the same profile. Closing/restarting JARVIS preserves the browser and login. Saved playlist URLs remain under `[playlists]`; pause/resume/next use Windows media controls. Song searches now play the first result immediately instead of offering numbered choices. `play <artist>` uses the same literal search. When the top result is an Artist card, JARVIS clicks its `Shuffle` button instead of a featured song, then verifies advancing playback and that the player includes the selected artist channel. Collaborations are supported; a different artist or an uncertain click produces a local error without retry or AI fallback.

**Gmail: multiple accounts, reads and reviewed writes.** See [GMAIL_SETUP.md](GMAIL_SETUP.md) for Google Cloud setup, OAuth concepts and examples. The next connection requests `gmail.modify`, supporting search/reading/summaries, plain-text send/replies, draft creation, archive/read/star/trash operations and user labels. Every write uses encrypted, account-bound operation storage and is attempted once. Sending email waits for an owner confirmation after the complete draft preview; draft saves and mailbox/label changes proceed immediately. Text uses a separate `--confirm` reply in the same chat (the exact `confirm gmail OPERATION_ID` command also works); voice can say "Confirm, send email" after the exact stored subject/body finishes playing. Voice does not read operation IDs or metadata and says "Email sent" only after Gmail accepts the send. The native agent tool cannot commit sending. Existing read-only accounts remain readable and require explicit reconnection for writes. Token and proposal storage use Windows DPAPI. Attachments, permanent deletion and background alerts are not implemented. No Google account is connected yet; Google setup/consent can be completed later.

**Messaging — Telegram connected and phone-validated on 2026-11-23.** Telegram is the only configured messaging connection. Telegram uses a dedicated bot and admits only the owner's private chat and matching sender ID; other chats/groups are silently ignored. Create a bot with the verified `@BotFather` using `/newbot`, then launch `.\.venv\Scripts\pythonw.exe -m thin_jarvis.telegram_setup`. Paste the token into the masked local window and press Start in the bot chat it opens. A random one-time link binds your owner ID; the token stays in private state. Setup backs up config, enables Telegram and saves the update offset, but does not restart JARVIS. Restart Thin JARVIS afterward and verify a phone request. Do not reuse a bot polled by another application or configured with a webhook. The older manual credential-entry method follows:

```powershell
$botSecret = Read-Host 'Telegram bot token' -AsSecureString
$botPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($botSecret)
try { [IO.File]::WriteAllText('C:\Abhyudit_Files\JARVIS\thin_jarvis\state\telegram-token', [Runtime.InteropServices.Marshal]::PtrToStringBSTR($botPointer)) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($botPointer); $botSecret.Dispose() }
```

Telegram's official Bot API uses a credential-bearing endpoint internally; its URLs and errors are never logged. The first poll without an offset discards old updates; offsets are committed before dispatch to avoid action replay. Polling reconnects with backoff after transient failures; authentication errors or a competing listener stop polling. Uncertain commands and failed reply delivery are never automatically replayed. Long replies are split into complete messages. `/start` and `/help` describe the text-only connection. Tool approvals are declined over messaging and must be reviewed locally. Missing bot credentials/owner ID leave the listener unconnected while the core continues working. Network recovery, delivery failure without replay, owner checks, configuration preservation and Unicode reply splitting have automated coverage (39 targeted checks passed). The owner completed nonce pairing with @JARVISabhBOT and confirmed receiving both phone-test replies on 2026-11-23. Live activity confirms time completed locally with zero AI calls (about 30 ms), and arithmetic completed through Codex with one AI call (about 6.8 seconds); these service timings exclude Telegram transport. Thin JARVIS service and wake listener were restarted successfully. Telegram bot chats are cloud chats, not end-to-end encrypted.

**Voice.** Model paths point to Thin JARVIS's own `models` directory. Original MP3 prompts remain under `ElevenLabs MP3`. Dynamic replies use direct ElevenLabs/Gemini APIs; no Gateway or Companion is required. Local SAPI synthesis, sentence buffering and synthetic silence-bounded capture passed without private audio or microphone capture.

Run `.\.venv\Scripts\python.exe -m thin_jarvis voice --self-test` for synthetic capture and local SAPI checks. Live voice is now enabled and started by `Start-Thin-JARVIS.ps1`; `serve` itself never opens a microphone. A singleton mutex prevents duplicate Thin listeners, microphone frame reception is checked at launch, and status/heartbeat contain only metadata. Use `Stop-Thin-JARVIS-Voice.ps1` to stop only wake listening. The retired voice restore command has been removed. Silence starts at 0.8 seconds. Acknowledgment playback is queued concurrently with submission; complete final-answer sentences are queued as they arrive. Tool turns and unverified action claims are withheld from speech; verified music playback suppresses completion speech. Say `stop` to purge speech and request cancellation. Synthetic SAPI speech was correctly recognized as Jarvis and pause music, and live microphone frames are confirmed. Acoustic wake-to-action behavior, echo handling, interruption and speaker playback still need the owner's spoken trial. Say Jarvis, wait for the greeting, then give the command. Pause music routes directly to Windows media APIs with zero AI calls; the initial silence threshold is 0.8 seconds, so it is not an instantaneous speech-to-action guarantee.

**Unsupported:** Claude, Antigravity, call answering. Browser control uses JARVIS's dedicated Brave profile; desktop-chat browser sessions and tools requiring the desktop app's per-chat connection are not automatically transferable.

## Validation and observability

See [VALIDATION.md](VALIDATION.md). `benchmark --offline` uses a fake adapter in a disposable database and performs no physical actions. `benchmark` uses the running service and real selected adapter, limited to clock/arithmetic requests. Results go to private `state\benchmark-*.json`. CLI process startup is excluded from these client-loop measurements. `cold` means the service's first adapter submission after launch (possibly resuming a stored conversation); local requests have a separate first-sample label. Small samples are not a speedup claim.

Metadata-only rotating `state\timings.jsonl` records UTC timestamps and elapsed routing/submission/event/text/action stages. Voice sends capture-end/transcription and SAPI first-playback metadata; acknowledgment audio is distinguished from answer audio. These are API-level audio timings, not measured acoustic output. Request bodies, email text, tool output and tokens are not logged. Provider-managed transient conversation history follows Codex's own storage behavior. `doctor` reports connection/configuration state; optional credentials are never printed.

To add an adapter, implement `adapters.base.Adapter` (capabilities, start/resume, submit/events, cancel, approvals, usage, health, close), add it to `adapters.create` and the config validator, and run contract/failure tests with normalized `text/tool/completion/error` events. Keep its protocol handling inside that adapter and integrations outside it. Verify the new provider's supported interface first; never implement fallback by aliasing another provider.


Current-player music commands use Windows media-session controls, including Brave/YouTube Music in an existing browser tab; they do not require the separate automation browser. Generic play/resume/continue and pause variants route locally. Play is idempotent when already playing. Where only a play/pause toggle is exposed, it is selected before dispatch only with a known state; failed/uncertain actions never trigger an alternate toggle. Local voice commands no longer queue One moment. Every captured command is transcribed locally with the English-only Whisper Small (`ggml-small.en.bin`), with language explicitly set to `en`, before routing, including media, volume, time, and sign-off commands. Whisper receives a short vocabulary prompt covering common Jarvis commands, including play/pause music, while retaining free-form transcription and the existing confidence checks. Vosk command guesses are never used as a fallback; empty or failed Whisper transcription opens a retry window. Vosk still provides wake/stop detection and capture assistance. Specific song/artist searches still use the separate browser integration described above.


## Voice animation and familiar prompts

The original cyan rotating orb is reused in a separate, owner-bound Tk process at screen position 16,16. It is transparent, topmost, click-through and does not activate/focus the window. The orb is hidden in wake-word standby. After Jarvis wakes it, gentle motion indicates command listening, moderate motion indicates work, and stronger waves, pulsing bars and faster rotation follow actual prerecorded/SAPI playback. It remains visible through the interaction and hides as soon as the goodbye recording finishes. The orb stops with the voice listener. `state/voice-status.json` exposes the current visual state; `state/overlay-status.json` reports GUI visibility/position without recording speech. Set `voice.overlay_enabled = false` to disable it, or retain the default `voice.overlay_idle_visible = false` to show it only after waking, then restart only the voice listener.

Wake with **Jarvis**. After more than one hour without a voice or local text interaction, JARVIS plays a recorded Morning (before 12), Afternoon (12–17), or Evening (after 17) greeting using Asia/Katmandu time. During recent conversations it plays the original **Yes Sir?** recording. Follow-up requests do not replay a greeting. Activity persists across listener restarts. Greetings are local MP3 playback only, with no TTS call; unavailable/corrupt recordings fall back to the local Yes Sir clip or silence. Say **Thank you, Jarvis** to stop speech, request cancellation of active work, hear one of the original recorded sign-offs, and return to wake listening. **Stop**, **cancel**, and **stop talking** also sign off. These spoken phrases do not disable the microphone; the Stop-Thin-JARVIS-Voice.ps1 command does that.

Simple verified media, volume, mute, app and project controls complete quietly, with neither an acknowledgment nor a success announcement. Pause commands such as `pause music` are the exception: after a verified successful pause, JARVIS says "Done, sir.", waits for the reply to finish, and returns to wake-word standby without a follow-up window. Failed or uncertain pauses never receive that success reply. Errors/clarification still get speech. Questions such as the current time still receive their answer. Longer AI/retrieval/browser requests get a varied original recorded acknowledgment, queued concurrently with submission. Original local recordings are reused; missing/corrupt recordings fall back to offline SAPI. Final-answer sentence streaming remains enabled; tool claims remain withheld as documented above.


Voice status files now use Windows rename-compatible sharing and best-effort atomic writes. A locked metadata file never stops the microphone; failed status writes are counted and a later heartbeat retries the latest state. The launcher runs a singleton supervisor which restarts a failed wake-listening process with backoff. It never resubmits the previous command. Manual Stop-Thin-JARVIS-Voice.ps1 also stops the supervisor, so it stays off until explicitly started or the next sign-in. Supervisor status is in state/voice-supervisor.json. Unexpected listener failures record only exception type and source file/function/line in state/voice-failure.json; no transcripts, exception payloads or audio are logged.


Command capture ignores short unrecognized noise bursts rather than immediately asking for a repeat. Recognized short controls such as time/pause/stop remain valid. A repeat prompt is played to completion, then opens a 30-second command window without requiring Jarvis again. There are at most three capture attempts; exhaustion explicitly asks for a new wake instead of silently ignoring the owner. Following an ordinary spoken answer, a 12-second follow-up command window is available without another wake. Silence returns to hidden wake standby quietly. Verified media playback returns directly to wake standby to avoid treating the music as a follow-up. Capture-attempt durations/audio lengths and transcript-present booleans are available in last_capture status metadata; actual text/audio is not logged.

## Readable activity center

Open **JARVIS Activity** on the desktop, or run `Start-JARVIS-Activity.ps1`. The local-only viewer provides searchable requests/conversations, routing and action explanations, timing breakdowns, actual model/usage evidence, memory context, health/recovery events, effective configuration and change history, a system guide, and export/deletion/retention controls. New readable text recording is enabled by owner request; raw audio is not saved. The original timing logs remain metadata-only. See [ACTIVITY_GUIDE.md](ACTIVITY_GUIDE.md) for recording scope and historical limitations, and [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md) for implementation verification.


### Playback during voice conversations

On wake, Jarvis pauses media sessions that are currently playing, then gives its greeting. Apps without working pause controls have their active audio-session volume temporarily reduced to 10% of its previous level. Jarvis's own process and the Windows master volume are excluded. Quieting remains active through follow-ups and repeat prompts. Sign-off, listening timeout, and normal listener shutdown restore the saved app volumes and resume only the exact media sessions Jarvis paused, provided they remain paused on the same track. Manual app-volume adjustments are preserved. Explicit playback commands take ownership, so asking to pause music will not be undone at sign-off. This does not prevent speaker audio from triggering the initial wake word.


### Temporary audio capture diagnostic

Run `.\.venv\Scripts\python.exe -m thin_jarvis.audio_diagnostics --arm`, then restart only the voice listener. This explicitly enables at most three capture attempts within ten minutes. For each attempt, `state/audio-diagnostics/<session>/` receives a `NN-microphone.wav` containing the incoming 16 kHz microphone signal (including about two seconds before capture and audio gated during Jarvis playback), the exact `NN-whisper-input.wav`, and a `NN-transcript.json` with Whisper/Vosk text, model, levels, capture offset, playback gating duration, and audio callback warnings. The test command is recorded without execution; Jarvis says "Test recorded" and returns to wake standby. Wake again for each test. Recording disables itself after three attempts or expiry. The files remain local for replay and diagnosis. No raw audio is saved in ordinary operation.

## Direct speech providers

Dynamic answer sentences default to ElevenLabs using the existing configured voice. Gemini is the fallback when credits are exhausted or the primary provider fails; offline Windows SAPI remains the final fallback if both cloud providers fail. Existing prerecorded acknowledgments, repeat prompts, and sign-offs play locally first. Greetings never call TTS.

Provider settings are in `[tts]`; keys are owner-only files `state/tts/elevenlabs-key` and `state/tts/gemini-key`. Generated audio stays in memory. Provider errors are reduced to safe status codes in `state/tts/status.json`; no speech text, keys, URLs with keys, or audio are logged there. Text for dynamic speech is transmitted to the selected provider.

When the API key allows subscription reads, included-credit usage is checked and cached for 60 seconds; speech switches before the known balance is exceeded. A key restricted to synthesis can still speak: quota errors trigger Gemini, and ElevenLabs is probed again after a cooldown (or the known billing reset). The application does not change billing, subscription, or key permissions. For the currently migrated synthesis-only key, billing reads are unavailable. Stop/sign-off discards late cloud audio and can immediately play the local goodbye while a bounded network request finishes.

API references: [ElevenLabs speech](https://elevenlabs.io/docs/api-reference/text-to-speech/convert), [subscription status](https://elevenlabs.io/docs/api-reference/user/subscription/get), [Gemini speech](https://ai.google.dev/gemini-api/docs/speech-generation).

### Startup recovery and microphone switch (2026-11-24)

Wake listening now automatically yields to other apps using any active Windows microphone/capture device. The supervisor checks capture sessions every 0.5 seconds, ignores JARVIS's own listener process tree, and closes the listener's microphone when another recording session becomes active (including a muted call that keeps its capture stream open). After capture sessions have been free for two seconds, it starts a fresh listener; model loading adds a short delay before wake detection is ready. Opening a call app alone does not pause JARVIS unless it opens a capture stream. The activity switch stays enabled and shows **Auto-paused** while another app uses the microphone. Manual Off still prevents automatic resume. No audio samples or app names are stored by the monitor. Detection depends on Windows exposing the application's capture session; unusual/exclusive driver paths require an app-specific trial. The supervisor records only capture counts and error types and never replays a request interrupted by a handoff. `validation/check_microphone_handoff.py` explicitly tests live handoff using a temporary capture process that discards all samples.

The existing `JARVIS Voice.lnk` Windows Startup shortcut now runs `Watch-Thin-JARVIS.ps1` hidden at user sign-in. A singleton watcher checks every 30 seconds, starts a missing core service (including Telegram polling), and restores a missing voice supervisor. Startup failures are retried and recorded without credential payloads in `state/startup.log`. Microphone access runs in the signed-in desktop session. Startup before Windows sign-in is not installed.

The activity portal has a **Wake-word listening** switch above every view. Off stops the voice listener, releases the microphone, and saves `state/wake-disabled`; that choice survives sign-in and leaves Telegram/core running. On starts the listener and verifies microphone frames. This endpoint requires the existing authenticated portal session and same-origin POST, accepts only a boolean, and reports startup/stop failure. A live heartbeat is displayed separately from the requested preference. Explicit `Start-Thin-JARVIS-Voice.ps1` also enables listening. `Stop-Thin-JARVIS.ps1` writes `state/runtime-stop` so the watcher respects a deliberate full shutdown; launching the watcher again clears that marker.

Validation: 39 targeted Python tests passed, including session/origin/type guards and listener failure reporting. A headless Edge browser exercised Off, reload while Off, and On against the running portal, checked persistent preference markers and microphone readiness, and reported zero JavaScript errors. Telegram getMe accepted the existing bot credentials. A reboot was not performed during this repair.


### Email dictation and spoken follow-ups

Email composition uses the same local voice conversation as other commands.
Gmail clarification and proposal responses (including rejected preparation) are
spoken; they are not suppressed merely because an agent tool ran. Sending still
requires confirmation of the stored proposal. If subject/body content is missing,
JARVIS asks for it before preparing an email.

Initial listening waits up to 12 seconds for speech; after speech starts, capture
can continue up to 90 seconds. Simple commands retain their configured silence
threshold. Email-like dictation recognized by the local partial recognizer uses a
2.2-second pause threshold, and an email-composition follow-up keeps that threshold
when you dictate just the body. Follow-up listening waits up to 30 seconds for you
to begin. It starts after queued synthesis/playback has finished. An unanswered
follow-up returns to standby; say Jarvis to resume. Recognition and perceived
loudness still depend on the microphone and speaker environment.
