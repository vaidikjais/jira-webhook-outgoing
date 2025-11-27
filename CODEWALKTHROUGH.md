# 📚 Code Walkthrough - Jira Webhook Integration

Complete technical explanation of how this Jira webhook receiver works.

---

## 🎯 System Overview

```
Jira Cloud → ngrok → Your FastAPI App → SQLite Database
```

1. **Jira** sends webhook when you create/update issues
2. **ngrok** exposes your local app to the internet
3. **FastAPI** receives webhook, validates, stores, and processes
4. **SQLite** stores all data (raw events, tickets, comments)

---

## 📁 Project Structure

```
webhookJira/
├── app/
│   ├── __init__.py           # Makes 'app' a Python package
│   ├── main.py               # FastAPI application (entry point)
│   ├── config.py             # Configuration from .env
│   ├── models.py             # Database tables/models
│   ├── api/
│   │   └── webhooks.py       # Webhook endpoint handler
│   ├── db/
│   │   └── session.py        # Database connection setup
│   └── services/
│       └── processor.py      # Event processing logic
├── .env                      # Your secrets (not in git)
├── jira_demo.db             # SQLite database (created automatically)
└── run.sh                    # Quick start script
```

---

## 🔧 File-by-File Explanation

### **1. `.env` - Configuration File**

```bash
DATABASE_URL=sqlite+aiosqlite:///./jira_demo.db
WEBHOOK_SECRET=your-secret
```

**What it does:**

- Stores sensitive configuration
- `DATABASE_URL`: Where to store data (SQLite file path)
- `WEBHOOK_SECRET`: Token for authentication

**Why you need it:**

- Keeps secrets out of code
- Easy to change without modifying code
- Never committed to git

---

### **2. `app/config.py` - Settings Manager**

```python
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str
    webhook_secret: str

    class Config:
        env_file = ".env"

settings = Settings()
```

**What it does:**

- Reads `.env` file automatically using Pydantic
- Validates that all required settings exist
- Makes settings available throughout app

**Usage in other files:**

```python
from app.config import settings
db_url = settings.database_url  # Access any setting
```

---

### **3. `app/models.py` - Database Schema**

Defines 3 tables using SQLAlchemy ORM:

#### **Table 1: `raw_events`**

```python
class RawEvent(Base):
    id = Column(Integer, primary_key=True)
    event_id = Column(String(255), unique=True, nullable=False)
    payload_json = Column(JSON, nullable=False)
    received_at = Column(DateTime, default=datetime.utcnow)
    processed_at = Column(DateTime, nullable=True)
```

**Purpose:** Store EVERY webhook Jira sends (audit trail)

- `event_id`: Unique identifier (prevents duplicates)
- `payload_json`: Full raw JSON from Jira
- `received_at`: When webhook arrived
- `processed_at`: When we finished processing (null = pending)

**Why keep raw events?**

- Audit trail of all Jira activity
- Can reprocess if logic changes
- Debug issues by examining original payload

#### **Table 2: `tickets`**

```python
class Ticket(Base):
    id = Column(Integer, primary_key=True)
    source_issue_key = Column(String(100), unique=True)  # e.g., "KAN-7"
    title = Column(Text, nullable=False)
    description = Column(Text)
    status = Column(String(100))
    assignee = Column(String(255))
    created_at = Column(DateTime)
    updated_at = Column(DateTime)
```

**Purpose:** Normalized ticket data (clean, queryable)

- `source_issue_key`: Jira's issue key (unique constraint)
- `title`: Issue summary
- `status`: "To Do", "In Progress", "Done", etc.
- Updates automatically when issue changes in Jira

**Why normalize?**

- Fast queries (indexed columns)
- Consistent data format
- Easy to build features on top

#### **Table 3: `comments`**

```python
class Comment(Base):
    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id"))
    author = Column(String(255))
    body = Column(Text, nullable=False)
    created_at = Column(DateTime)
```

**Purpose:** Store comments on tickets

- `ticket_id`: Foreign key linking to parent ticket
- `author`: Who wrote the comment
- `body`: Comment text

---

### **4. `app/db/session.py` - Database Connection**

```python
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from app.config import settings

engine = create_async_engine(
    settings.database_url,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

AsyncSessionLocal = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
```

**What it does:**

