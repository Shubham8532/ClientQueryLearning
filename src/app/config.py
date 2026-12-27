"""Centralized configuration for ClientQuery Assistant (100% local, offline)."""

from datetime import date
from pathlib import Path

# Project root directory
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Data & Storage paths
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "client_query.db"

# Active ISP Manual (apne local synthetic/test PDF ka path yahan update karo)
MANUAL_PDF_PATH = DATA_DIR / "ABC_ISP_Manual_v1.0.pdf"
MANUAL_DOC_ID = "isp-v1.0"
MANUAL_VERSION = "v1.0"
MANUAL_EFFECTIVE_DATE = date(2026, 1, 1)

# Local LLM & Embedding settings (Ollama)
OLLAMA_BASE_URL = "http://localhost:11434"
OLLAMA_EMBED_URL = f"{OLLAMA_BASE_URL}/api/embeddings"
OLLAMA_GENERATE_URL = f"{OLLAMA_BASE_URL}/api/generate"

EMBEDDING_MODEL = "bge-m3"
LLM_MODEL = "qwen2.5:3b"  # 8B test ke liye "llama3.1:8b" kar dena

# Timeouts (CPU-only 8GB RAM laptop ke liye safe limits)
EMBED_TIMEOUT_SEC = 180
LLM_TIMEOUT_SEC = 180

# Chunking & Heading Detection
MAX_HEADING_CHARS = 85
MAX_HEADING_WORDS = 10
CHILD_CHUNK_CHARS = 700
CHILD_OVERLAP_CHARS = 120


USE_GPU = True  # Ghar par True (fast), office laptop par False (CPU-only)