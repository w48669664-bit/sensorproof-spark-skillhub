"""Local llama.cpp OpenAI-compatible client for Spark-X2.6-4B with RSS memory & timing telemetry."""

from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

DEFAULT_ENDPOINT = "http://127.0.0.1:8088/v1/chat/completions"
DEFAULT_MODEL = "Spark-X2.6-4B-Q4_K_M"

CODE_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
THINK_TAG_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)


def measure_llama_server_rss_mb() -> float | None:
    """Measure resident set size (RSS, MB) of the running local llama-server process on macOS."""
    try:
        out = subprocess.check_output(
            ["ps", "-axo", "rss,comm"], text=True, stderr=subprocess.DEVNULL, timeout=3
        )
        rss_kb_list: list[int] = []
        for line in out.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and "llama-server" in parts[1]:
                rss_kb_list.append(int(parts[0]))
        if rss_kb_list:
            return round(max(rss_kb_list) / 1024.0, 1)
    except Exception:
        pass
    return None


def extract_json_object(raw_text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Parse strict JSON object from model output, stripping optional <think> or markdown fences."""
    if not raw_text:
        return None, "empty_output"
    cleaned = THINK_TAG_RE.sub("", raw_text).strip()
    m = CODE_FENCE_RE.search(cleaned)
    if m:
        cleaned = m.group(1).strip()

    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj, None
        return None, f"json_not_object:{type(obj).__name__}"
    except json.JSONDecodeError:
        # Attempt first balanced {...} slice
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(cleaned[start : end + 1])
                if isinstance(obj, dict):
                    return obj, None
            except json.JSONDecodeError as exc:
                return None, f"json_decode_error:{exc}"
        return None, "no_json_object_found"


def call_local_spark(
    messages: list[dict[str, str]],
    *,
    endpoint: str = DEFAULT_ENDPOINT,
    model: str = DEFAULT_MODEL,
    enable_thinking: bool = False,
    temperature: float = 0.0,
    top_p: float = 1.0,
    seed: int = 42,
    max_tokens: int = 2048,
    response_format: dict[str, Any] | None = None,
    timeout_s: float = 300.0,
) -> dict[str, Any]:
    """Send a local inference request directly to localhost llama-server (zero proxy, zero cloud)."""
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p,
        "seed": seed,
        "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": enable_thinking},
    }
    if response_format is not None:
        body["response_format"] = response_format

    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # Bypass all OS proxies to guarantee 100% local loopback execution
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    rss_before = measure_llama_server_rss_mb()
    t0 = time.perf_counter()
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        elapsed = round(time.perf_counter() - t0, 3)
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "elapsed_s": elapsed,
            "rss_mb_before": rss_before,
            "rss_mb_after": measure_llama_server_rss_mb(),
            "raw_content": "",
            "reasoning_content": "",
            "parsed_json": None,
            "parse_error": "request_failed",
        }

    elapsed = round(time.perf_counter() - t0, 3)
    rss_after = measure_llama_server_rss_mb()
    resp_json = json.loads(raw_body)
    choice = (resp_json.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or ""
    usage = resp_json.get("usage") or {}
    timings = resp_json.get("timings") or {}

    parsed, parse_err = extract_json_object(content)
    return {
        "ok": True,
        "error": None,
        "elapsed_s": elapsed,
        "finish_reason": choice.get("finish_reason"),
        "usage": usage,
        "timings": {
            "prompt_per_second": round(timings.get("prompt_per_second", 0.0), 2) if timings else None,
            "predicted_per_second": round(timings.get("predicted_per_second", 0.0), 2) if timings else None,
            "predicted_n": timings.get("predicted_n") if timings else None,
            "prompt_n": timings.get("prompt_n") if timings else None,
        },
        "rss_mb_before": rss_before,
        "rss_mb_after": rss_after,
        "peak_rss_mb": max(x for x in (rss_before, rss_after) if x is not None)
        if (rss_before is not None or rss_after is not None)
        else None,
        "raw_content": content,
        "reasoning_content": reasoning,
        "parsed_json": parsed,
        "parse_error": parse_err,
    }