- Creates async database connection pool
- `echo=True` (optional): Shows SQL queries in logs
- `get_db()`: Provides database session to endpoints

**Async benefits:**

- Non-blocking I/O operations
- Handle multiple requests simultaneously
- Better performance under load

**How it's used:**

```python
@app.post("/api/v1/webhooks/jira")
async def webhook(db: AsyncSession = Depends(get_db)):
    # 'db' is automatically provided by FastAPI
    # Automatically closed when function ends
```

---

### **5. `app/api/webhooks.py` - Webhook Endpoint**

This is the **heart** of your application!

```python
@router.post("/api/v1/webhooks/jira")
async def receive_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(validate_token),
):
```

**Step-by-step flow:**

#### **Step 1: Token Validation**

```python
def validate_token(request: Request) -> bool:
    token = request.headers.get("X-Webhook-Token")
    print(f"🔍 All headers: {dict(request.headers)}")

    if not token:
        # Jira Cloud doesn't send X-Webhook-Token
        # Uses x-hub-signature instead (HMAC)
        print("⚠️  No token header found - allowing request")
        return True

    if token != settings.webhook_secret:
        raise HTTPException(status_code=401)
    return True
```

**Current behavior:**

- Logs all headers for debugging
- If no `X-Webhook-Token`, allows request (Jira Cloud mode)
- If token present, validates against `.env` secret

**Production improvement:**

- Validate `x-hub-signature` header (HMAC-SHA256)
- Verify request came from Atlassian IPs

#### **Step 2: Compute Event ID**

```python
def compute_event_id(payload: dict) -> str:
    if "id" in payload:
        return str(payload["id"])
    if "webhookEventId" in payload:
        return str(payload["webhookEventId"])

    # Fallback: hash the entire payload
    payload_str = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(payload_str.encode()).hexdigest()[:32]
```

**Purpose:** Generate unique identifier for each webhook

- First tries Jira's built-in IDs
- Fallback to content hash (deterministic)
- Used for idempotency (prevent duplicates)

#### **Step 3: Check for Duplicate**

```python
result = await db.execute(
    select(RawEvent).where(RawEvent.event_id == event_id)
)
existing = result.scalar_one_or_none()

if existing:
    return {
        "status": "duplicate",
        "event_id": event_id,
        "message": "Event already received"
    }
```

**Idempotency in action:**

- Queries database for this event_id
- If exists, returns early (no processing)
- Prevents duplicate tickets if Jira retries

**Why important?**

- Network issues can cause retries
- Jira might resend webhook on failure
- Ensures data consistency

#### **Step 4: Store Raw Event**

```python
raw_event = RawEvent(
    event_id=event_id,
    payload_json=payload,
    received_at=datetime.utcnow(),
)
db.add(raw_event)
await db.commit()

print(f"✓ Received webhook: {event_id}")
```

**Fast path:**

- Saves full webhook to `raw_events` table
- Commits to database immediately
- This happens FAST (< 100ms typically)
- **Webhook endpoint returns before processing!**

#### **Step 5: Queue Background Processing**

```python
background_tasks.add_task(process_event, event_id, db)

return {
    "status": "received",
    "event_id": event_id,
    "message": "Webhook received and queued for processing"
}
```

**Background task pattern:**

- Adds processing to FastAPI's background queue
- **Returns 200 OK immediately** (Jira gets quick response)
- Processing happens after response is sent
- Prevents timeout issues

**Why this matters:**

- Jira expects response within 10 seconds
- Processing might take longer
- Background tasks allow slow processing without timeout

---

### **6. `app/services/processor.py` - Background Worker**

This runs AFTER the webhook endpoint returns!

```python
async def process_event(event_id: str, db: AsyncSession):
    """Process webhook event in background."""
```

**Step-by-step:**

#### **Step 1: Fetch Raw Event**

```python
result = await db.execute(
    select(RawEvent).where(RawEvent.event_id == event_id)
)
raw_event = result.scalar_one_or_none()

if not raw_event:
    print(f"✗ Event not found: {event_id}")
    return

payload = raw_event.payload_json
```

**What it does:**

