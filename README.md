# Support Bot

[![Python](https://img.shields.io/badge/Python-3.9%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![python-telegram-bot](https://img.shields.io/badge/python--telegram--bot-v20%2B-26A5E4?logo=telegram&logoColor=white)](https://github.com/python-telegram-bot/python-telegram-bot)
[![MySQL](https://img.shields.io/badge/MySQL-MariaDB-4479A1?logo=mysql&logoColor=white)](https://www.mysql.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A Telegram-based help desk that connects customers with live support agents — with a keyword auto-reply layer, full conversation archiving, and operator ratings.

Built with [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) and MySQL. Three roles are supported out of the box: **clients**, **managers** (support agents), and **supervisors**.

---

## Table of contents

- [Features](#features)
- [How it works](#how-it-works)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Installation](#installation)
- [Configuration](#configuration)
- [Database](#database)
- [Running the bot](#running-the-bot)
- [Logging](#logging)
- [Security](#security)
- [License](#license)

---

## Features

### For clients

- **Onboarding via phone number** — the user shares their contact with one tap; no forms.
- **Instant auto-replies** — the first message is matched against a keyword knowledge base and answered immediately when a rule fits.
- **Feedback on auto-replies** — 👍 / 👎 buttons, plus a "contact a support agent" escalation button.
- **Live two-way chat** with a human agent, supporting text, photos, videos and documents.
- **Nothing gets lost** — messages sent while waiting in the queue are accumulated and handed to the agent who picks up the request.
- **Rate the conversation** — 👍 / 👎 and an optional free-text comment after the ticket is closed.

### For managers (support agents)

- **Control panel** listing every request waiting in the queue, each with a *Respond* button to claim it.
- **Relayed chat** — messages are copied between agent and client in both directions, media included.
- **Transfer client** — hand the conversation to another manager who currently has no active chat.
- **End conversation** — with a confirmation step; automatically prompts the client to rate the interaction.
- **Client history** — exports every past dialogue of the current client as a single HTML file.
- **Auto-reply builder** — create, view, edit and delete keyword → reply rules directly from Telegram.

### For supervisors

- **Assign managers** — promote any registered user to manager, browsing the full list or searching by username / phone number.
- **Dialogue archive** — browse or search closed conversations by client or operator contact; export any of them as a styled HTML transcript.
- **Operator ratings** — leaderboard of agents with 👍 / 👎 counts, positive percentage, and the latest client comments.
- **Auto-reply statistics** — like/dislike breakdown per rule, so you can see which canned answers actually help.

---

## How it works

Every client has a `support_status` that drives the whole lifecycle:

| Status | Meaning |
| :---: | --- |
| `3` | Registered and idle — the bot is waiting for the client to describe their question |
| `1` | Request queued — all managers have been notified |
| `2` | Active dialogue with a manager |
| `0` | Initial default — treated as a new request |

```mermaid
flowchart TD
    A["/start"] --> B{"Known user?"}
    B -->|No| C["Share phone number"]
    C --> D["status 3 - describe your question"]
    B -->|Yes| D
    D --> E{"Keyword match?"}
    E -->|Yes| F["Auto-reply sent"]
    F -->|Solved| G["Done"]
    F -->|"Not solved"| H["status 1 - queued"]
    E -->|No| H
    H --> I["Managers notified"]
    I --> J["Manager claims request"]
    J --> K["status 2 - live chat"]
    K --> L{"Manager action"}
    L -->|Transfer| K
    L -->|End| M["status 3 + rating prompt"]
    M --> N["Rating + comment"]
    N --> O["Archived"]
```

Conversations are stored as a single running transcript per dialogue, which is what makes the archive and client-history HTML exports possible.

**Auto-reply matching:** each rule holds a comma-separated keyword list. The client's message is lowercased and every rule is scored by how many of its keywords appear in it; the highest-scoring rule wins. If nothing matches, the request goes to a human.

---

## Tech stack

| Component | Notes |
| --- | --- |
| **Python 3.9+** | Required — the code uses built-in generic annotations (`tuple[bool, str]`) |
| **python-telegram-bot v20+** | Async API (`ApplicationBuilder`, `ContextTypes`, `run_polling`) |
| **PyMySQL** | MySQL driver, `DictCursor` |
| **MySQL / MariaDB** | Tables are created automatically on first run |

---

## Project structure

```
Support-Bot/
├── support_bot.py     # The whole bot: handlers, database access, HTML export
├── requirements.txt   # Python dependencies
├── .gitignore         # Keeps secrets and log files out of git
├── LICENSE
└── README.md
```

The bot is deliberately a single self-contained module — every handler, all database access and the HTML transcript export live in `support_bot.py`, so there is nothing to wire up beyond the config block at the top of the file.

---

## Installation

```bash
git clone https://github.com/Bened-dev/Support-Bot.git
cd Support-Bot

python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

`requirements.txt`:

```
python-telegram-bot>=20.0
PyMySQL>=1.0
```

---

## Configuration

All settings live in the `# ===== CREDENTIALS =====` block at the top of the bot file:

```python
# ===== CREDENTIALS =====
BOT_TOKEN = "your-telegram-bot-token"

DB_CONFIG = {
    'host': 'your-db-host',
    'port': 3306,
    'user': 'your-db-user',
    'password': 'your-db-password',
    'db': 'your-db-name',
    'charset': 'utf8mb4',
    'cursorclass': pymysql.cursors.DictCursor
}
# =========================
```

1. Get a bot token from [@BotFather](https://t.me/BotFather).
2. Create an empty MySQL database and a user with rights on it.
3. Fill in the values above.

> **Never commit real credentials.** See [Security](#security) below — for anything beyond local experimentation, read these from environment variables instead of hard-coding them.

---

## Database

Seven tables are created automatically on first start:

| Table | Purpose |
| --- | --- |
| `users` | Clients: Telegram ID, username, phone, `support_status`, pending question |
| `managers` | Support agents |
| `supervizers` | Supervisors *(note the spelling used by the schema)* |
| `messages` | One row per dialogue, holding the full transcript and an `active` flag |
| `ratings` | 👍 / 👎 (`1` / `0`) plus optional comment, linked to dialogue, client and agent |
| `auto_replies` | Keyword → reply rules |
| `auto_reply_feedback` | Per-rule like/dislike events |

### Bootstrapping the first supervisor

There is **no in-bot way to create a supervisor** — this is deliberate, since supervisors can promote managers. Insert the first one manually:

```sql
INSERT INTO supervizers (telegram_id, phone_number, tg_username)
VALUES (123456789, '+10000000000', 'your_telegram_username');
```

Use your numeric Telegram ID (ask [@userinfobot](https://t.me/userinfobot) if you don't know it). Once that row exists, send `/start` to the bot and the supervisor keyboard appears — from there you can promote users to managers through the UI.

---

## Running the bot

```bash
python support_bot.py
```

The bot uses long polling, so no public URL, webhook or reverse proxy is needed. On startup it creates any missing tables, then begins accepting updates.

---

## Logging

Logs are written to `support_bot.log` next to the script and mirrored to the console:

- rotated at midnight, one file per day
- 30 days retained
- UTF-8, format `timestamp | LEVEL | message`

Operational events (requests claimed, conversations transferred and closed, ratings received, auto-replies created) are logged at `INFO`; failures at `ERROR`.

---

## Security

This bot handles personal data — phone numbers and complete support transcripts. Please keep the following in mind before deploying or publishing:

- **Never commit real credentials.** A token or password pushed even once stays in git history forever and public repositories are scraped within seconds. Prefer environment variables:

  ```python
  import os
  BOT_TOKEN = os.environ["BOT_TOKEN"]
  DB_CONFIG = {
      'host': os.environ["DB_HOST"],
      'password': os.environ["DB_PASSWORD"],
      ...
  }
  ```

  and add a `.env` / `.gitignore` entry so local secrets never leave your machine.

- **If a secret has ever been committed, rotate it** — revoke the bot token via [@BotFather](https://t.me/BotFather) and change the database password. Deleting the line in a later commit is not enough.

- **Do not expose MySQL to the internet.** Keep port 3306 behind a firewall, VPN or SSH tunnel and grant the bot user only the privileges it needs.

- **Transcripts are personal data.** Consider your retention policy and applicable privacy law (GDPR and similar) before archiving conversations indefinitely.

---

## License

Released under the MIT License. See [`LICENSE`](LICENSE) for details.
