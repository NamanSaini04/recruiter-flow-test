"""Interfaces for future interview integrations; no external services are wired.

These are deliberately unavailable and must not be interpreted as a meeting,
recording, transcript or assessment. Future providers need a separate review.
"""
from dataclasses import dataclass
from typing import Protocol


class InterviewIntegrationUnavailable(RuntimeError):
    """The requested integration is not connected or implemented."""


@dataclass(frozen=True)
class CalendarEventDraft:
    starts_at: str
    duration_minutes: int


@dataclass(frozen=True)
class ExternalEventReceipt:
    provider_event_id: str


@dataclass(frozen=True)
class VideoSessionReceipt:
    provider_session_id: str


@dataclass(frozen=True)
class TranscriptReceipt:
    provider_transcript_id: str


class CalendarAdapter(Protocol):
    def create_event(self, draft: CalendarEventDraft) -> ExternalEventReceipt: ...


class VideoAdapter(Protocol):
    def create_session(self) -> VideoSessionReceipt: ...


class TranscriptAdapter(Protocol):
    def process(self, transcript_text: str) -> TranscriptReceipt: ...


class UnavailableCalendarAdapter:
    def create_event(self, draft: CalendarEventDraft) -> ExternalEventReceipt:
        raise InterviewIntegrationUnavailable("Calendar integration is not connected.")


class UnavailableVideoAdapter:
    def create_session(self) -> VideoSessionReceipt:
        raise InterviewIntegrationUnavailable("Video integration is not connected.")


class UnavailableTranscriptAdapter:
    def process(self, transcript_text: str) -> TranscriptReceipt:
        raise InterviewIntegrationUnavailable("Transcript processing is not connected.")


def integration_capabilities():
    """Public-safe labels only; no fictional booking or derived assessment."""
    return {
        "mode": "fictional_demonstration_only",
        "calendar": {"state": "not_connected", "message": "No calendar event or invitation is created."},
        "video": {"state": "not_connected", "message": "No video meeting or recording is created."},
        "transcript": {"state": "not_connected", "message": "No transcript is captured or processed."},
    }
