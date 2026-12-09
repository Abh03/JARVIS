# Validation — 23 November 2026

## Extended local controls and inline wake commands — 28 November 2026

Final full suite: **561 passed in 63.13 seconds**. Added local app focus, window
state/placement, app volume/mute, playback-device selection, configured folders,
foreground-browser shortcuts, allowlisted keyboard shortcuts, literal filename
search, process CPU/RAM ranking, display power-off and delayed/cancellable sleep.
Microphone controls and prepared workspaces were excluded by owner request.
Tests cover zero AI adapter calls, focus/browser guards, held-modifier handling,
literal/accent-insensitive search, renderer ambiguity/readback, cross-output
session enumeration/deduplication and native sleep selection without shutdown.
The CPU ranking excludes PID 0 (Windows idle time), verified after a live check
exposed its initial inclusion. Effectful controls use substitutes in QA.

Wake handoff uses early Vosk partial text, preserves the wake+command audio, and
plays the greeting only after a bare wake reaches 0.5 seconds of silence. The
silence threshold is tested within one 32 ms frame. Inline speech skips greeting,
keeps the full command, and goes through local Whisper, removing only its leading
activation. Production-listener tests verify the resulting command is submitted
once and no greeting is played. Existing sign-off/standby and wake-disable tests
remain passing.

Additional offline SAPI-to-file tests used the real installed Vosk/Whisper models:
`Jarvis` selected greeting, while `Jarvis, set volume to forty percent`, `Jarvis,
what time is it` and `Jarvis pause music` selected inline capture and transcribed
correctly. Early wake detection in those samples occurred at 416 ms of input
audio. No speaker, microphone or physical action was used in these synthetic
checks. Stable partial word timestamps were deliberately avoided after testing
showed they delayed wake detection.

Reloaded the idle service/listener and restored the runtime watcher. Safe live
audio-output listing, process-resource queries and filename search completed with
zero LLM calls. Search found the requested file and disclosed its work limit.
The built-in speakers are available; headphones were not connected. Windows
reports S0 Low Power Idle support. Sleep, display-off, key/window mutations,
audio-output changes and app-volume changes were not exercised physically.
Current report: `state/extended-controls-validation.json`. Live owner speech and
room acoustics remain an acceptance check.

## Explicit wake-word shutdown — 28 November 2026

Full regression suite: **498 passed in 54.74 seconds**. `stop listening` now maps to
`wake-disable` instead of wake-enabled standby. Voice fixtures cover disabling
from an ordinary command window and continuous mode, without any service/AI
submission, and preserving the wake preference after `thank you Jarvis`. The
supervisor test confirms it does not spawn a listener when `wake-disabled` exists.
The local engine test verifies zero LLM calls and continued core service use.

After reloading the idle service and listener, a live text `stop listening` request
completed with **zero LLM calls**. Verified the voice process exited, both voice and
supervisor reported stopped, the persistent disabled marker existed, and the
core service remained ready. Used the normal voice launcher to re-enable wake
listening afterward. The user can re-enable through the dashboard's Wake-word
listening switch or `Start-Thin-JARVIS-Voice.ps1`; there is no spoken reactivation
while the voice microphone is off. Spoken phrase capture still needs owner trial.

## Stop-app alias and wake-safe spoken output — 28 November 2026

Full regression suite: **494 passed in 59.17 seconds**. Added exact configured-app
`stop NAME` aliases and regression coverage preserving `stop music`, `stop talking`,
`stop listening` and bare `stop`. Unknown names and trailing/compound requests stay
local and cannot close a partial match. Effectful app-close checks use substitutes.

Desktop Speech.say replaces the standalone wake word with `assistant` before
cloud/offline synthesis. Tests cover case variants, possessives, paths/tool names,
cloud input and offline fallback input. Original displayed text stays unchanged.
Mobile bridge speech replies use the same filter. Timer announcements, device
power prompts and the capture-retry prompt no longer say the wake word. The timer
SAPI script has a dedicated regression check; no real alarm or application close
was triggered for this validation. Existing acknowledgment/greeting clip names and
fixed phrases contain no wake word.

