"""Load optional live-integration keys from backend/.env if present.

Mock mode needs no keys and no .env — this only eases live setup.
"""
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
