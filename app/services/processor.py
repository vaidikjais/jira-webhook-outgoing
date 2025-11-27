"""Simple processor for normalizing Jira events."""

from datetime import datetime
from typing import Dict, Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RawEvent, Ticket, Comment


async def process_event(event_id: str, db: AsyncSession) -> None:
    """
    Process a raw event: normalize and save to tickets/comments.
    
    Args:
        event_id: The event ID to process
        db: Database session
    """
    # Get raw event
    result = await db.execute(
        select(RawEvent).where(RawEvent.event_id == event_id)
    )
    raw_event = result.scalar_one_or_none()
    
    if not raw_event or raw_event.processed_at:
        return  # Already processed or not found
    
    payload = raw_event.payload_json
    
    # Handle issue events
    if "issue" in payload:
        await _process_issue(payload, db)
    
    # Handle comment events
    if "comment" in payload:
        await _process_comment(payload, db)
    
    # Mark as processed
    raw_event.processed_at = datetime.utcnow()
    await db.commit()


async def _process_issue(payload: Dict[str, Any], db: AsyncSession) -> None:
    """Process issue creation/update."""
    issue = payload.get("issue", {})
    issue_key = issue.get("key")
    
    if not issue_key:
        return
    
    fields = issue.get("fields", {})
    
    # Parse timestamps
    created_at = _parse_timestamp(fields.get("created")) or datetime.utcnow()
    updated_at = _parse_timestamp(fields.get("updated")) or datetime.utcnow()
    
    # Get assignee
    assignee_data = fields.get("assignee")
    assignee = assignee_data.get("displayName") if assignee_data else None
    
    # Check if ticket exists
    result = await db.execute(
        select(Ticket).where(Ticket.source_issue_key == issue_key)
    )
    ticket = result.scalar_one_or_none()
    
    if ticket:
        # Update existing ticket
        ticket.title = fields.get("summary", ticket.title)
        ticket.description = fields.get("description", ticket.description)
        ticket.status = fields.get("status", {}).get("name") if fields.get("status") else ticket.status
        ticket.assignee = assignee if assignee else ticket.assignee
        ticket.updated_at = updated_at
    else:
        # Create new ticket
        ticket = Ticket(
            source_issue_key=issue_key,
            title=fields.get("summary", ""),
            description=fields.get("description", ""),
            status=fields.get("status", {}).get("name") if fields.get("status") else None,
            assignee=assignee,
            created_at=created_at,
            updated_at=updated_at,
        )
        db.add(ticket)
        await db.flush()


async def _process_comment(payload: Dict[str, Any], db: AsyncSession) -> None:
    """Process comment creation."""
    comment_data = payload.get("comment", {})
    issue = payload.get("issue", {})
    issue_key = issue.get("key")
    
    if not issue_key or not comment_data:
        return
    
    # Find ticket
    result = await db.execute(
        select(Ticket).where(Ticket.source_issue_key == issue_key)
    )
    ticket = result.scalar_one_or_none()
    
    if not ticket:
        # Create ticket first if it doesn't exist
        await _process_issue(payload, db)
        result = await db.execute(
            select(Ticket).where(Ticket.source_issue_key == issue_key)
        )
        ticket = result.scalar_one_or_none()
    
    if ticket:
        # Create comment
        author_data = comment_data.get("author")
        author = author_data.get("displayName") if author_data else None
        created_at = _parse_timestamp(comment_data.get("created")) or datetime.utcnow()
        
        comment = Comment(
            ticket_id=ticket.id,
            author=author,
            body=comment_data.get("body", ""),
            created_at=created_at,
        )
        db.add(comment)


def _parse_timestamp(ts_str: str) -> datetime:
    """Parse Jira timestamp string."""
    if not ts_str:
        return None
    try:
        # Parse ISO format timestamp (e.g., "2024-01-01T12:00:00.000+0000")
        return datetime.fromisoformat(ts_str.replace('Z', '+00:00'))
    except:
        return None
