"""Simple SQLAlchemy models for demo."""

from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    """Base class for models."""
    pass


class RawEvent(Base):
    """Store raw webhook payloads."""
    
    __tablename__ = "raw_events"
    
    id = Column(Integer, primary_key=True)
    event_id = Column(String(255), unique=True, nullable=False, index=True)
    payload_json = Column(JSON, nullable=False)
    received_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    processed_at = Column(DateTime, nullable=True)


class Ticket(Base):
    """Normalized tickets from Jira."""
    
    __tablename__ = "tickets"
    
    id = Column(Integer, primary_key=True)
    source_issue_key = Column(String(100), unique=True, nullable=False, index=True)
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(100), nullable=True)
    assignee = Column(String(255), nullable=True)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
    
    comments = relationship("Comment", back_populates="ticket", cascade="all, delete-orphan")


class Comment(Base):
    """Comments on tickets."""
    
    __tablename__ = "comments"
    
    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id"), nullable=False, index=True)
    author = Column(String(255), nullable=True)
    body = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False)
    
    ticket = relationship("Ticket", back_populates="comments")
