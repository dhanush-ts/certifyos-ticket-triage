"""All settings in one place. Secrets come from env vars (or a local .env file)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# --- LLM providers -------------------------------------------------------------
# Primary: GLM 5.3 (via RouterHub, OpenAI-compatible). Fallbacks, in order: Google Gemini, then
# "Luna" (a GPT model on Azure OpenAI, Responses API). Embeddings always use Gemini.
GLM_API_URL = os.getenv("GLM_API_URL", "https://routerhub.si/v1/chat/completions")
GLM_API_KEY = os.getenv("GLM_API_KEY", "")
GLM_MODEL = os.getenv("GLM_MODEL", "glm-5.3-abliterated")
GLM_TIMEOUT_S = 180                           # GLM reasons before answering; replies can take a while

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("NW_MODEL", "gemini-2.5-flash")
EMBED_MODEL = os.getenv("NW_EMBED_MODEL", "gemini-embedding-001")
EMBED_DIM = 768                               # Matryoshka-truncated from 3072; we L2-normalise ourselves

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
# Best KB match below this = "the KB doesn't cover this topic" (applies to deflectable tickets only).
# Calibrated on the 38 tickets with scripts/calibrate_retrieval.py: all 19 deflectable tickets score
# 0.709-0.831; tickets the KB has no article for (vague, dark mode, data leak, contract) score 0.625-0.659.
# 0.68 is the midpoint of that gap. Above ~0.69 the two groups overlap, so similarity can say "on topic",
# never "answerable"; that decision belongs to the classifier + policy. Re-calibrate if the KB or
# embedding model changes (cosine values are model-specific).
MIN_RETRIEVAL_SIM = 0.68
MIN_SELF_CONFIDENCE = 0.7                     # model's own confidence below this = review
PROGRESS = False                              # print which of the 6 phases each ticket is in (run.py turns it on)
CONCURRENCY = 4                               # tickets processed in parallel

# --- Paths -----------------------------------------------------------------------
KB_DIR = ROOT / "kb"
TAXONOMY_PATH = ROOT / "data" / "taxonomy.md"
CACHE_DIR = ROOT / ".cache"

# Rough list prices (USD per 1M tokens), for cost *estimates* only.
PRICE_PER_M = {"glm": {"input": 0.40, "output": 1.3333},    # glm-5.3 on RouterHub
               "gemini": {"input": 0.30, "output": 2.50},   # gemini-2.5-flash
               "luna": {"input": 0.30, "output": 2.50}}     # rough; depends on the Azure deployment
