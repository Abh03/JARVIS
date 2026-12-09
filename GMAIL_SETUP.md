# Gmail in JARVIS: connection, sending, and mailbox changes

JARVIS supports multiple Gmail accounts; account status, search, message/thread
reading and summaries; plain-text messages and replies; draft creation; archiving,
read/unread and starred status; trash/untrash; and creating/applying/removing user
labels. Sending email uses a complete draft preview followed by a separate owner `--confirm` reply. Draft saves and mailbox/label changes execute immediately.
Attachments, permanent deletion, draft editing/deletion, filters, forwarding
settings, and background alerts are not implemented.

## Google setup can wait

All local implementation and configuration is ready. Nothing can access or change
mail until you later create a Google OAuth client and authorize each mailbox.
The default next authorization now requests `gmail.modify`, which covers reading,
sending, drafts, and mailbox changes without permanent deletion. You do not need
separate send/compose scopes in addition to modify. Explicitly read-only connections
remain available through `gmail-auth --access read-only`.

## 1. Create the Google application when ready

Open [Google Cloud Console](https://console.cloud.google.com/) in your browser.

1. Create or select a project, e.g. **JARVIS Personal**. A project groups APIs,
   OAuth configuration, and quotas; it is not a Gmail account.
2. Under APIs & Services > Library, enable **Gmail API**.
3. Configure Google Auth platform Branding with your app name/contact email.
   Choose **External** for personal Gmail accounts. Internal applies only to
   eligible Google Workspace organizations.
4. While the app is in Testing, add each intended Gmail address under Audience >
   Test users. A work administrator may also need to approve access.
5. Under Data Access, configure exactly:
   `https://www.googleapis.com/auth/gmail.modify`.
6. Under Clients, create an OAuth client of type **Desktop app**.
7. Download its JSON directly to:
   `C:\Abhyudit_Files\JARVIS\thin_jarvis\state\gmail-client.json`.
   Do not paste its contents into JARVIS or chat.

The same Desktop client connects all your accounts, with separate consent and
credentials per mailbox. No API key or service account is needed.

For an External app in Testing, Gmail refresh tokens normally expire after seven
days. This is a Google publishing setting. Moving beyond testing/distributing the
app requires reviewing Google's verification requirements and exceptions;
publishing status alone is not verification.

References: [Desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app),
[token expiration](https://developers.google.com/identity/protocols/oauth2#expiration),
[Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes),
[sending MIME messages](https://developers.google.com/workspace/gmail/api/guides/sending).

## 2. Connect each account

Run PowerShell:

```powershell
Set-Location C:\Abhyudit_Files\JARVIS\thin_jarvis
# Already installed here; for a fresh installation:
.\.venv\Scripts\python.exe -m pip install -e '.[gmail]'

.\.venv\Scripts\python.exe -m thin_jarvis gmail-auth --account personal
.\.venv\Scripts\python.exe -m thin_jarvis gmail-auth --account work
.\.venv\Scripts\python.exe -m thin_jarvis gmail-accounts
```

Choose the intended Google account in each browser flow. The default
`[gmail] access = "read-write"` requests modify permission. To deliberately connect
an account read-only instead:

```powershell
.\.venv\Scripts\python.exe -m thin_jarvis gmail-auth --account personal --access read-only
```

JARVIS verifies the mailbox email through Gmail getProfile. It refuses to silently
replace an alias with another mailbox or register one mailbox under two aliases.
Repeating authorization for the same alias/mailbox reconnects it with the same
internal account ID. Existing read-only credentials are never upgraded by a config
change: reconnect explicitly with `--access read-write` to grant writes.

`gmail.enabled = true` and the read-write default are prepared in this installation.
Connections are discovered on each request. Account status is stored information,
not a live connectivity probe. Feature-enabled does not mean account-connected.

## 3. Verify reads before involving the AI

```powershell
.\.venv\Scripts\python.exe -m thin_jarvis gmail-search 'is:unread newer_than:7d' --account personal --limit 5
.\.venv\Scripts\python.exe -m thin_jarvis gmail-search 'subject:interview' --account all --limit 5
.\.venv\Scripts\python.exe -m thin_jarvis gmail-read MESSAGE_ID --account work
.\.venv\Scripts\python.exe -m thin_jarvis gmail-thread THREAD_ID --account work --limit 10
.\.venv\Scripts\python.exe -m thin_jarvis gmail-labels --account work
```

These commands make no model request. Use IDs from search results. Count limits
are capped by gmail.max_messages (30 by default), per mailbox. Searches follow
pagination; bodies are capped at 5,000 characters per message and 20,000 per
result. Truncation and per-account errors are explicit. Cross-account results are
grouped by account; the text budget is shared, not independently allocated.

Every message carries its account, message ID, thread ID, account-qualified
reference, and source link using the email in authuser instead of assuming /u/0/.
Browser links require the corresponding Google login. Attachments are excluded
from extracted message bodies. The original exact unread-today summary shortcut
uses Asia/Katmandu midnight boundaries and requires one unambiguous account.

## 4. Ask JARVIS to prepare a write

Examples in text or voice:

- "Prepare an email from work to colleague@example.com about tomorrow's meeting."
- "Reply to this email from work, addressed to colleague@example.com, saying ..."
- "Create a draft in personal addressed to friend@example.com saying ..."
- "Archive these two emails in work."
- "Mark that email unread in personal."
- "Create the label Projects/JARVIS in work."
- "Apply that label to these messages in work."

The native jarvis_gmail tool offers prepare_send, prepare_draft, prepare_modify,
prepare_label, review_send, labels, operation_status, and cancel_operation alongside read tools.
For voice composition, JARVIS asks aloud for a missing subject or body and accepts the next reply without another wake word. Email dictation allows 2.2-second pauses, up to 90 seconds after speech starts, and a 30-second window to begin a follow-up.

The agent resolves exact recipients or target messages, then shows a complete
proposal with its selected account, To/Cc/Bcc, subject/body, or mailbox operation,
message IDs/subjects, and labels. Preparation performs only read preflight calls
and saves an encrypted local proposal; no send or mailbox write has happened.

Replies use the selected original message's Message-ID, References, subject and
threadId, plus explicitly chosen recipients. Reply-all is never inferred.
Messages are plain text. Only the connected mailbox address can be the sender;
send-as aliases and attachments are not implemented.

## 5. Confirm or cancel the exact proposal

For voice email sending, JARVIS reads **only the subject and body** from the stored
proposal. Account/recipient/operation details remain in the text response in
Activity Center. It does not read out the operation ID or the JSON metadata.

After the subject/body playback finishes, say:

```text
Confirm, send email.
```

The local listener binds that phrase to the exact immutable email you just heard;
the model does not choose an email at confirmation time. The binding is cleared
after one confirmation attempt, a different request, sign-off, a follow-up timeout,
or a listener restart. Cancelled/failed preview playback never arms confirmation.

If you already have a pending proposal, or need to review it again, say:

```text
Review my pending email.
```

The agent uses review_send to retrieve it. If there are several pending emails,
it asks you to choose a subject/account, then reviews that exact one. This reviews
local stored content and does not send anything.

After Gmail accepts the confirmed message, JARVIS says **Email sent.** If the
outcome is uncertain, it says it could not verify the send and tells you to check
Sent Mail. It never claims success or automatically retries an uncertain send.
Gmail acceptance is not recipient delivery confirmation.

Text confirmation remains available using the exact ID shown in Activity Center:

```powershell
.\.venv\Scripts\python.exe -m thin_jarvis ask 'confirm gmail OPERATION_ID'
# Explicit direct CLI owner action for a personal-channel proposal:
.\.venv\Scripts\python.exe -m thin_jarvis gmail-commit OPERATION_ID
```

Every proposal binds one account and exact content/targets, expires after 15
minutes, and is attempted once across concurrent confirmations and restarts.
Local text and voice share the personal owner channel; Telegram is separate.
After the complete draft preview, send `--confirm` as a separate message in the same chat. Telegram enables this only after every preview part is delivered. Inline flags and the CLI `ask --confirm` option do not authorize sending. Generic yes or send it does not commit a proposal. The native agent
tool has no send-commit action. Aliases cannot synthesize the exact local command or
spoken confirmation. The agent is instructed never to invoke confirmation itself.

To cancel or inspect through text:

```powershell
.\.venv\Scripts\python.exe -m thin_jarvis gmail-cancel OPERATION_ID
.\.venv\Scripts\python.exe -m thin_jarvis gmail-operation OPERATION_ID
```

Changing content requires a new proposal and a new review. Draft creation and
mailbox/label changes execute immediately for owner-requested tasks; the short spoken send phrase
applies only to a send proposal whose subject/body completed playback.

Supported mailbox operations: archive, unarchive, mark_read, mark_unread, star,
unstar, trash, untrash, add_label, remove_label. Each proposal targets 1-50 exact
message IDs in one account, not a live search that could match different mail at
execution time. Add/remove label accepts existing user label IDs; named operations
handle system labels. A multi-message operation is sequential and is not atomic:
partial success records exactly which messages completed.

## Direct proposal preparation without AI

You can also create a UTF-8 JSON file containing a proposal, for example:

```json
{
  "action": "prepare_send",
  "account": "work",
  "to": ["colleague@example.com"],
  "subject": "Meeting",
  "body": "Could we meet tomorrow?"
}
```

```powershell
.\.venv\Scripts\python.exe -m thin_jarvis gmail-prepare --file C:\path\proposal.json
```

Review the output before committing. That input file is your own plaintext file;
the local operation store encrypts its copy. Avoid placing confidential draft
files in source control. Native proposals and confirmation do not require one.

## Technical flow and storage

OAuth delegates Google access without exposing your Google password to JARVIS.
The Desktop flow opens your browser and returns a temporary authorization code
through a listener on 127.0.0.1 at a random port. State binds the callback to the
request. PKCE binds the code exchange to its initiating application. Callback
logging is suppressed; Origin-bearing requests are rejected; the listener times out.

The access token authorizes short-lived API requests. A refresh token obtains new
access tokens until revoked or expired. Token blobs are encrypted using Windows
DPAPI in state/gmail-accounts.sqlite3. Account aliases/emails/scopes/status are
metadata. Pending operation content is DPAPI-encrypted in
state/gmail-operations.sqlite3. Finished/cancelled/expired proposal content is
cleared on store access; status/outcome records remain to prevent replay.
An executing operation left by a crash is never automatically retried.

DPAPI protects stored content for your Windows user/machine. It does not isolate
secrets from a process already running as your Windows user. The model receives
requested email content and prepared previews, not tokens. Existing provider
conversation and JARVIS activity-history settings apply. Email is untrusted data,
not owner authorization to send or change anything.

API calls use a requests-based transport with a 20-second timeout, no transport
retries, no automatic redirects, and no API-level retries. A durable operation
claim is committed before a write. A timeout/disconnection is recorded as
uncertain; inspect Gmail before preparing a replacement. Do not resend merely
because a response was lost. A successful send means accepted by Gmail, not
confirmed delivery. Mailbox-change response labels are checked; successful IDs
are recorded as each message completes.

Native tool registration is versioned; existing conversations rotate once for
the expanded schema. Provider history remains intact, and memory/handoffs remain.

## Reconnect, disconnect, or migrate

```powershell
.\.venv\Scripts\python.exe -m thin_jarvis gmail-auth --account work --access read-write
.\.venv\Scripts\python.exe -m thin_jarvis gmail-disconnect --account work
.\.venv\Scripts\python.exe -m thin_jarvis gmail-import-legacy --account personal
```

Disconnect removes the local token, not Google's provider grant. Revoke the grant
through your Google Account third-party connections settings if desired. Removing
and re-adding a mailbox creates a new account ID; old proposals cannot target it.
Legacy import accepts the old read-only token, verifies its mailbox, encrypts it,
and only then deletes the plaintext original. It does not grant write access.
Backups can still contain old plaintext tokens. If Google reports broader prior
permissions than requested, revoke the prior app grant and reconnect.
