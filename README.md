<div align="center">

# 📥 AI Inbox Triage

### Reads your mailbox, writes the replies, and only interrupts you when it should

An n8n schedule polls the mailbox. A FastAPI service summarises every message and drafts the
reply it needs. A policy decides what may happen without you – filed, archived, answered – and
what has to wait, judged by how consequential the action is rather than by how sure the model
feels. Once or twice a day one digest tells you what happened and what is still yours.

[![CI](https://github.com/sergiyclas/ai-inbox-triage/actions/workflows/ci.yml/badge.svg)](https://github.com/sergiyclas/ai-inbox-triage/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

</div>

---

## 🛠 Tech Stack

<div align="center">

**Orchestration**<br>
![n8n](https://img.shields.io/badge/n8n-2.33-EA4B71?logo=n8n&logoColor=white)
![Schedule](https://img.shields.io/badge/Schedule%20%2B%20Wait%20resume-EA4B71)

**Mail**<br>
![IMAP](https://img.shields.io/badge/IMAP-read%20only%20polling-4B5563)
![SMTP](https://img.shields.io/badge/SMTP-replies-4B5563)
![Greenmail](https://img.shields.io/badge/Greenmail-demo%20mailbox-2E7D32)

**Reasoning**<br>
![Claude](https://img.shields.io/badge/Claude%20Haiku%204.5-D4A27F?logo=anthropic&logoColor=white)
![Tool use](https://img.shields.io/badge/Forced%20tool%20use-strict%20schema-D4A27F)

**Service**<br>
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-E92063?logo=pydantic&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)

**Notifications**<br>
![Telegram](https://img.shields.io/badge/Telegram%20Bot%20API-26A5E4?logo=telegram&logoColor=white)

**Infrastructure**<br>
![Docker](https://img.shields.io/badge/Docker%20Compose-2496ED?logo=docker&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
![pytest](https://img.shields.io/badge/pytest-150%20tests-0A9EDC?logo=pytest&logoColor=white)
![Ruff](https://img.shields.io/badge/Ruff-D7FF64?logo=ruff&logoColor=black)

</div>

---

## 🎬 Demo

<div align="center">

![Demo](docs/demo.gif)

*A morning of mail: the schedule reads the mailbox, most of it never reaches a person, and the
few messages that matter arrive as drafts waiting for one click.*

**[▶ Watch the full video](docs/demo.mp4)**

</div>

<details>
<summary><b>Screenshots of every screen</b></summary>

<br>

**Mailbox scheduler** – when to look, and when to report. Two chains, no credentials.

![Scheduler workflow](docs/01-n8n-scheduler.png)

**Triage of one message** – summarise, draft, then the branch that decides who acts

![Triage workflow](docs/02-n8n-triage.png)

**Runs** – finished ones next to the conversations paused on `Wait for the verdict`

![Executions](docs/03-n8n-executions.png)

**Review queue** – the summary, the reason it was held back, and the draft you can edit

![Review queue](docs/04-review-queue.png)

**Editing a reply** – send it, park it in Drafts, or decide nothing needs to go out

![Editing a draft](docs/05-review-editing.png)

**Mailbox** – what arrived, what happened to it, and the policy that decided

![Mailbox overview](docs/06-inbox-overview.png)

**The digest, and deciding from it** – tapping a name shows the full draft, and the
decisions sit under the text they would send

![Telegram digest](docs/07-telegram-digest.png)

</details>

---

## 🚀 Quick Start

### Requirements

- Docker and Docker Compose
- An API key for the model
- Optional: a Telegram bot token, and your own mailbox when you are ready for real mail

### Run

```bash
git clone https://github.com/sergiyclas/ai-inbox-triage.git
cd ai-inbox-triage
cp .env.example .env          # set ANTHROPIC_API_KEY
docker compose up --build
```

Three containers come up: the triage service on **http://localhost:8501**, n8n on
**http://localhost:8578**, and a throwaway **Greenmail** mail server so you have a working
mailbox without touching your own.

### Import the workflows (once)

1. Open http://localhost:8578 and create the local owner account n8n asks for.
2. Start a new workflow, open the **⋯** menu and choose **Import from file…**, then pick
   `workflows/01-mailbox-scheduler.json`. Click **Publish**.
3. Repeat for `workflows/02-triage-one-email.json`.

Neither workflow needs an n8n credential. The service owns the mailbox, the model key and the
Telegram token, so there is no credential dialog anywhere in the setup.

### Fill the demo mailbox

```bash
pip install httpx python-dotenv
python demo/seed_mailbox.py
```

22 synthetic messages: newsletters, machine notices, a recruiter, a friend, two clients and an
overdue invoice. The scheduler picks them up within five minutes, or you can run the
**Mailbox scheduler** workflow by hand.

Then open **http://localhost:8501/review** for what needs you and
**http://localhost:8501/inbox** for everything else.

### Point it at real mail

Set `IMAP_HOST`, `IMAP_USER` and `IMAP_PASSWORD` to your own provider. For Gmail that is
`imap.gmail.com`, port 993, and an **App Password** – not your normal password. Nothing else
changes. Leave `auto_send_enabled` off in `policy.json` for the first week: the service will
read your mail and leave the replies in your Drafts folder for you to send.

---

## ✨ Features

### 📬 One digest, not one ping per email

- The per-message loop is silent on purpose
- Twice a day, one Telegram message: how much arrived, what was handled without you, who is
  waiting, and a link straight to the queue
- Messages already reported are not repeated; anything still waiting is
- A quiet period sends nothing at all

### 📱 Decide from the digest, but only after reading the draft

- The digest itself offers one button per waiting message: **show me the draft**. It never
  offers to send something you have not seen
- Tapping it posts the full reply, and *those* buttons send it, park it in Drafts, or dismiss it
- `/list` pulls the queue as it is right now, `/show 3` opens one draft, `/edit 3 …` replaces
  a draft and `/add 3 …` appends to it, `/status` says whether the service is up and how it is
  configured, `/digest` sends the summary early
- A decided draft is **rewritten into its outcome** rather than answered with a new message,
  so the chat stays a list of what happened instead of a pile of receipts
- Telegram is long-polled, so a tap lands in about a second; a toast alone would be invisible
  in a channel, which is why every outcome is visible in the message itself
- A tap resumes the same paused n8n run the web queue would have resumed, so both front ends
  end in exactly the same place

### ⚖️ The gate is on consequence, not on doubt

- A misfiled newsletter costs nothing, so newsletters are filed without asking
- A reply that mentions an IBAN reaches you at confidence 1.00
- `policy.json` says which categories are automatic, which are conditional and which always
  reach a person – config, not code
- Every decision records **why**, and the queue shows you that reason

### ✍️ Drafts, not labels

- The model writes the reply you could send, in the language of the incoming message
- The queue shows it in an editable box: send it, park it in Drafts, or dismiss it
- Approving resumes the n8n run that has been paused since the message arrived
- Your edits are what actually gets sent, and they are kept in the log

### 🛡 Guardrails that no confidence score can override

- **Kill switch** – with `auto_send_enabled` off the service never sends on its own initiative
- **Sensitive patterns** – money, contracts, credentials and one-time codes force a review
- **Rate limit** – a capped number of automatic replies per hour, so a loop cannot empty
  itself into someone's inbox
- **Never answer a machine** – `noreply@`, `Auto-Submitted` and mailing lists are refused a
  reply before the model is even asked, which is also what stops auto-responder ping-pong
- A missing, unparseable or broken policy file degrades to *always ask*, never to *just do it*

### 🪶 Cheap by construction

- Half a normal mailbox is decided from headers alone – `List-Unsubscribe`, `Precedence: bulk`,
  `Auto-Submitted` – and never costs a token
- The drafting call only happens for messages that should get a reply
- Polling never touches message flags: the service keeps a UID watermark, so pointing this at
  a personal inbox leaves everything unread

---

## 🏗 Architecture

```mermaid
flowchart LR
    SCHED([n8n schedule<br/>every 5 min]) -->|poll| API[FastAPI triage service]
    API <-->|IMAP, read only| BOX[(Mailbox)]
    API -->|one run per message| WF[n8n triage workflow]
    WF -->|analyse| API
    API -->|forced tool use| CL[Claude]
    CL --> API
    WF -->|policy cleared it| ACT[Carry it out]
    WF -->|held back| Q[Review queue<br/>run paused]
    Q -->|your verdict| ACT
    ACT --> DRAFT[Draft in the mailbox]
    ACT --> SENT[Reply sent]
    ACT --> LOG[(SQLite log)]
    DIG([n8n schedule<br/>08:00 and 18:00]) --> API
    API --> TG[Telegram digest]
```

**Flow**

1. The schedule calls `POST /emails/poll`. The service reads everything above its UID
   watermark, throws out what the headers already answer, and hands the rest back.
2. n8n splits the batch so each message becomes **its own run** – a conversation waiting for you
   blocks only itself.
3. `POST /emails/{id}/analyze` summarises the message, and where a reply is due, writes it. It
   also returns the policy's verdict, so the branch on the canvas is one comparison.
4. Cleared → `POST /emails/{id}/execute` right away. Held back → the message is parked with the
   run's resume URL and the `Wait` node pauses.
5. You open the queue, edit if you want, and choose. That resumes the paused run, which calls
   `execute` with your text.
6. Twice a day the second schedule calls `POST /digest`.

**Project layout**

```
workflows/                    two n8n workflows, imported through the UI
service/mail/                 IMAP polling, RFC 822 parsing, drafts and SMTP
service/llm/analyzer.py       triage tool call plus the drafting call
service/policy.py             who may act without asking
service/digest.py             the one scheduled notification
service/telegram_buttons.py   showing a draft, deciding it, editing it from the chat
service/verdict.py            one code path for the web queue and the Telegram buttons
service/api/                  endpoints and the two pages
policy.json                   the rules, as config
demo/seed_mailbox.py          22 synthetic messages
tests/                        150 tests, no API key and no mail server needed
```

---

## 📡 API

| Method | Endpoint | Called by | Description |
|:---|:---|:---|:---|
| `POST` | `/emails/poll` | n8n | Read new mail, store it, return what needs the model |
| `POST` | `/emails/{id}/analyze` | n8n | Summarise, draft a reply, apply the policy |
| `POST` | `/emails/{id}/approvals` | n8n | Park the message with the run's resume URL |
| `POST` | `/emails/{id}/execute` | n8n | File, archive, draft or send |
| `POST` | `/digest` | n8n | Send the scheduled summary |
| `POST` | `/telegram/poll` | n8n | Apply the buttons and commands from Telegram |
| `GET` | `/review` | browser | The review queue |
| `GET` | `/inbox` | browser | What arrived and what happened to it |
| `GET` | `/api/approvals` | browser | Messages awaiting a verdict |
| `POST` | `/api/approvals/{id}` | browser | Your verdict; resumes the paused run |
| `GET` | `/api/overview` | browser | Counts, outcomes and the active policy |
| `GET` | `/api/digest/preview` | browser | Render the digest without sending it |
| `GET` | `/health` | probes | Configuration and posture, no tokens spent |

**Example**

```bash
curl -X POST http://localhost:8501/emails/12/analyze
```

```json
{
  "email_id": 12,
  "summary": "A recruiter is asking whether you are open to a remote Senior AI Engineer role.",
  "category": "recruiter",
  "needs_reply": true,
  "urgency": "this_week",
  "proposed_action": "reply",
  "draft_reply": "Hi Tanya,\n\nThanks for reaching out. I am interested in hearing more...",
  "confidence": 0.95,
  "decision": "approve",
  "decision_reason": "auto-send is switched off"
}
```

---

## ⚙️ Configuration

Secrets and endpoints live in `.env`; the rules live in `policy.json`.

| Variable | Description | Default |
|:---|:---|:---|
| `ANTHROPIC_API_KEY` | Key for the model | – |
| `ANTHROPIC_MODEL` | Model used for triage and drafting | `claude-haiku-4-5-20251001` |
| `IMAP_HOST` / `IMAP_PORT` | Mailbox to read | `greenmail` / `3143` |
| `IMAP_USER` / `IMAP_PASSWORD` | Mailbox credentials | `me@example.com` / `demo` |
| `IMAP_SSL` | TLS on connect (`true` for real providers) | `false` |
| `IMAP_DRAFTS_FOLDER` | Where drafts are appended | `Drafts` |
| `ARCHIVE_ENABLED` | Allow moving mail out of the inbox | `false` |
| `SMTP_HOST` / `SMTP_PORT` | Where replies are sent; empty means drafts only | `greenmail` / `3025` |
| `MAIL_SIGNATURE` | Appended to every reply | – |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | Digest destination; empty disables it | – |
| `PUBLIC_URL` | What the digest links back to. Telegram rejects link buttons to a private address, so on localhost the digest ships with its decision buttons and no links | `http://localhost:8501` |
| `POLICY_PATH` | The rules file | `policy.json` |
| `DATABASE_PATH` | SQLite log | `data/triage.db` |

| `policy.json` | Description | Default |
|:---|:---|:---|
| `auto_send_enabled` | Whether the service may send on its own initiative | `false` |
| `confidence_threshold` | Cut-off for the `auto_if_confident` categories | `0.8` |
| `max_auto_sends_per_hour` | Cap on automatic replies | `10` |
| `rules` | Per-category mode: `auto`, `auto_if_confident`, `always_human` | see the file |
| `never_auto_send.body_patterns` | Patterns that force a review whatever the model thinks | money, contracts, codes |

---

## 🧪 Testing

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt pytest ruff
pytest
ruff check .
```

150 tests, no API key and no mail server required. They cover the parts that are easy to get
wrong: header pre-filters and body extraction from real message shapes, the forced tool call
and everything the analyser refuses to accept from the model, every branch of the policy
including its failure modes, the threading headers on a reply, the kill switch, and a resume
that fails leaving the message in the queue rather than losing it.

---

## 🔒 What this does with your mail

Worth being explicit, since the input is your inbox.

- **Message text is sent to the model API** for summarising and drafting. If your mailbox
  carries anything under an NDA, do not point this at it.
- **Reading never modifies the mailbox.** No flags, no moves, no deletions – the poller uses a
  UID watermark instead of the `\Seen` flag.
- **Nothing is sent on the service's own initiative** until you turn `auto_send_enabled` on.
- **Nothing real is in this repository.** Every message in the demo, the screenshots and the
  recording comes from the synthetic mailbox in `demo/seed_mailbox.py`.

---

## 📬 Contact

**Serhiy Dzen** – AI Software Engineer

[![Email](https://img.shields.io/badge/Email-sergiyclas@gmail.com-EA4335?logo=gmail&logoColor=white)](mailto:sergiyclas@gmail.com)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-in/sergiyclas-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/sergiyclas/)
[![GitHub](https://img.shields.io/badge/GitHub-sergiyclas-181717?logo=github&logoColor=white)](https://github.com/sergiyclas)

---

<div align="center">

Licensed under the [MIT License](LICENSE)

</div>
