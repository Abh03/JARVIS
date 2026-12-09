# JARVIS Activity: user guide

Open **JARVIS Activity** on the Windows desktop. It starts the local viewer if needed, unlocks it for this browser and opens the activity center. It reuses the existing viewer process on subsequent launches. No console window is required. You can also run `Start-JARVIS-Activity.ps1` from the Thin JARVIS folder.

The viewer runs only at `http://127.0.0.1:18796`. A direct URL visit may ask you to use the shortcut because private data requires a browser session. The original authenticated action service remains on port 18795. The viewer cannot issue assistant commands, approve tools, send messages or change the AI configuration.

## Activity and conversations

New voice and text requests share one conversation, shown as **Text / Voice**.
After 60 minutes of inactivity, the next AI exchange starts a fresh conversation.
Earlier per-channel sessions remain available as history. Task handoffs are saved
only on request and resumed through spoken or typed instructions; they are separate
from the conversation reader and its 30-day default recording retention. See the
README's conversation and handoff instructions for examples.

Activity lists requests and system events. Search matches saved input, answers, explanations, errors, tool metadata and IDs. Filter by channel, outcome, route or date. Dates use the assistant's configured timezone (Asia/Katmandu). Live refresh runs every five seconds when the tab is visible. Refresh also updates an open request detail. Conversations shows a session picker and a chronological chat reader. Choose a Voice, Text or Telegram session to read its saved requests and replies. Search across session messages, filter by channel, load earlier messages, export one chat, or open request details from an exchange. Session information shows the exact provider conversation ID and whether JARVIS currently uses it. Older IDs already known to JARVIS remain tracked when a channel changes sessions. Local commands with no provider session remain in Activity; they are not assigned to a chat by guessing.

Open any entry to see:

- What was received, and first speech recognition/refinement when available.
- The explicit routing explanation and local action parameters.
- Tools, command/exit status, file paths and verification metadata; raw tool output is not copied into this journal.
- Answer/local result, timing breakdown, conversation ID, turn ID and saved memory supplied.
- Provider-reported model, configured model, reasoning effort and usage evidence.
- Errors, confirmation/approval events, cancellation and uncertainty.
- A timeline and an expandable technical record with the shared request ID.

Older timing-only entries are hidden by default; enable **Include older timing-only records** to see them. They may overlap with imported AI conversations because old logs did not store a shared provider turn ID. Counts are activity records, not a claim about distinct past user interactions. No historical text, channel, success status or timing is guessed.

## System health

The health page displays service status, active requests, recording availability/failures, voice heartbeat, frame reception, wake counts, AI connection, supported capabilities, supervisor metadata and optional integrations. Diagnostic log tails are available on demand. A stale heartbeat is labeled as such. Supervisor status is the last reported process state, not a periodic heartbeat.

The service records changes to listener/recovery state even while the viewer is closed. Routine wake, sign-off, retry, silence and health-poll observations are not recorded in history. Exhausted command recognition and meaningful recovery/failure events remain available. Provider context compaction is recorded when reported by the adapter. The viewer shows current service/connection status without adding a history entry for each observation. These events are observations, not continuous monitoring of historical uptime. The assistant service is never started or actions replayed by history import. If the service is down, past history remains readable; run `Start-Thin-JARVIS.ps1` to start the assistant.

## Recording and privacy

Readable input, answers and selected memory snapshots are enabled by the owner's request. Raw microphone audio is never saved by the activity recorder. Settings & privacy allows each text category to be disabled for future requests/imports and lets you choose 1–365 days of dashboard retention (default 30).

Credential-like text is conservatively hidden. Redaction is not a guarantee; exports can contain personal conversation text. No credentials, approval payloads, raw reasoning, email bodies or raw tool output are intentionally journaled. An assistant answer summarizing email can be saved when answer recording is on.

Retention and delete controls affect the dashboard's private `state/activity.sqlite3` only. Original Codex history, diagnostic/timing logs, durable facts and request replay protection remain separate. Deleted entries are tombstoned so imports or late events cannot restore the same dashboard entry. Export all history or one entry as readable JSON.

Recording changes take effect for new requests without a service restart. Existing entries keep their original data until deleted or expired. Configuration edits in config.toml need a Thin JARVIS restart. Effective settings and pending differences are shown without credential files.

## Reading timings and outcomes

Capture/transcription happen before the service receives a request. Service handling runs from receipt through final processing, including queue/connection/model/tool work. First useful text is final-answer text, not private reasoning. Speech marks are software playback signals, not measured sound; acknowledgment and answer audio are separate. Local action timing is shown separately. Missing values mean not applicable or not recorded.

One AI submission can involve multiple model responses/tools. Explicit imported turn totals are shown as “This turn”; otherwise usage is labeled as the latest provider report. Conversation totals span many requests. No billing cost is invented.