- Loads the raw event we just saved
- Verifies it exists (shouldn't fail)
- Extracts the JSON payload

#### **Step 2: Route to Event Handler**

```python
event_type = payload.get("webhookEvent", "")

if "issue" in event_type:
    await _process_issue(db, payload)
elif "comment" in event_type:
    await _process_comment(db, payload)
else:
    print(f"⚠️  Unsupported event type: {event_type}")
```

**Event routing:**

- Checks event type from payload
- Dispatches to appropriate handler
- Extensible for new event types

**Supported events:**

- `jira:issue_created` → `_process_issue()`
- `jira:issue_updated` → `_process_issue()`
- `comment_created` → `_process_comment()`

#### **Step 3: Process Issue Event**

```python
async def _process_issue(db: AsyncSession, payload: dict):
    issue = payload.get("issue", {})
    fields = issue.get("fields", {})

    # Extract data safely
    issue_key = issue.get("key")
    title = fields.get("summary", "")
    description = fields.get("description", "")
    status = fields.get("status", {}).get("name")

    # Parse assignee (nested object)
    assignee_obj = fields.get("assignee")
    assignee = assignee_obj.get("displayName") if assignee_obj else None
```

**Data extraction:**

- Safely navigates nested JSON structure
- Uses `.get()` to handle missing fields
- Extracts human-readable values

**Jira JSON structure:**

```json
{
  "issue": {
    "key": "KAN-7",
    "fields": {
      "summary": "Issue title",
      "status": { "name": "To Do" },
      "assignee": { "displayName": "John" }
    }
  }
}
```

#### **Step 4: Parse Timestamps**

```python
def _parse_jira_date(date_str: str) -> datetime:
    """Parse Jira timestamp format."""
    if not date_str:
        return datetime.utcnow()
    try:
        return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
    except:
        return datetime.utcnow()
```

**Jira date format:** `2025-11-27T10:00:00.000+0000`

- ISO 8601 format
- Includes timezone
- Defensive parsing (fallback to now)

#### **Step 5: Upsert Ticket**

```python
result = await db.execute(
    select(Ticket).where(Ticket.source_issue_key == issue_key)
)
existing_ticket = result.scalar_one_or_none()

if existing_ticket:
    # UPDATE existing ticket
    existing_ticket.title = title
    existing_ticket.description = description
    existing_ticket.status = status
    existing_ticket.assignee = assignee
    existing_ticket.updated_at = updated_at
    print(f"  → Updated ticket: {issue_key}")
else:
    # INSERT new ticket
    ticket = Ticket(
        source_issue_key=issue_key,
        title=title,
        description=description,
        status=status,
        assignee=assignee,
        created_at=created_at,
        updated_at=updated_at,
    )
    db.add(ticket)
    print(f"  → Created ticket: {issue_key}")
```

**Upsert pattern:**

- Checks if ticket exists by `source_issue_key`
- Updates if exists, creates if new
- **Handles both `issue_created` and `issue_updated` with same code!**

**Why upsert?**

- Same logic for create/update events
- Idempotent (safe to run multiple times)
- Always reflects latest state

#### **Step 6: Process Comments**

```python
async def _process_comment(db: AsyncSession, payload: dict):
    issue_key = payload.get("issue", {}).get("key")
    comment = payload.get("comment", {})

    # Find parent ticket
    result = await db.execute(
        select(Ticket).where(Ticket.source_issue_key == issue_key)
    )
    ticket = result.scalar_one_or_none()

    if not ticket:
        # Ticket doesn't exist yet - skip comment
        print(f"  ⚠️  Ticket {issue_key} not found for comment")
        return

    # Create comment
    new_comment = Comment(
        ticket_id=ticket.id,
        author=comment.get("author", {}).get("displayName"),
        body=comment.get("body", ""),
        created_at=_parse_jira_date(comment.get("created")),
    )
    db.add(new_comment)
```

**Comment handling:**

- Requires parent ticket to exist
- Links via foreign key (`ticket_id`)
- Stores author and body

#### **Step 7: Mark as Processed**

```python
raw_event.processed_at = datetime.utcnow()
await db.commit()
print(f"✓ Processed event: {event_id}")
```

**Final step:**

- Updates `raw_events.processed_at` timestamp
- Commits all changes to database
- Logs success

---

### **7. `app/main.py` - FastAPI Application**

```python
app = FastAPI(
    title="Jira Webhook Demo",
    description="Simple webhook receiver for Jira events",
    version="1.0.0",
)
```

**Lifespan events:**

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    print("🚀 Starting Jira Webhook Demo")
    await init_db()
    yield
    # Shutdown
    print("👋 Shutting down")
    await close_db()

app = FastAPI(lifespan=lifespan)
```

**What happens:**

- `init_db()`: Creates database tables on startup
- `close_db()`: Cleans up connections on shutdown
- Runs automatically when app starts/stops

**Endpoints:**

#### **1. Root Endpoint**

```python
@app.get("/")
async def root():
    return {
        "service": "Jira Webhook Receiver",
        "status": "running",
        "endpoints": {
            "webhook": "/api/v1/webhooks/jira",
            "health": "/health",
            "docs": "/docs"
        }
    }
```

- **URL:** `http://localhost:8000/`
- **Purpose:** Info about service
- **Use case:** Quick check if app is running

#### **2. Health Check**

```python
@app.get("/health")
async def health():
    return {"status": "healthy"}
```

- **URL:** `http://localhost:8000/health`
- **Purpose:** Monitoring endpoint
- **Use case:** Load balancers, uptime monitors

#### **3. Webhook Endpoint** (from webhooks.py)

```python
app.include_router(webhook_router)
```

- **URL:** `POST http://localhost:8000/api/v1/webhooks/jira`
- **Purpose:** Receive Jira webhooks
- **Use case:** Jira sends events here

#### **4. API Documentation**

- **URL:** `http://localhost:8000/docs`
- **Auto-generated** by FastAPI (Swagger UI)
- **Interactive:** Test endpoints from browser

---

## 🔄 Complete Flow Diagram

```
User creates issue in Jira
   ↓
Jira Cloud sends POST request
   ↓ URL: https://your-ngrok-url.ngrok.io/api/v1/webhooks/jira
   ↓ Body: {"webhookEvent":"jira:issue_created", "issue":{...}}
   ↓ Headers: x-hub-signature, user-agent, etc.
   ↓
ngrok forwards to localhost:8000
   ↓
FastAPI receives at /api/v1/webhooks/jira
   ↓
validate_token(request)
   ↓ Logs headers for debugging
   ↓ Allows request (no X-Webhook-Token needed)
   ↓
compute_event_id(payload)
   ↓ Generates unique event_id
   ↓
Check database for duplicate
   ↓ SELECT * FROM raw_events WHERE event_id = ?
   ↓
If duplicate:
   ↓ Return {"status": "duplicate"}
   ↓ (End)
   ↓
If new:
   ↓ INSERT INTO raw_events (event_id, payload_json, received_at)
   ↓ COMMIT
   ↓
background_tasks.add_task(process_event)
   ↓
Return 200 OK to Jira
   ↓ {"status": "received", "event_id": "..."}
   ↓ (Jira happy! Webhook succeeded!)
   ↓
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Background processing starts (after response sent)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
   ↓
process_event(event_id, db)
   ↓
SELECT * FROM raw_events WHERE event_id = ?
   ↓ Load raw_event
   ↓
Extract event_type from payload
   ↓
If "issue" event:
   ↓ _process_issue(db, payload)
   ↓   ↓ Parse issue fields
   ↓   ↓ SELECT * FROM tickets WHERE source_issue_key = ?
   ↓   ↓
   ↓   ↓ If exists:
   ↓   ↓   ↓ UPDATE tickets SET title=?, status=?, ...
   ↓   ↓
   ↓   ↓ If new:
   ↓   ↓   ↓ INSERT INTO tickets (source_issue_key, title, ...)
   ↓   ↓
   ↓   ↓ Print: "→ Created/Updated ticket: KAN-7"
   ↓
If "comment" event:
   ↓ _process_comment(db, payload)
   ↓   ↓ Find parent ticket
   ↓   ↓ INSERT INTO comments (ticket_id, author, body, ...)
   ↓
UPDATE raw_events SET processed_at = NOW() WHERE id = ?
   ↓
COMMIT all changes
   ↓
Print: "✓ Processed event: {event_id}"
   ↓
Done! ✨
```

**Timing:**

- Webhook response: ~50-200ms (fast!)
- Background processing: ~100-500ms
- Total: < 1 second from Jira click to database

---

## 🔑 Key Concepts Explained

### **1. Idempotency**

```python
existing = await db.execute(
    select(RawEvent).where(RawEvent.event_id == event_id)
)
if existing.scalar_one_or_none():
    return {"status": "duplicate"}
```

**What:** Same webhook sent twice = processed only once
**Why:** Jira might retry if network fails
**How:** Check `event_id` before processing
**Benefit:** Data consistency, no duplicate tickets

### **2. Async/Await**

```python
async def webhook(...):
    await db.commit()
    return response
```

**What:** Non-blocking I/O operations
**Why:** Handle multiple webhooks simultaneously
**Benefit:** 1000+ requests/second possible
**Without async:** One webhook blocks all others

### **3. Background Tasks**

```python
background_tasks.add_task(process_webhook_event, ...)
return {"status": "received"}  # Returns immediately!
```

**What:** Response sent before processing completes
**Why:** Jira expects response < 10 seconds
**How:** FastAPI's built-in background task queue
**Benefit:** Slow processing won't timeout webhook

**Alternative (not used):**

- Celery + Redis (production, durable)
- RabbitMQ (message queue)
- AWS SQS (cloud queue)

### **4. Dependency Injection**

```python
async def webhook(db: AsyncSession = Depends(get_db)):
    # db is automatically provided!
    await db.execute(...)
    # db is automatically closed!
```

**What:** FastAPI automatically provides dependencies
**Why:** Clean code, automatic cleanup
**Benefit:** No manual connection management
**Pattern:** Service locator / dependency injection

### **5. Upsert Pattern**

```python
existing = await db.execute(select(Ticket).where(...))
if existing:
    # UPDATE
    existing.title = new_title
else:
    # INSERT
    db.add(Ticket(...))
```

**What:** Insert if new, update if exists
**Why:** Same code handles create/update events
**Benefit:** Idempotent, simpler logic
**Alternative:** `ON CONFLICT DO UPDATE` (SQL)

---

## 💻 Terminal Commands Reference

### **Required Every Time**

#### **Terminal 1: Start FastAPI App**

```bash
cd /Users/vaidikjaiswal/Desktop/webhookJira
source .venv/bin/activate
fastapi dev app/main.py
```

**What it does:**

- Activates Python virtual environment
- Starts FastAPI server on `localhost:8000`
- Enables auto-reload (restarts on code changes)

**When to run:** Every time you want to receive webhooks

**Signs it's working:**

```
Server started at http://127.0.0.1:8000
Documentation at http://127.0.0.1:8000/docs
Application startup complete.
```

#### **Terminal 2: Start ngrok Tunnel**

```bash
ngrok http 8000
```

**What it does:**

- Creates public HTTPS URL → your localhost
- Example: `https://abc123.ngrok.io` → `http://localhost:8000`
- Makes your local app accessible to Jira Cloud

**When to run:** Every time you restart your app

**⚠️ Important:** The ngrok URL changes each time you restart (unless you have paid plan)

**Signs it's working:**

```
Session Status                online
Forwarding                    https://xyz.ngrok.io -> http://localhost:8000
```

---

### **Optional Debugging Commands**

#### **Check Database Contents**

```bash
# View all tickets
sqlite3 jira_demo.db "SELECT source_issue_key, title, status FROM tickets;"

# View raw events
sqlite3 jira_demo.db "SELECT event_id, received_at, processed_at FROM raw_events;"

# View comments
sqlite3 jira_demo.db "SELECT t.source_issue_key, c.author, c.body FROM comments c JOIN tickets t ON c.ticket_id = t.id;"

# Count events
sqlite3 jira_demo.db "SELECT COUNT(*) FROM raw_events;"
```

#### **Test Webhook Locally**

```bash
curl -X POST http://localhost:8000/api/v1/webhooks/jira \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Token: GdykxvabXust9eAByiRC" \
  -d '{
    "webhookEvent": "jira:issue_created",
    "issue": {
      "key": "TEST-1",
      "fields": {
        "summary": "Test Ticket",
        "status": {"name": "To Do"},
        "created": "2025-11-27T10:00:00.000+0000"
      }
    }
  }'
```

**Expected response:**

```json
{ "status": "received", "event_id": "..." }
```

#### **Check App Health**

```bash
curl http://localhost:8000/health
```

**Expected response:**

```json
{ "status": "healthy" }
```

---

## 🌐 API Endpoints Summary

| Endpoint                | Method | Purpose               | Who Uses It      |
| ----------------------- | ------ | --------------------- | ---------------- |
| `/`                     | GET    | Service info          | You (browser)    |
| `/health`               | GET    | Health check          | Monitoring tools |
| `/docs`                 | GET    | Interactive API docs  | You (browser)    |
| `/api/v1/webhooks/jira` | POST   | Receive Jira webhooks | Jira Cloud       |

---

## 🚀 What Happens When You Create a Jira Issue

```
[Jira Cloud]
  ↓ You click "Create" in Jira
  ↓ Issue saved: KAN-7 "Fix login bug"
  ↓
[Jira Webhook System]
  ↓ Detects issue_created event
  ↓ Constructs JSON payload (6-10KB)
  ↓ POST to registered webhook URL
  ↓ Body: {"webhookEvent":"jira:issue_created","issue":{...}}
  ↓ Headers: x-hub-signature, user-agent, content-type
  ↓
[ngrok]
  ↓ Receives HTTPS request
  ↓ Forwards to localhost:8000
  ↓ Adds x-forwarded-* headers
  ↓
[FastAPI - webhooks.py]
  ↓ Receives at POST /api/v1/webhooks/jira
  ↓ Logs headers (debug mode)
  ↓ Validates token (currently skipped)
  ↓ Parses JSON body
  ↓ Computes event_id: "f908b791..."
  ↓ Checks for duplicate in database
  ↓ Saves to raw_events table
  ↓ Queues background_tasks.add_task()
  ↓ Returns 200 OK in ~100ms
  ↓
[Jira receives 200 OK]
  ↓ Webhook marked as successful
  ↓ Shows green checkmark in Jira
  ↓
[FastAPI Background Worker - processor.py]
  ↓ (Runs after response sent)
  ↓ Fetches raw_event from database
  ↓ Parses issue fields:
  ↓   - key: "KAN-7"
  ↓   - title: "Fix login bug"
  ↓   - status: "To Do"
  ↓   - assignee: null
  ↓ Checks if ticket exists
  ↓ Creates new ticket in database
  ↓ Updates raw_event.processed_at
  ↓ Commits transaction
  ↓ Logs: "→ Created ticket: KAN-7"
  ↓
[Database]
  ↓ raw_events: 1 row added
  ↓ tickets: 1 row added
  ↓ Total time: ~300ms
  ↓
Done! ✨
```

---

## 📚 Summary

**Two terminals always running:**

1. FastAPI app (`fastapi dev app/main.py`)
2. ngrok tunnel (`ngrok http 8000`)

**Three tables storing data:**

1. `raw_events` - Audit trail (every webhook)
2. `tickets` - Normalized issues (queryable)
3. `comments` - Issue comments (linked to tickets)

**Four key files:**

1. `webhooks.py` - Receives webhooks (fast response)
2. `processor.py` - Processes events (background)
3. `models.py` - Database schema (ORM)
4. `main.py` - FastAPI app (entry point)

**One workflow:**
Jira → ngrok → FastAPI → Background Task → SQLite → Success! ✨

---

## 🔧 Architecture Decisions

### **Why SQLite?**

- ✅ Zero configuration
- ✅ File-based (no server)
- ✅ Perfect for demos/local dev
- ❌ Not for production (use PostgreSQL)

### **Why Background Tasks?**

- ✅ Fast webhook response
- ✅ Built into FastAPI
- ✅ No external dependencies
- ❌ Not durable (in-memory only)
- 🚀 Production: Use Celery + Redis

### **Why Store Raw Events?**

- ✅ Audit trail
- ✅ Replay processing if bugs
- ✅ Debug issues
- ✅ Compliance/logging

### **Why Async/Await?**

- ✅ Handle 1000s of requests/sec
- ✅ Non-blocking I/O
- ✅ Modern Python best practice
- ❌ More complex than sync code

---

## 🎓 Learning Resources

**FastAPI:**

- [Official Tutorial](https://fastapi.tiangolo.com/tutorial/)
- [Async SQL](https://fastapi.tiangolo.com/advanced/async-sql-databases/)
- [Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/)

**SQLAlchemy:**

- [Async ORM Tutorial](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)

**Jira Webhooks:**

- [Webhook Events](https://developer.atlassian.com/cloud/jira/platform/webhooks/)
- [Webhook Payload Examples](https://developer.atlassian.com/cloud/jira/platform/webhooks/#event-payloads)

**ngrok:**

- [Getting Started](https://ngrok.com/docs/getting-started/)
