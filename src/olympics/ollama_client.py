"""Async Ollama client with streaming support."""
import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

import httpx


@dataclass
class ParsedResponse:
    """Parsed response from the model."""
    reasoning: str = ""
    code_blocks: list[dict] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    raw_text: str = ""


@dataclass
class StreamEvent:
    """Event emitted during streaming."""
    event_type: str  # "reasoning", "code", "action", "error", "complete"
    content: str
    metadata: dict = field(default_factory=dict)


class OllamaClient:
    """Async client for Ollama API with streaming support."""

    def __init__(self, host: str = "http://localhost:11434", model: str = "llama3.2"):
        self.host = host.rstrip("/")
        self.model = model
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=30.0))
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Client not initialized. Use 'async with' context manager.")
        return self._client

    async def check_connection(self) -> bool:
        """Check if Ollama is reachable."""
        try:
            response = await self.client.get(f"{self.host}/api/tags")
            return response.status_code == 200
        except Exception:
            return False

    async def list_models(self) -> list[str]:
        """List available models."""
        response = await self.client.get(f"{self.host}/api/tags")
        response.raise_for_status()
        data = response.json()
        return [m["name"] for m in data.get("models", [])]

    async def generate_stream(
        self,
        prompt: str,
        system: str | None = None,
        on_event: Callable[[StreamEvent], None] | None = None,
    ) -> AsyncIterator[str]:
        """Generate a streaming response from the model.

        Args:
            prompt: The user prompt
            system: Optional system prompt
            on_event: Callback for stream events

        Yields:
            Text chunks as they arrive
        """
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": True,
        }

        if system:
            payload["system"] = system

        full_response = ""

        async with self.client.stream(
            "POST",
            f"{self.host}/api/generate",
            json=payload,
        ) as response:
            response.raise_for_status()

            async for line in response.aiter_lines():
                if not line:
                    continue

                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if "response" in data:
                    chunk = data["response"]
                    full_response += chunk

                    if on_event:
                        # Emit reasoning event for each chunk
                        on_event(StreamEvent(
                            event_type="reasoning",
                            content=chunk,
                        ))

                    yield chunk

                if data.get("done", False):
                    if on_event:
                        # Parse the full response and emit structured events
                        parsed = self.parse_response(full_response)

                        for code_block in parsed.code_blocks:
                            on_event(StreamEvent(
                                event_type="code",
                                content=code_block["code"],
                                metadata={"language": code_block.get("language", "")},
                            ))

                        on_event(StreamEvent(
                            event_type="complete",
                            content="",
                            metadata={"total_length": len(full_response)},
                        ))

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
    ) -> ParsedResponse:
        """Generate a complete response (non-streaming).

        Args:
            prompt: The user prompt
            system: Optional system prompt

        Returns:
            Parsed response with reasoning and code blocks
        """
        full_response = ""
        async for chunk in self.generate_stream(prompt, system):
            full_response += chunk

        return self.parse_response(full_response)

    async def chat_stream(
        self,
        messages: list[dict],
        on_event: Callable[[StreamEvent], None] | None = None,
    ) -> AsyncIterator[str]:
        """Chat with the model using message history.

        Args:
            messages: List of {"role": "user"|"assistant"|"system", "content": str}
            on_event: Callback for stream events

        Yields:
            Text chunks as they arrive
        """
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
        }

        full_response = ""

        async with self.client.stream(
            "POST",
            f"{self.host}/api/chat",
            json=payload,
        ) as response:
            response.raise_for_status()

            async for line in response.aiter_lines():
                if not line:
                    continue

                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if "message" in data and "content" in data["message"]:
                    chunk = data["message"]["content"]
                    full_response += chunk

                    if on_event:
                        on_event(StreamEvent(
                            event_type="reasoning",
                            content=chunk,
                        ))

                    yield chunk

                if data.get("done", False):
                    if on_event:
                        parsed = self.parse_response(full_response)

                        for code_block in parsed.code_blocks:
                            on_event(StreamEvent(
                                event_type="code",
                                content=code_block["code"],
                                metadata={"language": code_block.get("language", "")},
                            ))

                        on_event(StreamEvent(
                            event_type="complete",
                            content="",
                            metadata={"total_length": len(full_response)},
                        ))

    @staticmethod
    def parse_response(text: str) -> ParsedResponse:
        """Parse model response to extract reasoning, code blocks, and actions.

        Args:
            text: Raw model response text

        Returns:
            ParsedResponse with structured content
        """
        # Extract code blocks (```language\ncode\n```)
        code_pattern = r"```(\w*)\n(.*?)```"
        code_blocks = []

        for match in re.finditer(code_pattern, text, re.DOTALL):
            language = match.group(1) or "text"
            code = match.group(2).strip()
            code_blocks.append({"language": language, "code": code})

        # Extract action indicators (lines starting with specific patterns)
        action_patterns = [
            r"^(?:I will|I'll|Let me|Now I|First,|Next,|Then,|Finally,).*$",
            r"^(?:Creating|Writing|Running|Executing|Saving).*$",
        ]

        actions = []
        for line in text.split("\n"):
            line = line.strip()
            for pattern in action_patterns:
                if re.match(pattern, line, re.IGNORECASE):
                    actions.append(line)
                    break

        # Remove code blocks from reasoning
        reasoning = re.sub(code_pattern, "[CODE BLOCK]", text, flags=re.DOTALL)

        return ParsedResponse(
            reasoning=reasoning.strip(),
            code_blocks=code_blocks,
            actions=actions,
            raw_text=text,
        )


async def test_client():
    """Test the Ollama client."""
    async with OllamaClient(model="llama3.2") as client:
        if not await client.check_connection():
            print("Ollama is not running!")
            return

        models = await client.list_models()
        print(f"Available models: {models}")

        def on_event(event: StreamEvent):
            if event.event_type == "reasoning":
                print(event.content, end="", flush=True)
            elif event.event_type == "complete":
                print(f"\n\n[Complete - {event.metadata['total_length']} chars]")

        print("\nGenerating response...")
        async for _ in client.generate_stream(
            "Write a Python function to calculate fibonacci numbers.",
            on_event=on_event,
        ):
            pass


if __name__ == "__main__":
    asyncio.run(test_client())
