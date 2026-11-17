"""The planner's chat model. Gemini 3 needs its "thought signature" sent back with each tool call.

Gemini returns the signature at tool_calls[i].extra_content.google.thought_signature, and rejects the next
request (HTTP 400) if a tool call in the history lacks it. LangChain's OpenAI client drops unknown fields, so
this subclass keeps them from each response and puts them back on the matching tool call of the next request.
Golem uses the plain ChatOpenAI.
"""

from __future__ import annotations

from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from . import config

KEEP = "extra_content_by_call_id"


class GeminiChatOpenAI(ChatOpenAI):
    def _create_chat_result(self, response, generation_info=None):
        result = super()._create_chat_result(response, generation_info)
        raw = response if isinstance(response, dict) else response.model_dump(warnings=False)
        for generation, choice in zip(result.generations, raw.get("choices") or []):
            calls = (choice.get("message") or {}).get("tool_calls") or []
            kept = {call["id"]: call["extra_content"] for call in calls if call.get("extra_content")}
            if kept:
                generation.message.additional_kwargs[KEEP] = kept
        return result

    def _get_request_payload(self, input_, *, stop=None, **kwargs):
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        kept: dict[str, dict] = {}
        for message in self._convert_input(input_).to_messages():
            if isinstance(message, AIMessage):
                kept.update(message.additional_kwargs.get(KEEP, {}))
        for message in payload.get("messages", []):
            for call in message.get("tool_calls") or []:
                if call.get("id") in kept:
                    call["extra_content"] = kept[call["id"]]
        return payload


def make_chat_model(max_tokens: int = 3000, timeout: float = 60) -> ChatOpenAI:
    model_class = GeminiChatOpenAI if config.PROVIDER == "gemini" else ChatOpenAI
    return model_class(
        model=config.LLM_MODEL,
        base_url=config.LLM_BASE_URL,
        api_key=config.LLM_API_KEY,
        temperature=0,
        max_tokens=max_tokens,
        timeout=timeout,
        max_retries=3 if config.PROVIDER == "gemini" else 2,  # the free tier answers 429/503 under load
    )
