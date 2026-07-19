"""
AWS Bedrock Provider — uses boto3 to call Claude models via Amazon Bedrock.

Uses the Bedrock Converse API which provides a unified interface for all
Bedrock models. Credentials come from environment variables:
  AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_DEFAULT_REGION
"""

from typing import Optional, AsyncIterator, NoReturn

from loguru import logger

from app.llm.providers.base import LLMProvider, LLMResponse, ProviderType
from app.core.exceptions import LLMError, LLMRateLimitError, LLMTimeoutError


class BedrockProvider(LLMProvider):
    """
    AWS Bedrock LLM provider using boto3.

    Uses the Converse API (recommended by AWS) for both streaming
    and non-streaming calls. The api_key parameter is ignored since
    credentials come from environment variables / boto3 config.
    """

    provider_type = ProviderType.BEDROCK

    def _get_client(self):
        """Create a Bedrock Runtime client using boto3.

        An explicit botocore Config bounds how long a call can stall: without
        connect/read timeouts boto3 waits up to its (very long) defaults and
        retries, so a slow or unreachable model hangs the request indefinitely.
        Fail fast instead, so the gateway can fail over to another provider.
        """
        import boto3
        from botocore.config import Config
        from app.config.settings import get_settings

        settings = get_settings()
        cfg = Config(
            connect_timeout=10,
            read_timeout=getattr(settings, "llm_request_timeout_seconds", 90),
            retries={"max_attempts": 2, "mode": "standard"},
        )
        return boto3.client(
            "bedrock-runtime",
            region_name=settings.aws_default_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
            config=cfg,
        )

    async def generate(
        self,
        api_key: str,
        prompt: str,
        model: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        reasoning_effort: Optional[str] = None,
    ) -> LLMResponse:
        """Generate a response via AWS Bedrock Converse API."""
        import asyncio

        client = self._get_client()

        messages = [{"role": "user", "content": [{"text": prompt}]}]

        kwargs: dict = {
            "modelId": model,
            "messages": messages,
            "inferenceConfig": {
                "temperature": temperature,
                "maxTokens": self._effective_max_tokens(max_tokens),
            },
        }

        if system_instruction:
            kwargs["system"] = [{"text": system_instruction}]

        extra = self._reasoning_fields(model, reasoning_effort)
        if extra:
            kwargs["additionalModelRequestFields"] = extra

        try:
            # boto3 is synchronous — run in thread pool to avoid blocking the event loop
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None, lambda: client.converse(**kwargs)
            )

            # Extract content from response. Reasoning models (e.g. gpt-oss) also
            # emit a "reasoningContent" block — we deliberately keep only the
            # final "text" answer, not the chain-of-thought.
            output = response.get("output", {})
            message = output.get("message", {})
            content_blocks = message.get("content", [])

            text = ""
            for block in content_blocks:
                if "text" in block:
                    text += block["text"]

            if not text:
                stop = response.get("stopReason", "")
                raise LLMError(
                    message=(
                        "Bedrock returned no text — the model spent its whole token "
                        "budget on reasoning before answering. Increase maxTokens."
                        if stop == "max_tokens" else "Bedrock returned empty response"
                    )
                )

            # Extract token usage
            usage_data = response.get("usage", {})
            usage = {
                "prompt_tokens": usage_data.get("inputTokens", 0),
                "completion_tokens": usage_data.get("outputTokens", 0),
                "total_tokens": usage_data.get("inputTokens", 0)
                + usage_data.get("outputTokens", 0),
            }

            logger.debug(
                f"✅ Bedrock response — model={model}, "
                f"tokens={usage['total_tokens']}"
            )

            return LLMResponse(
                content=text,
                provider=ProviderType.BEDROCK,
                model=model,
                usage=usage,
            )

        except LLMError:
            raise
        except Exception as e:
            self._handle_error(e)

    async def generate_stream(
        self,
        api_key: str,
        prompt: str,
        model: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        reasoning_effort: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Stream a response via AWS Bedrock Converse Stream API."""
        import asyncio

        client = self._get_client()

        messages = [{"role": "user", "content": [{"text": prompt}]}]

        kwargs: dict = {
            "modelId": model,
            "messages": messages,
            "inferenceConfig": {
                "temperature": temperature,
                "maxTokens": self._effective_max_tokens(max_tokens),
            },
        }

        if system_instruction:
            kwargs["system"] = [{"text": system_instruction}]

        extra = self._reasoning_fields(model, reasoning_effort)
        if extra:
            kwargs["additionalModelRequestFields"] = extra

        try:
            # Start streaming — boto3 is sync, run in executor
            loop = asyncio.get_running_loop()
            response = await loop.run_in_executor(
                None, lambda: client.converse_stream(**kwargs)
            )

            stream = response.get("stream")
            if not stream:
                raise LLMError(message="Bedrock returned no stream object")

            # boto3's EventStream is a SYNCHRONOUS iterator. To stream in REAL TIME we
            # pump it in a worker thread that pushes each text delta into an asyncio
            # queue AS IT ARRIVES, and yield from the queue here — rather than draining
            # the whole response first (which made the answer land all at once).
            queue: asyncio.Queue = asyncio.Queue()
            done = object()

            def _pump() -> None:
                try:
                    for event in stream:
                        if "contentBlockDelta" in event:
                            text = event["contentBlockDelta"].get("delta", {}).get("text", "")
                            if text:
                                loop.call_soon_threadsafe(queue.put_nowait, text)
                except Exception as exc:  # surface to the consumer
                    loop.call_soon_threadsafe(queue.put_nowait, exc)
                finally:
                    loop.call_soon_threadsafe(queue.put_nowait, done)

            pump = loop.run_in_executor(None, _pump)  # start pumping; do NOT await yet
            try:
                while True:
                    item = await queue.get()
                    if item is done:
                        break
                    if isinstance(item, Exception):
                        raise item
                    yield item
            finally:
                await pump  # ensure the worker finished

        except LLMError:
            raise
        except Exception as e:
            logger.error(f"Bedrock streaming failed: {e}")
            self._handle_error(e)

    # Reasoning models (gpt-oss-120b, etc.) burn output tokens on a hidden
    # reasoning pass before the final answer. Too small a budget → only reasoning
    # is produced and the text answer is empty (Bedrock then returns no text and
    # we raise). Enforce a generous floor so every call has room to reason AND
    # answer. Harmless for non-reasoning models (they stop early at end_turn and
    # aren't billed for unused tokens).
    _MIN_MAX_TOKENS = 8192  # fallback if settings can't load

    @classmethod
    def _effective_max_tokens(cls, max_tokens: Optional[int]) -> int:
        try:
            from app.config.settings import get_settings
            floor = int(getattr(get_settings(), "bedrock_min_max_tokens", cls._MIN_MAX_TOKENS))
        except Exception:
            floor = cls._MIN_MAX_TOKENS
        return max(int(max_tokens or 0), floor)

    @staticmethod
    def _reasoning_fields(model: str, reasoning_effort: Optional[str]) -> dict:
        """gpt-oss reasoning models honor a `reasoning_effort` (low|medium|high) via
        additionalModelRequestFields — it makes them THINK before answering, which
        cuts confused SQL and nonsense tool calls. Only attach it for gpt-oss; other
        Bedrock models (Claude uses `thinking`, Nova has none) would 400 on the field."""
        if not reasoning_effort:
            return {}
        return {"reasoning_effort": reasoning_effort} if "gpt-oss" in (model or "").lower() else {}

    def validate_key(self, api_key: str) -> bool:
        """Bedrock uses IAM credentials, not API keys. Always returns True."""
        return True

    @staticmethod
    def _handle_error(e: Exception) -> NoReturn:
        """Convert AWS/boto3 exceptions to our exception hierarchy."""
        error_str = str(e).lower()

        # Throttling / rate limit
        if "throttling" in error_str or "rate" in error_str or "too many" in error_str:
            raise LLMRateLimitError()

        # Timeout
        if "timeout" in error_str or "timed out" in error_str:
            raise LLMTimeoutError(timeout=60)

        # Access denied — model not enabled in console
        if "access" in error_str and "denied" in error_str:
            raise LLMError(
                message=(
                    "Bedrock access denied — have you enabled model access "
                    "in the AWS Console under Bedrock → Model access?"
                ),
                detail=str(e),
            )

        # Model not found / wrong model ID
        if "not found" in error_str or "does not exist" in error_str or "unknown" in error_str:
            raise LLMError(
                message="Bedrock model not found — check BEDROCK_MODEL_ID in .env",
                detail=str(e),
            )

        raise LLMError(
            message=f"Bedrock generation failed: {str(e)}", detail=str(e)
        )