Reloaded the idle service, listener and runtime watcher. Service ready and voice
listener receiving microphone frames; continuous listening starts disabled. Live
checks inspect routing only and do not close applications. Acoustic false-wake
behavior still requires the owner's spoken trial.

## Voice feedback and explicit continuous listening — 28 November 2026

Full regression suite: **474 passed in 57.40 seconds**. Production-listener fixtures
verify short completion feedback, no success cue for failed/unverified actions,
immediate wake standby after local commands, continuous mode through silence and
successive commands (including media events with speak=false), explicit exit and
sign-off, preserved email composition follow-ups, exact short configured-app close
routing, and cleanup after malformed local commands. No real microphone, speaker,
screen control or app close is used by these new fixtures.

Completion feedback uses `kind=completion`: a local MP3 if supplied at
`Completion replies/done-sir.mp3`, otherwise offline SAPI without cloud synthesis.
Both fallback and replacement-recording paths are covered. Tests verify that
continuous mode starts and ends disabled in voice status.

One obsolete earlier test assumed `close brave` was invalid and sent one real
WM_CLOSE request to a visible Brave window after short closing became supported.
Its recorded response confirmed the request was sent. The test was corrected to
use an unknown application; effectful close-path tests use substitutes.

Restarted the idle service/listener and restored the runtime watcher. Live service
readiness, safe unknown-app blocking and voice-only mode command handling report
zero LLM calls. Listener starts in wake-word standby with continuous listening off.
Live acoustic acceptance of the new mode and completion cue still needs an owner
trial; continuous mode is intentionally not enabled by these checks.

## Local Windows controls — 28 November 2026

Full regression suite: **437 passed in 53.38 seconds**. Tests cover exact local
grammar, incomplete sensitive-command blocking, prevention of alias-created power
authorization, zero AI adapter calls, volume clamping, brightness errors,
screenshot generation with a synthetic image, literal VS Code arguments, graceful
WM_CLOSE dispatch, timer expiry/cancellation, and delayed non-forced power calls.
An old unconfigured-Chrome test now removes Chrome from its fixture because Chrome
is intentionally configured in production.

Restarted the idle service and wake listener through the existing stop/start
scripts and restored the runtime watcher/mobile launcher. Service ready; voice
listener listening with fresh microphone frames. Live battery/system info and
brightness reads, timer start/cancellation, incomplete shutdown/close blocking,
and power status all completed with **zero LLM calls**. Live report:
`state/local-controls-validation.json`. No test timer or power action remains.

Brightness readback on this laptop is supported. Real locking, minimizing windows,
screen capture, app closing, device restart/shutdown, and project-window opening
were not triggered during QA; their effectful calls were tested with substitutes.
Owner speech recognition of the new names and audible timer delivery still need a
spoken trial. Timers/pending power actions are intentionally memory-only.

Final suite: **69 passed in 4.46 seconds** using `.\.venv\Scripts\python.exe -m pytest -q`.

