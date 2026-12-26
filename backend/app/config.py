"""Central configuration. Everything is overridable through environment variables."""
from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "backend" / "data"

DB_PATH = os.getenv("TWIGGY_DB", str(BASE_DIR / "backend" / "twiggy.db"))

# --- business rules -------------------------------------------------------
HIGH_VALUE_THRESHOLD = int(os.getenv("HIGH_VALUE_THRESHOLD", "2000"))  # rupees; strictly above => ask again
CONFIRMATION_TTL_SECONDS = int(os.getenv("CONFIRMATION_TTL_SECONDS", "600"))  # preview id lives 10 minutes
MAX_QTY_PER_ITEM = 50
MAX_DELIVERY_KM = float(os.getenv("MAX_DELIVERY_KM", "25"))
AVG_SPEED_KMPH = 22.0  # city traffic
DISPATCH_MINUTES = 5  # rider assignment + pickup

# --- order simulator ------------------------------------------------------
# One simulated minute lasts this many real seconds (demo: 3s, tests: ~0).
SIM_SECONDS_PER_MINUTE = float(os.getenv("SIM_SECONDS_PER_MINUTE", "3"))

# --- auth -----------------------------------------------------------------
TOKEN_TTL_DAYS = int(os.getenv("TOKEN_TTL_DAYS", "7"))
EVAL_TOKEN_ENABLED = os.getenv("EVAL_TOKEN_ENABLED", "true").lower() == "true"

# --- genie ----------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
# USD per 1M tokens, used only for the eval cost column. Check current pricing and override.
GEMINI_PRICE_IN = float(os.getenv("GEMINI_PRICE_IN", "0.30"))
GEMINI_PRICE_OUT = float(os.getenv("GEMINI_PRICE_OUT", "2.50"))
PORT = int(os.getenv("PORT", "8000"))
# MCP URL the Genie agent talks to (it is a real MCP client of our own server).
MCP_INTERNAL_URL = os.getenv("MCP_INTERNAL_URL", f"http://127.0.0.1:{PORT}/mcp")

CORS_ORIGINS = [o for o in os.getenv("CORS_ORIGINS", "*").split(",") if o]

CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
CITY_ALIASES = {
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru", "blr": "Bengaluru",
    "bombay": "Mumbai", "mumbai": "Mumbai",
    "delhi": "Delhi", "new delhi": "Delhi", "ncr": "Delhi",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
    "chennai": "Chennai", "madras": "Chennai",
    "pune": "Pune",
}
