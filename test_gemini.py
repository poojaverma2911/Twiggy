import asyncio
import sys

sys.path.insert(0, "backend")

from app import config
from google import genai

async def main():
    print("API key loaded:", bool(config.GEMINI_API_KEY))
    print("Model:", config.GEMINI_MODEL)

    client = genai.Client(api_key=config.GEMINI_API_KEY)
    response = await client.aio.models.generate_content(
        model=config.GEMINI_MODEL,
        contents="Reply with OK"
    )
    print("Gemini response:", response.text)

asyncio.run(main())
