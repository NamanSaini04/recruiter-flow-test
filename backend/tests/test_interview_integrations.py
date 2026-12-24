"""Offline checks for the intentionally unavailable interview adapters."""
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from interview_integrations import (
    CalendarEventDraft, InterviewIntegrationUnavailable, UnavailableCalendarAdapter,
    UnavailableTranscriptAdapter, UnavailableVideoAdapter, integration_capabilities,
)


def test_capabilities_disclose_no_live_services():
    result = integration_capabilities()
    assert result["mode"] == "fictional_demonstration_only"
    assert all(result[name]["state"] == "not_connected" for name in ("calendar", "video", "transcript"))
    assert "No calendar event" in result["calendar"]["message"]
    assert "No video meeting" in result["video"]["message"]
    assert "No transcript" in result["transcript"]["message"]


def test_unavailable_adapters_do_not_make_external_calls_or_return_outputs():
    with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
        actions = (
            lambda: UnavailableCalendarAdapter().create_event(CalendarEventDraft("2026-12-29T10:00:00Z", 30)),
            lambda: UnavailableVideoAdapter().create_session(),
            lambda: UnavailableTranscriptAdapter().process("fictional transcript"),
        )
        for action in actions:
            with pytest.raises(InterviewIntegrationUnavailable):
                action()
