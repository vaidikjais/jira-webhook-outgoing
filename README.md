# Jira Webhook Demo 🚀

A minimal FastAPI application that receives Jira webhooks and stores them in SQLite. Perfect for learning webhook integration and local development.

## ✨ Features

- ✅ Receive Jira webhook events (issues, comments)
- ✅ Store raw events and parsed tickets
- ✅ SQLite database (zero configuration)
- ✅ Background processing with FastAPI BackgroundTasks
- ✅ Idempotent event handling (prevents duplicates)
- ✅ Auto-generated API documentation

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- [ngrok](https://ngrok.com/) (for exposing local server to Jira)

### 1. Setup Environment

```bash
# Clone/navigate to project
cd webhookJira

# Create virtual environment with uv
uv venv

# Install dependencies
uv pip install -r requirements.txt
```

### 2. Configure Environment

Create a `.env` file (or copy from `.env.example`):

```bash
DATABASE_URL=sqlite+aiosqlite:///./jira_demo.db
WEBHOOK_SECRET=your-secret-token
```

The `WEBHOOK_SECRET` can be any string - it's for your reference (Jira Cloud uses HMAC signatures instead).

### 3. Start the Application

**Terminal 1 - FastAPI Server:**

```bash
source .venv/bin/activate
fastapi dev app/main.py
```

Server starts at `http://127.0.0.1:8000`

**Terminal 2 - ngrok Tunnel:**

```bash
ngrok http 8000
```

Copy the HTTPS URL (e.g., `https://abc123.ngrok.io`)

### 4. Test Locally

```bash
curl -X POST http://127.0.0.1:8000/api/v1/webhooks/jira \
  -H "Content-Type: application/json" \
  -d '{
    "webhookEvent": "jira:issue_created",
    "issue": {
      "key": "TEST-1",
      "fields": {
        "summary": "Test Issue",
        "status": {"name": "To Do"},
        "created": "2025-11-27T10:00:00.000+0000"
      }
    }
  }'
```

**Expected Response:**

```json
{ "status": "received", "event_id": "..." }
```

## 🔗 Connect to Jira

### Register Webhook in Jira

1. Go to **Jira Settings** → **System** → **WebHooks**
2. Click **"+ Create a WebHook"**
3. Configure:
   - **Name:** `FastAPI Local Webhook`
   - **Status:** ✅ Enabled
   - **URL:** `https://YOUR_NGROK_URL.ngrok.io/api/v1/webhooks/jira`
   - **Events:** Select events (Issue created, updated, Comment created)
4. **Optional:** Set a webhook secret in Jira (stored for verification, but not currently validated)
5. Click **"Create"**

### Test It

1. Create an issue in Jira
2. Watch your FastAPI terminal for logs
3. Query the database:

```bash
sqlite3 jira_demo.db "SELECT source_issue_key, title, status FROM tickets;"
```

## 📊 Database

SQLite database with three tables:

| Table        | Purpose                     | Key Fields                                        |
| ------------ | --------------------------- | ------------------------------------------------- |
| `raw_events` | Audit trail of all webhooks | `event_id`, `payload_json`, `received_at`         |
| `tickets`    | Normalized Jira issues      | `source_issue_key`, `title`, `status`, `assignee` |
| `comments`   | Issue comments              | `ticket_id`, `author`, `body`                     |

**Query Examples:**

```bash
# View all tickets
sqlite3 jira_demo.db "SELECT source_issue_key, title, status FROM tickets;"

# View recent events
sqlite3 jira_demo.db "SELECT event_id, received_at, processed_at FROM raw_events ORDER BY received_at DESC LIMIT 10;"

# View comments with tickets
sqlite3 jira_demo.db "SELECT t.source_issue_key, c.author, c.body FROM comments c JOIN tickets t ON c.ticket_id = t.id;"
```

## 🌐 API Endpoints

| Endpoint                | Method | Purpose                                    |
| ----------------------- | ------ | ------------------------------------------ |
| `/`                     | GET    | Service information                        |
| `/health`               | GET    | Health check                               |
| `/docs`                 | GET    | Interactive API documentation (Swagger UI) |
| `/api/v1/webhooks/jira` | POST   | Receive Jira webhooks                      |

Visit `http://localhost:8000/docs` for interactive API documentation.

## 📁 Project Structure

```
webhookJira/
├── app/
│   ├── main.py              # FastAPI application
│   ├── config.py            # Settings from .env
│   ├── models.py            # Database models (ORM)
│   ├── api/
│   │   └── webhooks.py      # Webhook endpoint handler
│   ├── db/
│   │   └── session.py       # Database connection
│   └── services/
│       └── processor.py     # Event processing logic
├── .env                     # Configuration (create from .env.example)
├── jira_demo.db            # SQLite database (auto-created)
├── requirements.txt         # Python dependencies
└── CODEWALKTHROUGH.md      # Detailed code explanation
```

## 📚 Documentation

- **[CODEWALKTHROUGH.md](CODEWALKTHROUGH.md)** - Comprehensive technical explanation of how everything works
- **[API Docs](http://localhost:8000/docs)** - Interactive API documentation (when server is running)

## 🔍 How It Works

```
Jira Cloud → ngrok → FastAPI → SQLite
```

1. **Jira** sends webhook when you create/update issues
2. **ngrok** exposes your local app to the internet (temporary public URL)
3. **FastAPI** receives webhook, validates, stores raw event
4. **Background task** processes event and updates normalized tables
5. **SQLite** stores all data for querying

See [CODEWALKTHROUGH.md](CODEWALKTHROUGH.md) for detailed technical explanation.

## 🛠️ Development

### Run Tests (Coming Soon)

```bash
pytest
```

### View Logs

All logs appear in Terminal 1 where FastAPI is running. Look for:

- `✓ Received webhook: {event_id}` - Webhook received
- `→ Created ticket: {issue_key}` - Ticket created
- `→ Updated ticket: {issue_key}` - Ticket updated
- `✓ Processed event: {event_id}` - Processing complete

### Debug Mode

The app runs with SQLAlchemy `echo=True`, showing all SQL queries in logs. This helps understand what's happening in the database.

## ⚙️ Configuration

All configuration is in `.env`:

```bash
# Database (SQLite file path)
DATABASE_URL=sqlite+aiosqlite:///./jira_demo.db

# Webhook authentication (optional, for reference)
WEBHOOK_SECRET=your-secret-token
```

## ⚠️ Important Notes

**This is a demo application - NOT production-ready!**

- Uses SQLite (single file, not suitable for high traffic)
- Background tasks are in-memory (not durable)
- No authentication beyond basic logging
- ngrok URL changes on restart (use paid plan for static URLs)

**For production deployment, consider:**

- PostgreSQL instead of SQLite
- Celery + Redis for durable task queue
- Proper HMAC signature verification (`x-hub-signature`)
- Rate limiting and monitoring
- Error tracking (e.g., Sentry)

## 🆘 Troubleshooting

### Webhook shows "Failed" in Jira

**Check:**

1. Is FastAPI running? (`fastapi dev app/main.py`)
2. Is ngrok running? (`ngrok http 8000`)
3. Is the URL correct in Jira? (Should include `/api/v1/webhooks/jira`)

### Events not appearing in logs

**Check ngrok web interface:**

```
http://localhost:4040
```

Shows all HTTP requests coming through ngrok.

### Database locked errors

SQLite doesn't handle high concurrency well. For production, use PostgreSQL.

### ngrok URL changed

Restart ngrok and update the webhook URL in Jira settings.

## 📖 Learning Resources

- [FastAPI Documentation](https://fastapi.tiangolo.com/)
- [Jira Webhook Events](https://developer.atlassian.com/cloud/jira/platform/webhooks/)
- [SQLAlchemy Async ORM](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
- [ngrok Documentation](https://ngrok.com/docs)

## 🤝 Contributing

This is a learning/demo project. Feel free to fork and experiment!

## 📄 License

MIT License - feel free to use for learning and development.

---

**Built with ❤️ using FastAPI, SQLAlchemy, and SQLite**
