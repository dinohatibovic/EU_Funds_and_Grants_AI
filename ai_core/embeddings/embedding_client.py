import logging
import os
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

# gemini-embedding-001 ostaje podržan do 14.05.2028. Prelazak na
# gemini-embedding-2 zahtijeva ponovno embeddanje cijele kolekcije.
DEFAULT_EMBEDDING_MODEL = "models/gemini-embedding-001"
DEFAULT_GEMINI_TIMEOUT_MS = 60_000
EMBED_BATCH_SIZE = 100
RETRY_DELAYS_SECONDS = (1, 2, 4)

load_dotenv()
logger = logging.getLogger(__name__)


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


def _clean_embedding_text(text) -> str:
    return str(text or "").replace("\r", " ").replace("\n", " ").strip()


def _is_client_error(exc: Exception) -> bool:
    if isinstance(exc, genai_errors.ClientError):
        return True
    code = getattr(exc, "code", None)
    if code is None:
        code = getattr(exc, "status_code", None)
    try:
        status = int(code)
    except (TypeError, ValueError):
        return False
    return 400 <= status < 500


class EmbeddingClient:
    """
    Klijent za generisanje vektorskih reprezentacija teksta (Embeddings)
    koristeći Google Gemini API.

    Model configuration is defined by DEFAULT_EMBEDDING_MODEL.
    """

    def __init__(self):
        self.api_key = os.getenv("GEMINI_API_KEY")
        self.model_name = DEFAULT_EMBEDDING_MODEL
        self.client = None
        if not self.api_key:
            logger.warning(
                "GEMINI_API_KEY nije pronađen. Embedding klijent ostaje neaktivan."
            )
            return

        try:
            self.client = genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(
                    timeout=resolve_gemini_timeout_ms()
                ),
            )
            logger.info("Gemini embedding klijent inicijalizovan.")
        except Exception as e:
            logger.error("Greška pri inicijalizaciji Gemini klijenta: %s", e)
            self.client = None

    def generate_embeddings(self, texts):
        """
        Šalje tekst na Google servere i vraća listu vektora (brojeva).
        Cijeli poziv vraća [] ako klijent, ulaz ili bilo koji batch ne uspije.
        """
        if not self.client:
            logger.error("Klijent nije inicijalizovan. Prekidam.")
            return []

        if isinstance(texts, str):
            texts = [texts]

        if not texts:
            logger.warning("Prazan tekst poslan na embedding.")
            return []

        cleaned_texts = [_clean_embedding_text(text) for text in texts]
        if any(not text for text in cleaned_texts):
            logger.warning(
                "Embedding batch sadrži prazan ili whitespace tekst — "
                "vraćam prazan rezultat da ID-jevi ostanu usklađeni."
            )
            return []

        embeddings = []
        for start in range(0, len(cleaned_texts), EMBED_BATCH_SIZE):
            batch = cleaned_texts[start : start + EMBED_BATCH_SIZE]
            batch_embeddings = self._embed_batch_with_retry(batch)
            if not batch_embeddings or len(batch_embeddings) != len(batch):
                return []
            embeddings.extend(batch_embeddings)

        if embeddings:
            logger.info(
                "Generisano %s vektora (Dimenzija: %s)",
                len(embeddings),
                len(embeddings[0]),
            )
        return embeddings

    def _embed_batch_with_retry(self, cleaned_texts):
        last_error = None
        attempts = len(RETRY_DELAYS_SECONDS) + 1
        for attempt in range(attempts):
            try:
                result = self.client.models.embed_content(
                    model=self.model_name,
                    contents=cleaned_texts,
                )
                return [item.values for item in result.embeddings]
            except Exception as exc:
                last_error = exc
                if _is_client_error(exc):
                    logger.error(
                        "Embedding klijentska greška (bez ponavljanja): %s",
                        exc,
                    )
                    return []
                logger.warning(
                    "Greška pri embeddingu (Pokušaj %s/%s): %s",
                    attempt + 1,
                    attempts,
                    exc,
                )
                if attempt < len(RETRY_DELAYS_SECONDS):
                    time.sleep(RETRY_DELAYS_SECONDS[attempt])
        logger.error("Svi pokušaji embeddinga neuspješni: %s", last_error)
        return []

    # --- Aliasi koji se koriste u ingestion skriptama ---

    def embed(self, texts: list) -> list:
        """Alias za generate_embeddings — kompatibilnost sa starim skriptama."""
        return self.generate_embeddings(texts)

    def embed_single(self, text: str) -> list:
        embeddings = self.generate_embeddings([text])
        if not embeddings:
            raise RuntimeError(
                "Embedding nije uspio za dati tekst."
            )
        return embeddings[0]

    def embed_batch(self, texts: list) -> list:
        return self.generate_embeddings(texts)