| Area | Evidence and limits |
|---|---|
| Core | Running authenticated loopback service; real CLI streaming; fake-adapter HTTP test proves clock requests make zero AI calls. Optional dependencies are imported only when their integration is used. |
| Security | Actual listener verified at 127.0.0.1:18795. Current client token is 64 characters; ACL inspection found zero other-user Allow entries. Tests reject missing authentication, foreign/null origins, foreign Hosts, invalid input and reused request IDs. No token values were printed. |
| Memory | Two explicit durable facts imported with source paths; originals unchanged. Tests cover update/forget, relevance bounds, provenance, credential rejection and separation from transient history. |
| Codex gate | Installed 0.171.0-alpha.13, existing ChatGPT authentication, available gpt-6-luna, stdio initialization, session start/resume, text deltas, terminal execution, disposable edits, approvals and interruption. Generated installed-version schemas are retained in protocol/. No shared auth/config files were copied or changed. |
| Real service edit | Disposable agent_workspace/calculator.py changed from subtraction to addition through the implemented adapter. Three fixture-scoped one-use approvals; command completion metadata checked, then independent Python assertions verified add(2,3)==5 and add(-2,3)==1. **17,805.66 ms** total. No real project was edited. |
| Cancellation | Offline tests cover queued cancellation, cancellation during turn/start, deadlines and known interrupt races. An additional real service test confirmed cancel_requested=true and status=interrupted in **1,955.19 ms**, including lazy connection/session resumption. No original task was replayed. Only idempotent interrupts may be retried when Codex explicitly says the turn is not yet active. |
| Windows actions | Actual Core Audio read-only access and Windows media API/session discovery passed. Volume readback/failure tests use a fixture. Physical volume/media/application changes were intentionally not issued alongside the existing setup; these live outcomes remain unverified. |
| Music browser | Installed Chromium; a disposable headless page verifies matching title plus advancing playback and rejects absent/paused media. Ambiguous search fixtures make no play attempt until a numbered choice. Signed-in YouTube Music and its live selectors are **unconnected/unverified**. |
| Gmail | Read-only API implementation, exact Nepal midnight bounds, MIME extraction, source references before AI, missing-credential isolation tested with fixtures. No OAuth account has been connected and no actual mail was fetched. |
| Messaging | Existing WhatsApp self-only configuration inspected without mutation. No independent WhatsApp connector, duplicate listener or test message. Optional Telegram owner/private-chat filter tested; token/owner missing paths leave the core usable. Telegram remains **unconnected**; no messages sent. |
| Voice | Reused/adapted capture code; configured 0.8-second silence; synthetic capture, sentence assembly, complete-sentence claim filtering and actual offline SAPI synthesis passed. Microphone was not opened and no private audio was saved. Live wake detection, speaker output, acoustic echo and interruption remain **unverified**. |
| Unsupported at initial validation | Browser/desktop control was initially unavailable. Superseded by the owner-authorized computer access update below. Claude, Antigravity, independent WhatsApp and call answering remain unsupported. |

## Measurements

Latest representative live benchmark, using gpt-6-luna / low and the persistent running service:

| Request / measurement | Samples | Result |
|---|---:|---:|
| Clock, first HTTP sample | 1 | 12.701 ms total |
| Clock, warm authenticated HTTP | 2 | **9.588 ms median**, zero AI calls |
| Clock, fresh CLI process + HTTP | 3 | 524.889–618.785 ms; **588.337 ms median** |
| Arithmetic, cold adapter connection + resumed session | 1 | **5,960.094 ms total**, 5,550.721 ms first final-answer text |
| Arithmetic, warm existing session | 2 | **2,030.209 ms median total**; 1,755.059–1,800.101 ms first final-answer text |
| Disposable service file-edit task | 1 | **17,805.66 ms total**, independently verified |
| Offline clock, in-process fake-adapter benchmark | 5 warm | **0.032 ms median**, zero AI calls |
| Offline synthetic AI response | 5 warm | **136.913 ms median**; synthetic pacing, not provider performance |

HTTP benchmark totals exclude a fresh CLI interpreter. The separate CLI measurement includes it. Cold adapter means first AI submission after launching Thin JARVIS; the conversation may be resumed from disk. First text measures final-answer text only, not reasoning or commentary. These small samples vary with account/model/system conditions and establish no speedup over the old agent pipeline.

A non-disruptive **Gateway health-only** check of the existing setup measured 37.024 ms including connection setup, then **3.043 ms warm median** across five samples. This is not agent dispatch, first-tool latency, or a comparable end-to-end assistant benchmark. No duplicate live actions were used. The reported earlier 13–28 second first-tool waits have not been causally attributed or re-benchmarked.

Private measurement JSON and timing metadata are under state/. Synthetic gate evidence is [codex-smoke-result.json](validation/codex-smoke-result.json). Timestamps distinguish routing, submission, first event, first useful final text and tool/local completion. Voice instrumentation exists for capture/transcription and first SAPI playback, but no live microphone-to-speaker latency was measured.

