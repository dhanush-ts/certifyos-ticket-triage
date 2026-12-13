"""All settings in one place. Secrets come from env vars (or a local .env file)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# --- LLM providers -------------------------------------------------------------
# Primary: Google Gemini. Fallback: "Luna" (a GPT model on Azure OpenAI, Responses API).
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("NW_MODEL", "gemini-2.5-flash")
EMBED_MODEL = os.getenv("NW_EMBED_MODEL", "gemini-embedding-001")

LUNA_API_URL = os.getenv("LUNA_API_URL", "")
LUNA_API_KEY = os.getenv("LUNA_API_KEY", "")
LUNA_MODEL = os.getenv("LUNA_MODEL", "")

# Gemini free tier allows 15 requests/minute; we stay just under it.
GEMINI_RPM = int(os.getenv("NW_RPM", "14"))
REQUEST_TIMEOUT_S = 60

# --- Pipeline knobs --------------------------------------------------------------
SAMPLES = int(os.getenv("NW_SAMPLES", "3"))  # classification votes per ticket (self-consistency)
SAMPLE_TEMPERATURE = 0.7                      # >0 so the votes can actually disagree
DRAFT_TEMPERATURE = 0.2
TOP_K = 4                                     # KB chunks shown to the model
MIN_RETRIEVAL_SIM = 0.62                      # best KB match below this = weak evidence
MIN_SELF_CONFIDENCE = 0.7                     # model's own confidence below this = review
CONCURRENCY = 4                               # tickets processed in parallel

# --- Paths -----------------------------------------------------------------------
KB_DIR = ROOT / "kb"
TAXONOMY_PATH = ROOT / "data" / "taxonomy.md"
CACHE_DIR = ROOT / ".cache"

# Rough list prices (USD per 1M tokens), for cost *estimates* only.
PRICE_PER_M = {"input": 0.30, "output": 2.50}  # gemini-2.5-flash
