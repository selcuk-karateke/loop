"""MCP jobs_wait status parsing — nsfw must not look like a hang."""

from pipeline.higgsfield import (
    _mcp_job_error_from_text,
    _mcp_job_status_from_text,
)

_NSFW_TEXT = """jobs[1]{index,job_id,status,type,model,short_id,error}:
  0,0239fb96-568a-446f-bbbb-c7e191b125fb,nsfw,audio,seed_audio,0239fb96568a,Etwas ist schiefgelaufen. Bitte versuche es erneut oder ändere deine Eingabedateien oder deinen Prompt.
summary:
  total: 1
  completed: 0
  failed: 1
  active: 0
  errors: 0
all_terminal: true
{"jobs": [{"index": 0, "job_id": "0239fb96-568a-446f-bbbb-c7e191b125fb", "status": "nsfw", "type": "audio", "model": "seed_audio", "error": "Etwas ist schiefgelaufen. Bitte versuche es erneut oder ändere deine Eingabedateien oder deinen Prompt."}]}
"""


def test_nsfw_status_detected_despite_completed_zero() -> None:
    jid = "0239fb96-568a-446f-bbbb-c7e191b125fb"
    assert _mcp_job_status_from_text(_NSFW_TEXT, jid) == "nsfw"
    err = _mcp_job_error_from_text(_NSFW_TEXT, jid) or ""
    assert "schiefgelaufen" in err.lower() or "Prompt" in err


def test_completed_status_from_json() -> None:
    text = (
        'all_terminal: true\n'
        '{"jobs": [{"job_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", '
        '"status": "completed"}]}'
    )
    assert (
        _mcp_job_status_from_text(text, "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        == "completed"
    )
