import logging
from email.message import Message
from urllib.error import HTTPError

from exerciseai import diag
from exerciseai.agent import run_agent
from exerciseai.feedback import MemoryFeedbackStore
from exerciseai.understand import Understanding


def test_failure_line_has_the_error_kind_and_status_but_no_message(caplog):
    error = HTTPError("http://x", 503, "This model is busy: my private note", Message(), None)
    with caplog.at_level(logging.INFO, logger="exerciseai"):
        diag.failure("plan", error)
    line = caplog.records[-1].getMessage()
    assert "where=plan" in line and "error=HTTPError" in line and "status=503" in line and "model=" in line
    assert "busy" not in line and "private" not in line


def test_failure_line_for_an_error_without_a_status(caplog):
    with caplog.at_level(logging.INFO, logger="exerciseai"):
        diag.failure("search", TimeoutError("secret detail"))
    line = caplog.records[-1].getMessage()
    assert "error=TimeoutError" in line and "status" not in line and "secret" not in line


def test_a_run_logs_one_summary_line_without_the_message(caplog, tmp_path):
    with caplog.at_level(logging.INFO, logger="exerciseai"):
        run_agent("morgan", "my shoulder note XYZ", trace_dir=None, feedback_store=MemoryFeedbackStore(),
                  understand_fn=lambda message: (Understanding(intent="timer"), []))
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("run ")]
    assert len(lines) == 1 and "outcome=refused:timer" in lines[0] and "seconds=" in lines[0] and "tokens=" in lines[0]
    assert "XYZ" not in lines[0]


def test_a_failed_model_call_is_logged_and_the_run_still_ends_safely(caplog):
    def broken(message):
        raise HTTPError("http://x", 503, "busy", Message(), None)

    with caplog.at_level(logging.INFO, logger="exerciseai"):
        result = run_agent("morgan", "a workout", trace_dir=None, feedback_store=MemoryFeedbackStore(), understand_fn=broken)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert result.outcome == "safe_failure:llm_error"
    assert "failure where=understand error=HTTPError status=503" in text and "outcome=safe_failure:llm_error" in text