The service remains manually running. The original voice process IDs 19644 and 20884 were unchanged at final inspection. No existing JARVIS file, account/channel pairing, automatic startup, or live service configuration was modified.


## Owner-requested wake switch

Following the owner's request, the old wake preference was set to off and only its voice supervisor/process tree was stopped. The Gateway remained listening and WhatsApp configuration was untouched. Thin voice was manually started, stopped gracefully, restarted, and confirmed receiving microphone frames. Re-running the launcher reused the existing listener without creating another one. A synthetic SAPI/Vosk check recognized both Jarvis and pause music; the router classified the latter as media/pause with zero AI calls, without issuing a physical media action. No private audio was saved. Full tests after these changes: **70 passed in 4.81 seconds**.

After manual launch/readiness verification, the existing JARVIS Voice sign-in shortcut was repointed to Start-Thin-JARVIS.ps1. Its original binary shortcut is backed up in state/Original-JARVIS-Voice.lnk. Restore-Old-JARVIS-Wake.ps1 reverses this preference. These explicit owner-requested changes supersede the earlier unchanged-voice/startup statements above. Live acoustic recognition/action still awaits the owner's spoken trial.

### Greeting crash regression

The owner's first real wake was detected, but the listener then exited: the prerecorded greeting decoder was incorrectly passed a path string instead of MP3 bytes. Corrected the decoder input and added offline SAPI fallback for recording/playback errors. Regression tests decode the actual canned greeting without speaking, test a corrupt recording fallback, and exercise the production wake→greeting→capture→submission loop with fixture microphone/service data and no physical media action. **73 tests passed in 5.79 seconds.** Restarted Thin voice and confirmed fresh microphone frames and a clean error log. No owner audio/transcript was saved.

Owner confirmed the repaired live microphone flow: saying Jarvis produced the greeting, and What time is it produced the spoken time reply. This confirms live acoustic wake→capture→local command→speech for that test. No private audio was saved. Physical media pause latency remains unmeasured.


### Generic playback routing repair

Read-only inspection found an active Brave media session in PAUSED state with play and toggle controls exposed. Generic play music was previously treated as a song search; other natural variants could reach AI. Added deterministic current-player play/resume/pause/continue/toggle patterns, idempotent state handling and verified state-aware selection of native controls. Removed acknowledgments from direct local voice commands. Final regression suite: **92 passed in 6.90 seconds**, including media state/uncertainty tests and the production voice-loop fixture with no One moment acknowledgment.

One real `ask "play music" --json` request after restarting Thin JARVIS routed as media, completed with Media playing and verified=true, and reported **zero AI calls**. Native action completion was **416.636 ms** after service routing began; this excludes microphone capture and CLI startup. No duplicate playback/toggle action was issued. The new wake listener was restarted and microphone frame reception verified. Specific-song searches remain separate from resuming the current player.


### Orb and original voice interaction

Reused the original overlay renderer, with a 30 fps cap, in a separate process bound to the listener PID/heartbeat. Actual Windows checks confirmed a visible 112×112 window at 16,16 with click-through, tool-window and no-activate styles. Render previews are retained as validation/orb-listening.png and validation/orb-speaking.png. Runtime UI status and stderr were inspected; the listener was receiving microphone frames and the orb was visible. No desktop screenshot or private audio was captured.

Restored exact local Thank you Jarvis sign-off handling, original recorded goodbye/acknowledgment phrases, and purging/cancellation of active work. Verified simple controls are quiet; long requests acknowledge concurrently and final-answer text streams to speech. **111 tests passed in 10.37 seconds**. Tests include production voice-loop goodbye both before a request and during active work, silent controls versus acknowledged long requests, playback activity callbacks, queued-speech invalidation, original prompt files, and visual state precedence. Synthetic SAPI audio was correctly recognized as Jarvis, pause music and Thank you Jarvis using the actual wake grammar, with no microphone capture and no physical media actions.


### Stronger speaking motion and wake-only visibility

