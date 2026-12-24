import httpx
from google import genai
from google.genai import errors, types

from .base import FallbackOnlyError, Provider, ProviderError, Reply, TransientError


class GeminiProvider(Provider):
    def generate(self, prompt, schema, images):
        parts = [
            types.Part.from_bytes(data=i.data, mime_type=i.mime_type) for i in images
        ]
        options = types.HttpOptions(
            timeout=60000, retry_options=types.HttpRetryOptions(attempts=1)
        )
        try:
            with genai.Client(
                api_key=self.key.get_secret_value(), http_options=options
            ) as client:
                response = client.models.generate_content(
                    model=self.model,
                    contents=[prompt, *parts],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=schema,
                    ),
                )
                result = schema.model_validate_json(response.text or "")
                usage = response.usage_metadata
                return Reply(
                    result,
                    (usage.prompt_token_count or 0) if usage else 0,
                    (usage.candidates_token_count or 0) if usage else 0,
                )
        except errors.APIError as exc:
            code = exc.code or 0
            if code in (408, 429) or 500 <= code < 600:
                raise TransientError from None
            if exc.status == "RESOURCE_EXHAUSTED" or (
                code == 404 and "model" in (exc.message or "").lower()
            ):
                raise FallbackOnlyError from None
            raise ProviderError from None
        except (
            httpx.NetworkError,
            httpx.TimeoutException,
            httpx.RemoteProtocolError,
            TimeoutError,
            ConnectionError,
        ):
            raise TransientError from None
        except (ValueError, TypeError, AttributeError, IndexError, httpx.HTTPError):
            raise ProviderError from None
