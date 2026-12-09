# JARVIS Activity implementation checklist

Owner request: a readable local interface covering activity, explanations, history, health, settings, privacy, and documentation, opened by a desktop shortcut.

- [x] Searchable activity and conversation history, channel/status/route filters, local dates.
- [x] Recognized input and refinement; route/matched rule; action and verification evidence.
- [x] Request timeline: capture, transcription, queue, connection, submission, first text, action, speech.
- [x] Model/effort, actual vs configured provenance, per-turn/cumulative token usage, no invented costs.
- [x] Session continuity, memory snapshot used, context changes.
- [x] Errors, approvals, cancellation and uncertain outcomes.
- [x] Live service/voice/microphone/AI/supervisor health and health events.
- [x] Effective non-secret settings, source, configuration changes.
- [x] Recording controls, retention, redaction, JSON export, deletion and provider-history disclosure.
- [x] Existing timing/Codex history import, explicit historical gaps, no duplicate/replayed actions.
- [x] Local authenticated dashboard with safe rendering and loopback binding.
- [x] System map, command reference, troubleshooting, data/metric glossary.
- [x] Desktop launcher, shortcut, reuse existing instance, recover when service is stopped.
- [x] Regression/security/integration tests, browser QA, restart and real installation verification.

## Design decisions

Local-only dashboard on 127.0.0.1:18796, separate from the protected action API on 18795. A private SQLite activity store records normalized events. The dashboard cannot submit actions or approve tools. A one-time launch code establishes an HttpOnly browser session. Text history is on by owner request; raw audio is never saved. Deletion affects dashboard copies, not provider history or the service's replay-protection database.

## Verification results

- Full regression suite: **143 passed**. Final targeted activity/dashboard suite: **14 passed**, including the content-only search regression check.
- JavaScript syntax checked with `node --check`; Python modules compiled successfully.
- Desktop shortcut created at `C:\Users\ASUS\OneDrive\Desktop\JARVIS Activity.lnk` and launched successfully; subsequent launches reuse the viewer process.
- Browser checks covered readable history, search, AI request details with model/token/memory/timing evidence, system health, saved memory, recording/privacy settings, guide and dark/light themes.
- Live clock and AI installation checks completed and were journaled. Provider turn context confirmed the actual model and usage.
- Service and wake listener restarted; microphone frames and a fresh heartbeat verified. The recorder reported availability and zero write failures.
- Original timing logs and mapped Codex conversations imported read-only. Older timing-only records are hidden by default and explicitly labeled as potentially overlapping.
- SafeJournal fails open; isolated failure tests confirm recording errors neither block nor replay actions. Offline benchmarks explicitly disable persistent activity recording.
- Authentication, Origin/Host checks, CSRF, one-time launch codes, redaction across streamed chunks, retention, delete/reimport tombstones, and capture metadata validation tested with isolated data.
- Guide: `ACTIVITY_GUIDE.md`. Screenshot: `validation/activity-dashboard.png`.

## Explicit limits

- Old missing fields are not guessed. Separate legacy sources can overlap; totals count records rather than distinct historical interactions.
- Raw audio and private model reasoning are not recorded. Acoustic wake/speaker quality still requires an actual spoken trial by the owner.
- Software audio marks do not measure acoustic output. A successful tool exit verifies execution, not every semantic claim in an answer.
- Dashboard deletion/retention does not erase original provider history, original logs, durable memory or replay protection. This scope is stated beside the controls.
- Runtime state changes are recorded by the service; additional service/AI health transitions are observed while the viewer runs. No historical uptime is invented.
- The initial import is limited to the local Codex sessions explicitly mapped by JARVIS; unrelated Codex chats are not scanned for conversation text.

Owner preference update: routine wake/sign-off/retry/silence and health-poll events are no longer saved; 104 existing routine entries were removed. Meaningful failures, recovery and actual requests remain. Verified with 26 relevant tests and the restarted live service.

Session chat update: added a real session picker, chronological user/assistant bubbles, message search and channel filters, earlier-message pagination, per-chat export, request-detail links and retained known-session tracking. Isolated session/API tests verify boundaries, ordering, access control, cursors and export scope.

Session chat verification: full suite **165 passed**; targeted chat/activity tests **18 passed**. Browser checks confirmed session switching, message search, chronological user/assistant display and request-detail navigation. No assistant service restart was needed.

Session deletion update: Delete session is available in the conversation reader with explicit scope/irreversibility confirmation. Deletion is atomic, removes dashboard exchanges from Activity too, hides empty current chats, preserves other sessions, and blocks provider reimport and late old writes. Only genuinely new live requests may create fresh history in a continued provider session. Authentication, CSRF, confirmation, active-request protection, rollback and deletion persistence have isolated tests.

Deletion verification: full suite **338 passed**, targeted chat/activity suite **23 passed**, JavaScript syntax passed. Browser verified the in-page confirmation, Cancel and Escape without deleting a real session. Dashboard reloaded with the new controls; main JARVIS service was left running.

Conversation reset update: Delete session now first resets the real JARVIS session via an authenticated service endpoint, clears live/persisted references, retires the old ID against future resumes and restarts, then removes its dashboard exchanges. Saved facts/tasks and provider transcript files remain separate. Earlier dashboard-only deletions are migrated to retired contexts. Stale confirmations are rejected. Full suite: **368 passed**; targeted reset/chat/activity checks: **29 passed**.
