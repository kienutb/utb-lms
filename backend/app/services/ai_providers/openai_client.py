from base64 import b64encode

from openai import APIConnectionError, APIStatusError, OpenAI, OpenAIError

from .base import Provider, ProviderError, Reply, TransientError


class OpenAIProvider(Provider):
    def generate(self, prompt, schema, images):
        content = [{"type": "text", "text": prompt}]
        for image in images:
            encoded = b64encode(image.data).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image.mime_type};base64,{encoded}"},
                }
            )
        try:
            with OpenAI(
                api_key=self.key.get_secret_value(), max_retries=0, timeout=60
            ) as client:
                response = client.chat.completions.parse(
                    model=self.model,
                    messages=[{"role": "user", "content": content}],
                    response_format=schema,
                )
                message = response.choices[0].message
                if message.refusal or message.parsed is None:
                    raise ProviderError
                usage = response.usage
                return Reply(
                    schema.model_validate(message.parsed),
                    usage.prompt_tokens if usage else 0,
                    usage.completion_tokens if usage else 0,
                )
        except APIStatusError as exc:
            if exc.status_code in (408, 429) or 500 <= exc.status_code < 600:
                raise TransientError from None
            raise ProviderError from None
        except (APIConnectionError, TimeoutError, ConnectionError):
            raise TransientError from None
        except (OpenAIError, ValueError, TypeError, AttributeError, IndexError):
            raise ProviderError from None
