"""LLM access on AWS Bedrock with one API key, two transports:

- Claude (any model id containing "anthropic", or an inference-profile ARN):
  the Bedrock **Converse API** in CLAUDE_REGION (default us-east-1). Anthropic
  models are not served on the OpenAI-compatible /openai/v1 endpoint.
- Everything else (Kimi K3): the standard `openai` client pointed at Bedrock's
  OpenAI-compatible endpoint.

Callers use one interface: OpenAI-style user content (text or a list with
`image_url` data URIs + text); Converse requests are translated here. Every
call reports tokens so the per-job budget can be enforced by the caller.
"""

from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass
from urllib.parse import quote

import requests
from openai import OpenAI

from .config import Config

log = logging.getLogger("worker.llm")

CONVERSE_FORMATS = {"image/png": "png", "image/jpeg": "jpeg", "image/webp": "webp",
                    "image/gif": "gif"}


class TokenBudgetExceeded(RuntimeError):
    pass


@dataclass
class ChatResult:
    text: str
    tokens: int


def is_claude(model: str) -> bool:
    return "anthropic" in model.lower()


def _converse_content(user_content: list | str) -> list[dict]:
    """OpenAI-style user content -> Converse content blocks."""
    if isinstance(user_content, str):
        return [{"text": user_content}]
    blocks: list[dict] = []
    for part in user_content:
        if part.get("type") == "text":
            blocks.append({"text": part["text"]})
        elif part.get("type") == "image_url":
            url = part["image_url"]["url"]
            header, _, data = url.partition(",")
            mime = header.removeprefix("data:").split(";", 1)[0]
            blocks.append({"image": {"format": CONVERSE_FORMATS.get(mime, "png"),
                                     "source": {"bytes": data}}})  # base64 in JSON
    return blocks


class LLM:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.client = OpenAI(base_url=cfg.llm_base_url, api_key=cfg.llm_api_key,
                             timeout=600, max_retries=2)
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {cfg.llm_api_key}",
                                     "Content-Type": "application/json"})

    def chat(self, model: str, system: str, user_content: list | str,
             tokens_already_used: int) -> ChatResult:
        if tokens_already_used >= self.cfg.max_job_tokens:
            raise TokenBudgetExceeded(
                f"job token budget exhausted ({tokens_already_used}/{self.cfg.max_job_tokens})")
        if is_claude(model):
            result = self._converse(model, system, user_content)
        else:
            result = self._openai(model, system, user_content)
        if not result.text:
            raise RuntimeError(f"{model} returned an empty completion")
        return result

    # ---------------------------------------------------------- transports

    def _openai(self, model: str, system: str, user_content: list | str) -> ChatResult:
        # Stream: long reasoning replies (complex icons take minutes) otherwise hit
        # idle-connection drops (~270 s) on the non-streaming request.
        # Kimi K3 is a reasoning model: at default effort a complex icon can think for
        # 14+ minutes before writing code; "low" returns code in ~2 minutes.
        stream = self.client.chat.completions.create(
            model=model,
            max_tokens=self.cfg.max_completion_tokens,
            reasoning_effort=self.cfg.kimi_reasoning_effort,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            stream=True,
            stream_options={"include_usage": True},
        )
        parts: list[str] = []
        finish_reason = None
        tokens = 0
        for chunk in stream:
            if chunk.usage:
                tokens = chunk.usage.prompt_tokens + chunk.usage.completion_tokens
            for choice in chunk.choices or []:
                if choice.delta and choice.delta.content:
                    parts.append(choice.delta.content)
                if choice.finish_reason:
                    finish_reason = choice.finish_reason
        text = "".join(parts).strip()
        if finish_reason == "length":
            log.warning("%s hit max_tokens=%d (reply truncated)", model, self.cfg.max_completion_tokens)
            text = text or f"[reply truncated at max_tokens={self.cfg.max_completion_tokens}]"
        return ChatResult(text=text, tokens=tokens)

    def _converse_url(self, model: str) -> str:
        return (f"https://bedrock-runtime.{self.cfg.claude_region}.amazonaws.com"
                f"/model/{quote(model, safe='')}/converse")

    def converse_raw(self, model: str, body: dict) -> dict:
        """One Converse call with a caller-built body (messages, toolConfig, ...).
        Returns the raw JSON response; used by the tool-using Claude agent."""
        body.setdefault("inferenceConfig", {"maxTokens": self.cfg.max_completion_tokens})
        candidates = [model]
        if self.cfg.claude_profile_arn and self.cfg.claude_profile_arn != model:
            candidates.append(self.cfg.claude_profile_arn)
        last_error = ""
        for candidate in candidates:
            for attempt in range(4):
                response = self.session.post(self._converse_url(candidate), json=body, timeout=600)
                if response.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(2 ** (attempt + 1))
                    continue
                break
            if response.status_code == 200:
                return response.json()
            last_error = f"{response.status_code}: {response.text[:400]}"
            if response.status_code not in (400, 404):
                break
        raise RuntimeError(f"Bedrock Converse {model} in {self.cfg.claude_region} failed: {last_error}")

    def _converse(self, model: str, system: str, user_content: list | str) -> ChatResult:
        payload = self.converse_raw(model, {
            "system": [{"text": system}],
            "messages": [{"role": "user", "content": _converse_content(user_content)}],
        })
        blocks = payload.get("output", {}).get("message", {}).get("content", [])
        text = "".join(block.get("text", "") for block in blocks).strip()
        return ChatResult(text=text, tokens=converse_tokens(payload))


def converse_tokens(payload: dict) -> int:
    usage = payload.get("usage", {})
    return int(usage.get("inputTokens", 0)) + int(usage.get("outputTokens", 0))

def image_content(image_bytes: bytes, filename: str, instructions: str) -> list:
    """OpenAI-style multimodal user content: the image plus text instructions."""
    suffix = filename.rsplit(".", 1)[-1].lower()
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
            "webp": "image/webp"}.get(suffix, "image/png")
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return [
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
        {"type": "text", "text": instructions},
    ]
