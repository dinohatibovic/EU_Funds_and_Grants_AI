"""
GENAI CLIENT - Communication with Google Gemini (default: gemini-3.5-flash-lite)
===================================================
Corrected for google-genai v1.62.0
"""

from google import genai
from google.genai import types
import os
from dotenv import load_dotenv
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Load .env from repo root (ai_core/agent/ → dva nivoa gore)
env_path = os.path.join(os.path.dirname(__file__), '..', '..', '.env')
load_dotenv(env_path)

# gemini-2.5-flash ugašen 1.12.2026.; Google preporučuje gemini-3.5-flash-lite.
DEFAULT_GENERATION_MODEL = "gemini-3.5-flash-lite"
DEFAULT_MAX_OUTPUT_TOKENS = 2048
DEFAULT_GEMINI_TIMEOUT_MS = 60_000


def resolve_generation_model() -> str:
    """Vrati GEMINI_MODEL ako je postavljen, inače podržani default."""
    configured = (os.getenv("GEMINI_MODEL") or "").strip()
    return configured or DEFAULT_GENERATION_MODEL


def resolve_gemini_timeout_ms() -> int:
    """Vrati GEMINI_TIMEOUT_MS ili zadanih 60s. SDK inače nema timeout."""
    raw = (os.getenv("GEMINI_TIMEOUT_MS") or "").strip()
    if not raw:
        return DEFAULT_GEMINI_TIMEOUT_MS
    try:
        value = int(raw)
    except ValueError:
        logger.warning(
            "GEMINI_TIMEOUT_MS nije cijeli broj (%s) — koristim %s ms.",
            raw,
            DEFAULT_GEMINI_TIMEOUT_MS,
        )
        return DEFAULT_GEMINI_TIMEOUT_MS
    if value <= 0:
        logger.warning(
            "GEMINI_TIMEOUT_MS mora biti pozitivan (%s) — koristim %s ms.",
            value,
            DEFAULT_GEMINI_TIMEOUT_MS,
        )
        return DEFAULT_GEMINI_TIMEOUT_MS
    return value


def _response_text(response) -> str:
    text = getattr(response, "text", None)
    if text is None:
        return ""
    return str(text)


class GenAIClient:
    """Client for Google Gemini text generation."""

    def __init__(self, temperature: float = 0.7):
        """Initialize GenAIClient."""
        self.temperature = temperature
        self.max_output_tokens = DEFAULT_MAX_OUTPUT_TOKENS
        self.model = resolve_generation_model()
        self.client = None

        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            logger.warning(
                "GEMINI_API_KEY nije pronađen. GenAI klijent ostaje neaktivan."
            )
            return

        try:
            self.client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(
                    timeout=resolve_gemini_timeout_ms()
                ),
            )
            logger.info("GenAIClient initialized: %s", self.model)
        except Exception as e:
            logger.error("Error initializing GenAIClient: %s", e)
            raise

    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        """Generates response based on prompt."""
        if not self.client:
            logger.warning(
                "GenAI klijent nije inicijalizovan — vraćam prazan odgovor."
            )
            return ""

        try:
            logger.info("Generating response...")
            config_kwargs = {
                "max_output_tokens": self.max_output_tokens,
            }
            if system_prompt:
                config_kwargs["system_instruction"] = system_prompt
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            result = _response_text(response)
            logger.info("Response generated (%s chars)", len(result))
            return result
        except Exception as e:
            logger.error("Error: %s", e)
            return ""

    def generate_with_context(self, prompt: str, context: str) -> str:
        """Generates response with context."""
        full_prompt = f"""
CONTEXT:
{context}

QUERY:
{prompt}

INSTRUCTIONS:
- Use only information from the context
- Be specific and precise
"""
        logger.info("Generating with context...")
        return self.generate(full_prompt)

    def get_model_info(self) -> dict:
        """Returns model information."""
        return {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_output_tokens,
        }


if __name__ == "__main__":
    try:
        print("\n" + "=" * 70)
        print("TESTING GENAI CLIENT")
        print("=" * 70)

        client = GenAIClient(temperature=0.7)
        print("\nClient initialized")
        print(f"   Model: {client.model}")

        print("\nTEST: Generate Response")
        response = client.generate("What are EU grants?")
        if response:
            print("Success!")
            print(f"Response: {response[:200]}...")
        else:
            print("Failed")

    except Exception as e:
        logger.error("Error: %s", e)
        import traceback
        traceback.print_exc()
