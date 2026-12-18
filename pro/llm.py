"""Обёртка над OpenAI-совместимым API."""
import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(override=True)

_client = None


def get_client():
    global _client
    if _client is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("Не задан OPENAI_API_KEY — проверьте файл .env")
        _client = OpenAI(
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            api_key=api_key,
        )
    return _client


def call_llm(messages, tools=None):
    kwargs = {
        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "messages": messages,
        "temperature": 0.7,
    }
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "required"
        kwargs["parallel_tool_calls"] = False

    try:
        resp = get_client().chat.completions.create(**kwargs)
    except Exception:
        kwargs.pop("parallel_tool_calls", None)
        if tools:
            kwargs["tool_choice"] = "auto"
        resp = get_client().chat.completions.create(**kwargs)

    return resp.choices[0].message