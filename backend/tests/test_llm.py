"""Groq hız sınırı beklemesinin testleri (ağ gerektirmez)."""

import httpx
import pytest
from groq import RateLimitError

import app.services.llm as llm


def _error(message: str) -> RateLimitError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return RateLimitError(message, response=httpx.Response(429, request=request), body=None)


TPM = "Rate limit reached ... on tokens per minute (TPM): Limit 8000. Please try again in 1.4025s."
RPD = "Rate limit reached ... on requests per day (RPD): Limit 100. Please try again in 14m24s."


def test_rate_limit_wait_seconds():
    assert llm.rate_limit_wait_seconds(_error(TPM)) == pytest.approx(1.9025)
    assert llm.rate_limit_wait_seconds(_error(RPD)) is None  # günlük kota: beklemeye değmez
    assert llm.rate_limit_wait_seconds(_error("try again in 2m5s")) is None  # çok uzun
    assert llm.rate_limit_wait_seconds(_error("bilinmeyen")) is None


def test_complete_retries_minute_limit(monkeypatch):
    calls, sleeps = [], []

    def once(*_a):
        calls.append(1)
        if len(calls) < 3:
            raise _error(TPM)
        return "cevap"

    monkeypatch.setattr(llm, "_complete_once", once)
    monkeypatch.setattr(llm.time, "sleep", sleeps.append)
    assert llm.complete("s", "u") == "cevap"
    assert len(calls) == 3 and len(sleeps) == 2


def test_complete_does_not_retry_daily_limit(monkeypatch):
    def once(*_a):
        raise _error(RPD)

    monkeypatch.setattr(llm, "_complete_once", once)
    monkeypatch.setattr(llm.time, "sleep", lambda _s: pytest.fail("beklememeli"))
    with pytest.raises(RateLimitError):
        llm.complete("s", "u")