Completed means the service/provider reported completion. Verification is separate: local checks or successful tool exit/file-write status do not independently prove every claim in an AI answer. Needs checking means work may already have happened; inspect it before repeating. Stop/cancel does not undo completed actions.

## System map

Microphone → Vosk wake recognition → command capture → Vosk transcript → optional Whisper refinement → authenticated local service → explicit router.

The router chooses local Windows/browser/memory actions, optional Gmail retrieval, or the Codex app-server adapter. AI conversations continue separately for voice, local text and Telegram channels. A bounded relevant memory snapshot is supplied alongside the request. Tools return execution status. Eligible final-answer sentences go to local SAPI speech; quiet verified controls remain silent. The voice supervisor restarts a failed listener without resubmitting an old command. The orb reflects listener/work/playback status.

The activity journal wraps service events and safely fails open: recording failures do not prevent/retry assistant actions. The separate local viewer reads the journal and imports only Codex sessions explicitly mapped by JARVIS's own memory database.

## Command reference

- Wake: “Jarvis”. Finish: “Thank you, Jarvis”. Stop/cancel purges speech and requests cancellation.
- Clock: “What time is it?”, “date”.
- Audio/media: “Set volume to 35%”, “mute”, “unmute”, “pause music”, “resume”, “next track”, “previous track”.
- Open configured aliases: “open notepad”, “open project jarvis”.
- Memory: “remember NAME = VALUE”, “forget NAME”.
- Routine: “run routine NAME”; local steps only, no nested routines or AI steps.
- Questions without a local match go to the configured AI model.
- Optional integrations need setup: “play SONG by ARTIST”, “play playlist NAME”, “summarize today's unread emails”.

Ordinary answers open a 12-second follow-up window. Repeat prompts allow up to three capture attempts. Verified media playback returns to wake standby. Tool approvals remain in the text client; the voice client declines them.

## Troubleshooting

**Wrong words:** compare first recognition and final input, inspect refinement status and capture attempt. There is no saved original audio to replay.

**Slow response:** inspect capture, transcription, queue, connection and first text separately. The first AI submission after service start may need connection startup while resuming an existing conversation.

**Action missing:** check matched route, arguments, tool exit status and verification. Inspect the actual application before repeating an uncertain action.

**No speech:** simple verified controls intentionally finish quietly. Errors, tool claims and cancellation can affect speech eligibility. A playback mark does not prove audible output.

**No wake response:** inspect fresh voice heartbeat, microphone frames, supervisor state and last failure location. These do not replace an actual spoken acoustic test.

**Old entries incomplete:** originals did not store all the data. Enable older timing records if needed. AI history and timing metadata are separate where no reliable shared ID exists.

**Shortcut shows locked state:** launch the shortcut again to establish a fresh 12-hour browser session. It also restarts the viewer after a reboot. Check `state/dashboard.stderr.log` for startup failure types if no page opens.

**Service down:** past history still opens. Start the assistant with `Start-Thin-JARVIS.ps1`. Opening the viewer intentionally does not open the microphone or resubmit actions.

## Implementation files

- `thin_jarvis/activity.py`: journal, redaction, retention, settings and deletion.
- `thin_jarvis/history.py`: read-only legacy/Codex import.
- `thin_jarvis/dashboard.py`: authenticated local viewer API and launcher.
- `thin_jarvis/ui/`: buildless local interface and icon.
- `thin_jarvis/service.py`: event recording and persistent runtime observations.
- `thin_jarvis/voice.py`: capture/refinement metadata and distinct audio marks.
- `tests/test_activity_dashboard.py`: isolated recorder/import/privacy/access tests.


## Delete and reset a session chat

In Conversations, choose a session and select **Delete session** beside **Export this chat**. The confirmation says **Delete and reset this session?** and states how many exchanges will be removed.

Confirming first asks the running JARVIS service to retire the actual conversation. The service removes its active and persisted session references, releases the loaded adapter session and records that the old conversation ID must never be resumed, including after a service restart or through a saved handoff's old thread reference. If this was the current voice/text session, the next AI request starts a fresh provider conversation. Resetting an older archived session does not interrupt a different current chat. Wait for an active AI request to finish before resetting.

Once the service confirms the context reset, the dashboard removes the session's saved exchanges from Conversations and Activity and prevents history import from restoring them. If the service is unavailable or the reset cannot be verified, the dashboard does not delete the saved exchanges. Repeating a completed reset is safe. An old cached history-only confirmation is rejected until the interface is refreshed.

Saved durable facts, explicitly saved tasks/checkpoints and original Codex transcript files remain separate; they are not erased by this action. The old conversation is no longer supplied as active context. Cancel or Escape changes nothing. Existing sessions previously deleted with the old dashboard-only behavior are retired when the upgraded service starts.
