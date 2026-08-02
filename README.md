<div align="center">

# 📥 AI Inbox Triage

### Support tickets triaged by Claude, routed by n8n, and escalated to a person when the model is not sure

An n8n workflow classifies every incoming ticket through a FastAPI service backed by the
Anthropic API. Confident classifications are routed automatically; anything below the
confidence threshold pauses the execution and waits for a human on an approval page.
Both branches end in the same place – a Telegram notification and a row in the ticket log.

[![CI](https://github.com/sergiyclas/ai-inbox-triage/actions/workflows/ci.yml/badge.svg)](https://github.com/sergiyclas/ai-inbox-triage/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

</div>

---

## 🛠 Tech Stack

<div align="center">

**Orchestration**<br>
![n8n](https://img.shields.io/badge/n8n-2.33-EA4B71?logo=n8n&logoColor=white)
![Webhooks](https://img.shields.io/badge/Webhook%20%2B%20Wait%20resume-EA4B71)

**Classification**<br>
![Anthropic](https://img.shields.io/badge/Anthropic-Claude%20Haiku%204.5-D4A27F?logo=anthropic&logoColor=white)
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
![pytest](https://img.shields.io/badge/pytest-0A9EDC?logo=pytest&logoColor=white)
![Ruff](https://img.shields.io/badge/Ruff-D7FF64?logo=ruff&logoColor=black)

</div>

---

## 🎬 Demo

<div align="center">

![Demo](docs/demo.gif)

*The workflow with both branches on one canvas, an execution parked on the Wait node, a
reviewer reassigning a category to resume it, and the resulting statistics.*

**[▶ Watch the full video](docs/demo.mp4)**

</div>

<details>
<summary><b>Screenshots of every screen</b></summary>

<br>

**n8n canvas** – one classification step, one IF node, and the two branches it feeds

![n8n canvas](docs/01-n8n-canvas.png)

**Executions** – finished runs next to the ones still waiting on the `Wait for approval` node

![Paused execution](docs/02-n8n-execution-waiting.png)

**Approval queue** – every ticket the model was unsure about, with its own reasoning shown

![Approval queue](docs/03-approval-queue.png)

**Approval form** – confirm the suggested category and priority, or pick different ones

![Approval form](docs/04-approval-decision.png)

**After approving** – the ticket leaves the queue and the paused execution finishes

![Queue after approving](docs/05-approval-resumed.png)

**Statistics** – volume, category split, automatic versus human, average confidence

![Statistics](docs/06-stats.png)

**Ticket log** – the most recent tickets and who decided each one

![Recent tickets](docs/07-stats-recent.png)

**Telegram channel** – one notification per resolved ticket, from both branches

![Telegram channel](docs/08-telegram-channel.png)

</details>

---

## 🚀 Quick Start

### Requirements

- Docker and Docker Compose
- An Anthropic API key
- Optional: a Telegram bot token and channel id for notifications

### Run

```bash
git clone https://github.com/sergiyclas/ai-inbox-triage.git
cd ai-inbox-triage
cp .env.example .env          # set ANTHROPIC_API_KEY
docker compose up --build
```

Two containers come up: the triage API on **http://localhost:8501** and n8n on
**http://localhost:8578**.

### Import the workflow (once)

1. Open http://localhost:8578 and create the local owner account n8n asks for.
2. Start a new workflow, open the **⋯** menu in the header and choose **Import from file…**,
   then pick `workflows/inbox-triage.json`.
3. Click **Publish** and confirm in the dialog. The webhook goes live immediately.

The workflow needs no n8n credentials: every step is an HTTP call to the triage service,
which owns the Anthropic and Telegram secrets from your `.env`.

### Send some tickets

```bash
pip install httpx python-dotenv
python demo/send_tickets.py
```

26 sample tickets are posted to the webhook. Roughly two thirds are unambiguous and get
routed automatically; the rest land on **http://localhost:8501/approvals** waiting for you.
The numbers show up on **http://localhost:8501/stats**.

> The webhook is `http://localhost:8578/webhook/ticket` from your machine. Inside the compose
> network n8n calls itself as `http://n8n:5678/`, which is why `WEBHOOK_URL` is set to the
> in-network address – the triage service has to be able to reach the Wait node's resume URL.

---

## ✨ Features

### 🔀 Confidence-based routing

- One `IF` node compares the model's confidence against `CONFIDENCE_THRESHOLD`
- The threshold is read from the environment by the service and returned with every
  classification, so it lives in one place and stays visible on the canvas
- Raise it to send more work to people, lower it to automate more

### 🧑‍⚖️ Human in the loop, not human in the way

- Unsure tickets park on an approval page together with the paused execution's resume URL
- The reviewer sees the ticket, the suggested category and the model's own reasoning
- Approving posts back to the resume URL and the n8n execution continues where it stopped
- A failed resume is reported instead of silently swallowed; the ticket stays in the queue

### 🤖 Structured output, never parsed text

- Claude answers through a forced tool call with `strict: true` and `additionalProperties: false`
- Category and priority are enums, so an unexpected value is an error rather than a surprise
- Confidence is clamped to a probability and the whole response is validated before storage
- A failing model call returns `502` with the reason, not an empty classification

### 📣 Notifications and an audit trail

- Every resolved ticket is posted to a Telegram channel with the category, priority, the
  first sentence of the ticket and whether the AI or a person decided
- Telegram is optional: without a token the message is logged and the ticket is flagged
  as not notified, so the workflow still completes
- Every ticket, both classifications and the final decision are kept in SQLite

### 📊 Statistics that answer the real question

- How many tickets arrived, how many never needed a person, how many did
- Category and priority distribution, average confidence
- The most recent tickets with who decided each one

---

## 🏗 Architecture

```mermaid
flowchart LR
    IN([Ticket source<br/>webhook / demo generator]) -->|POST| N8N[n8n workflow]
    N8N -->|1 - classify| API[FastAPI triage service]
    API -->|forced tool use| CL[Anthropic API<br/>Claude]
    CL --> API
    API -->|category + priority + confidence + threshold| N8N
    N8N -->|confidence >= threshold| ROUTE[Resolve and notify]
    N8N -->|confidence < threshold| HITL[Approval page<br/>execution paused]
    HITL -->|approved / reassigned| ROUTE
    ROUTE --> TG[Telegram channel]
    ROUTE --> LOG[(SQLite ticket log)]
```

**Flow**

1. A ticket arrives on the n8n webhook.
2. n8n calls `POST /classify`. The service asks Claude through a forced tool call and stores
   the result, then answers with the classification, the configured threshold and a
   `needs_review` flag.
3. The `IF` node compares confidence with the threshold.
   - **At or above:** a `Set` node stamps `resolved_by = ai` and the flow goes straight on.
   - **Below:** `POST /approvals` parks the ticket with `$execution.resumeUrl`, and the `Wait`
     node pauses the execution until that URL is called.
4. A reviewer opens `/approvals`, confirms or changes the category, and the service posts the
   decision to the resume URL. n8n continues with `resolved_by = human`.
5. Both branches end in `POST /resolve`, which sends the Telegram notification and closes the
   ticket in the log.

**Project layout**

```
workflows/inbox-triage.json   the n8n workflow, imported through the UI
service/api/                  JSON endpoints and the two HTML pages
service/llm/                  Anthropic client, prompt and tool-use schema
service/storage/              SQLite ticket log
service/notify.py             Telegram Bot API client
static/                       approval queue and statistics pages
demo/send_tickets.py          26 sample tickets, obvious and ambiguous ones mixed
tests/                        classifier parsing, routing, both branches, notifications
```

---

## 📡 API

| Method | Endpoint | Called by | Description |
|:---|:---|:---|:---|
| `POST` | `/classify` | n8n | Classify a ticket and store it |
| `POST` | `/approvals` | n8n | Park a ticket for review with the execution's resume URL |
| `POST` | `/resolve` | n8n | Write the final decision, notify Telegram, close the ticket |
| `GET` | `/health` | probes | Service status and configuration, no tokens spent |
| `GET` | `/approvals` | browser | Approval queue page |
| `GET` | `/stats` | browser | Statistics page |
| `GET` | `/api/approvals` | browser | Tickets awaiting review, as JSON |
| `POST` | `/api/approvals/{id}` | browser | Submit a decision and resume the workflow |
| `GET` | `/api/stats` | browser | Summary and recent tickets, as JSON |
| `GET` | `/docs` | browser | OpenAPI documentation |

**Example**

```bash
curl -X POST http://localhost:8501/classify \
  -H 'Content-Type: application/json' \
  -d '{"subject": "I was charged twice", "body": "Two identical charges of 29 USD."}'
```

```json
{
  "ticket_id": 1,
  "category": "refund",
  "priority": "high",
  "confidence": 0.95,
  "reasoning": "Customer was double-charged and is asking for the duplicate to be returned.",
  "threshold": 0.8,
  "needs_review": false
}
```

---

## ⚙️ Configuration

| Variable | Description | Default |
|:---|:---|:---|
| `ANTHROPIC_API_KEY` | Anthropic API key | – |
| `ANTHROPIC_MODEL` | Model used for classification | `claude-haiku-4-5-20251001` |
| `CONFIDENCE_THRESHOLD` | Below this, a ticket goes to a human | `0.8` |
| `TELEGRAM_BOT_TOKEN` | Bot token from @BotFather; empty disables notifications | – |
| `TELEGRAM_CHAT_ID` | Channel or chat the bot posts to | – |
| `DATABASE_PATH` | SQLite ticket log | `data/tickets.db` |
| `TRIAGE_API_PORT` | Host port for the triage API | `8501` |
| `N8N_PORT` | Host port for the n8n editor | `8578` |
| `N8N_WEBHOOK_URL` | Where `demo/send_tickets.py` posts | `http://localhost:8578/webhook/ticket` |

---

## 🧪 Testing

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt pytest ruff
pytest
ruff check .
```

The suite runs without an API key and without n8n. The Anthropic client, the Telegram Bot API
and the resume call are all stubbed, so the tests cover the parts that are easy to get wrong:
parsing the forced tool call, rejecting values outside the schema, the threshold comparison at
its boundary, both routing branches, a failed resume leaving the ticket in the queue, and the
MarkdownV2 escaping in notifications.

---

## 🧩 Extending

The ticket source is deliberately abstracted behind a webhook. To triage real mail, put an
IMAP or mailbox trigger in front of the `Ticket received` node and map the message into
`{ "subject": ..., "body": ... }` – nothing downstream changes. The same applies to the
destination: `Resolve and notify` is one HTTP call, so a helpdesk, a queue or a database can
be added next to Telegram.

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