The owner confirmed the time reply and goodbye acknowledgment work, but requested stronger speech motion and visibility only between wake and goodbye. Increased speaking rotation, added pulsing radial bars/larger outer waves, and shortened the attack ramp so short spoken replies show a clear response. Added an explicit wake interaction flag: initial standby stays hidden, active listening remains visible, and goodbye completion hides the orb before any cancellation wait. Overlay polling is 25 ms, and startup begins withdrawn to avoid a pre-wake flash.

**112 tests passed in 12.89 seconds**, including an isolated native Tk overlay test with no microphone or audio playback. The test confirmed hidden standby, visible listening after wake, rendered speaking with activity above 0.9, continued listening visibility, and hidden state after sign-off. Restarted production voice and verified a live microphone plus the actual overlay reporting visible=false / interaction_active=false before any wake. No private audio or desktop screenshot was recorded.


### Windows status-file lock crash repair

The owner reported a successful greeting followed by listener shutdown. The stopped state recorded one wake and zero submitted requests; stderr reported PermissionError. Reproduced the same failure deterministically by opening the status file with a Windows reader handle that did not share deletion, then calling VoiceState.write. The prior atomic replace raised PermissionError.

Added rename-compatible reader handles and bounded, best-effort atomic metadata writes. Metadata failure updates an in-memory counter and cannot terminate capture/playback. Added a singleton listener supervisor with interruptible backoff; it launches only the wake listener and never replays a command. Unexpected exceptions now record safe source-location metadata without exception payloads or user audio/text.

**117 tests passed in 16.02 seconds**, including a native held-file-lock regression, concurrent status-reader/writer stress, non-fatal storage failure, listener restart without command resubmission, and manual-stop suppression of restart. Live validation held the actual listener status file with the incompatible Windows sharing mode for 1.6 seconds: the same listener PID stayed alive, microphone frames advanced, one failed status update was handled, and no requests were replayed. The private evidence is state/status-lock-live-check.json. Also manually stopped/restarted the supervised listener and verified its supervisor exited on stop, then confirmed new microphone readiness.

Owner's live retest after the repair: Answers and stays listening. This confirms the wake→time answer→continued wake-listening path after the status-lock fix.


### Premature repeat and ignored retry repair

Code inspection found two concrete control-flow defects: 3–9 loud frames followed by silence could return too_short immediately, and the empty-text repeat branch continued the outer wake detector instead of capturing a repeated command. Changed short unrecognized bursts to be discarded while the input window remains open; preserved recognized short controls. Extracted command/retry capture so the repeat prompt finishes before a new 30-second listening window. Added bounded retries with an explicit re-wake instruction on exhaustion. Restored a quiet 12-second follow-up command window after ordinary replies, with no acknowledgment/greeting between follow-up questions; playback-start results return to wake standby.

**125 tests passed in 12.40 seconds.** Regressions cover a noise burst followed by a real utterance, consuming the full input window for noise alone, recognized short controls, repeated time/stop phrases without an extra wake, waiting for repeat playback completion, quiet follow-up timeout, and the production listener handling two time questions plus goodbye after a single wake. Only synthetic audio and fixture microphone/client data were used. Restarted the supervised live listener and confirmed microphone readiness. Actual repeated-query confirmation remains a live-owner check.

Owner's live retest reported All three answered. Service timing metadata also recorded three local time requests with spoken-answer playback and zero AI calls; the listener remained running with no supervisor restart or status-write failures. This confirms repeated successful time answers after the capture/retry repair; the no-extra-wake retry and follow-up transitions are additionally covered by production-loop fixtures.


### Shared conversations and explicit task handoffs (2026-11-23)

Voice and local text now share one provider session with a persisted 3,600-second inactivity policy. Local commands count as activity without entering AI context; active turns are not interrupted by expiry. Telegram remains separate. Legacy sessions remain readable and are no longer labelled current after migration.

Added the native app-server jarvis_handoff tool and a separate bounded SQLite checkpoint store. Save/discard intent is checked against the original owner request, not transformed email content or a model-supplied authorization quote. Save is explicit; search returns metadata only; load retrieves one task; ambiguous searches require owner selection, including numbered choices. Updates use versions, duplicate titles do not create duplicate tasks, and completion/discard remove only the selected loaded checkpoint. Voice replies remain audible for handoff-only turns.

