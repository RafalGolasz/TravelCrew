"""Jedno miejsce do wyboru modelu. Klucze są tylko w backend/.env."""
import os
from openai import AsyncOpenAI

async def generate_text(instructions: str, message: str) -> str:
    provider = os.getenv("AI_PROVIDER", "openai").lower().strip()

    if provider == "openai":
        key = os.getenv("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("Brak OPENAI_API_KEY w backend/.env")
        client = AsyncOpenAI(api_key=key, timeout=60)
        try:
            response = await client.responses.create(
                model=os.getenv("OPENAI_MODEL", "gpt-5.4-mini"),
                instructions=instructions,
                input=message,
            )
            return response.output_text or ""
        finally:
            await client.close()

    if provider == "gemini":
        from google import genai
        from google.genai import types
        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("Brak GEMINI_API_KEY w backend/.env")
        client = genai.Client(api_key=key)
        async with client.aio as async_client:
            response = await async_client.models.generate_content(
                model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
                contents=message,
                config=types.GenerateContentConfig(system_instruction=instructions),
            )
        return response.text or ""

    if provider == "ollama":
        client = AsyncOpenAI(base_url="http://localhost:11434/v1", api_key="ollama", timeout=120)
        try:
            response = await client.chat.completions.create(
                model=os.getenv("OLLAMA_MODEL", "qwen3:8b"),
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": message},
                ],
            )
            return response.choices[0].message.content or ""
        finally:
            await client.close()

    raise ValueError(f"Nieznany AI_PROVIDER: {provider}")
