"""The only file that talks to Gemini. The backups for when it is slow are in backups.py.

Use the paid key for anything that arrived through WhatsApp. On the free tier Google may use what
we send to improve its products, which WhatsApp's terms don't allow.
"""

import asyncio
import base64
from dataclasses import dataclass

from google import genai

from app.understanding.prompt import FOLLOW_UP, SYSTEM
from app.understanding.schema import Query, VoiceQuery

TEXT_MODEL = "gemini-3.5-flash-lite"
TRANSCRIBE_MODEL = "gemini-transcribe-1"

# When rate-limited, the SDK waits and retries for 25 s or more without telling us. Give up sooner
# (TimeoutError), so the bot can apologise instead of going silent.
DEADLINE_SECONDS = 10


@dataclass
class Audio:
    data: bytes
    mime_type: str = "audio/ogg"

    def as_content(self) -> dict:
        encoded = base64.b64encode(self.data).decode()
        return {"type": "audio", "data": encoded, "mime_type": self.mime_type}


class Gemini:
    def __init__(self, api_key: str, model: str = TEXT_MODEL):
        self._client = genai.Client(api_key=api_key)
        self.model = model

    async def understand(self, message: str | Audio, context: str | None = None) -> Query:
        """`context` is the previous question, from Session.context()."""
        typed = isinstance(message, str)
        content = message if typed else [message.as_content()]
        if context and typed:
            content = f"{context}\nNew message: {message}"
        elif context:
            note = f"{context}\nNew message: the voice note. Write only its words in heard."
            content = [{"type": "text", "text": note}, *content]
        schema = Query if typed else VoiceQuery
        interaction = await self._create(
            model=self.model,
            system_instruction=f"{SYSTEM}\n{FOLLOW_UP}" if context else SYSTEM,
            input=content,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": schema.model_json_schema(),
            },
            generation_config={"thinking_level": "minimal"},
        )
        return schema.model_validate_json(interaction.output_text)

    async def transcribe(self, audio: Audio, vocabulary: list[str]) -> str:
        """The two-step voice route: transcribe with our stop names, then call understand()."""
        interaction = await self._create(
            model=TRANSCRIBE_MODEL,
            api_version="v1beta",  # this model isn't in v1 yet
            input=[audio.as_content()],
            generation_config={
                "transcription_config": {
                    "language_codes": ["mr-IN", "hi-IN", "en-IN"],
                    "custom_vocabulary": vocabulary,
                }
            },
        )
        return interaction.output_text

    async def _create(self, **request):
        async with asyncio.timeout(DEADLINE_SECONDS):
            # store=False: don't keep commuters' messages on Google's side
            return await self._client.aio.interactions.create(store=False, **request)