195 automated tests passed. Real configured-model validation exercised a random question without saving, natural "save where we stopped", updating an existing task, provider resume after adapter restart, fresh-session retrieval, ambiguous similar task names, numbered selection, completion, and discard. The two fabricated tasks were removed and the test conversations archived. Evidence: validation/handoff-live-37086671/results.json. Production state was not used for those checkpoints.

Restarted the live service, supervised voice listener, and activity viewer. Verified authenticated health reports the shared channels, 3,600-second timeout and jarvis_handoff tool, microphone frames arrive, and the updated viewer retains legacy conversations. Activation evidence: validation/session-handoff-activation.json. Acoustic confirmation remains available through the owner's next spoken save/resume request; live validation checked the speech eligibility flags without playing test replies aloud.


## Owner-authorized computer access — 2026-11-23

Removed the production calculator fixture workspace by selecting the JARVIS project as the working directory. Execution now uses danger-full-access, approval policy never, and live web search. The disposable fixture instructions remain confined to agent_workspace. MCP discovery lists the runtime-supplied document, connector, web, node and computer tools. Standalone sessions cannot use the desktop-chat browser bridge; a process-local Microsoft Playwright MCP registration provides a dedicated persistent Edge profile instead. No shared Codex configuration or credentials were modified.

Live checks confirmed terminal access to a directory outside the working directory, native web search, Windows app enumeration through node_repl/@oai/sky, and Edge navigation to example.com through jarvis_browser. The test browser was closed afterwards. The pinned browser runtime is @playwright/mcp 0.0.86. Desktop-only chat-management/automation tools were absent from the standalone inventory; image generation was not verified.

Final checks: 206 tests passed in 19.24 seconds. Restarted the production service and wake listener (microphone frames verified). Backed up and retired four old Codex session pointers in private state without deleting facts, handoffs, activity or provider conversations. A real production-client request requiring files, terminal, browser and desktop completed successfully: outside-workspace directory access, four Windows windows counted, and Example Domain loaded and closed. Production health advertises all four capabilities with no active requests. Evidence: validation/access-service-live.json.


## 2026-11-24: Deterministic YouTube Music

`play <song name>` now stays on the local `music` route even with the Codex browser MCP enabled. Direct Python Playwright and the browser MCP share the signed-in Brave profile through a loopback CDP endpoint. Local playback uses the actual search combobox and first visible result play button, including both card and row layouts, then verifies video ID, title and advancing unpaused playback. There is no AI fallback or repeated play click.

Validation: 82 targeted tests passed (music browser fixtures, integrations, engine, media routing and memory). Browser fixtures exercise literal query characters, hidden stale results, both result layouts and first-result selection. Live playback succeeded for Never Gonna Give You Up and, through the running service, Blinding Lights (Official Video). The service reported `route: music`, `llm_calls: 0`, verified playback and completed status; Codex remained disconnected with lazy startup. Microphone recognition was not exercised; the owner's wake-disabled preference was preserved.


## 2026-11-24: Artist shuffle

`play <artist>` recognizes the top Artist search card and clicks its exact Shuffle button. Playback verification requires the selected artist channel among the player links, allowing collaborations. Song requests retain their first-track behavior. 84 targeted tests passed, including both song result layouts, artist shuffle selection, single click, collaborations, and rejection of unrelated artist playback. The restarted service completed `play The Weeknd` with verified shuffle playback and `llm_calls: 0`.


## 2026-11-24: Pause confirmation and standby

Voice pause commands now require a verified media result and completed request before speaking "Done, sir.". The listener waits for confirmation playback before ending the interaction, returning to wake-word standby. Error responses remain unchanged and never announce success. 47 targeted voice-cycle, media-command and voice-experience tests passed, including successful and failed pauses, reply-before-standby ordering, and normal question follow-ups. Tests isolate the microphone, speaker and media session; an acoustic owner trial remains necessary.
