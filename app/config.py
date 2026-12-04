"""Settings read once from the environment (.env is loaded if present)."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # python-dotenv is optional
    pass

BRAVE_API_KEY = os.getenv("BRAVE_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
DB_PATH = os.getenv("DB_PATH", "internrank.db")
SCHEDULE_TIME = os.getenv("SCHEDULE_TIME", "14:00")
# Demo mode is off by default (live employer boards need no key). DEMO_MODE=1 starts with it on;
# after that the toggle in the top bar decides, and the choice is saved in the database.
DEMO_MODE = os.getenv("DEMO_MODE", "0") == "1"
# Shared secret agents send as X-Ingest-Token to POST /api/ingest. Empty = ingest is switched off (503).
INGEST_TOKEN = os.getenv("INGEST_TOKEN", "").strip()
ENV_PATH = Path(os.getenv("ENV_PATH", Path(__file__).resolve().parent.parent / ".env"))
# Your uploaded résumé (file + parsed profile) is kept here, gitignored, never sent anywhere.
RESUME_DIR = Path(__file__).resolve().parent.parent / "data" / "resume"
# Application tracker export (.xlsx, gitignored). A relative path is relative to the repo folder.
TRACKER_PATH = Path(os.getenv("TRACKER_PATH", "data/applications.xlsx").strip() or "data/applications.xlsx")
if not TRACKER_PATH.is_absolute():
    TRACKER_PATH = Path(__file__).resolve().parent.parent / TRACKER_PATH


def save_brave_key(key: str) -> None:
    """Write BRAVE_API_KEY into the local .env (created if missing) and use it straight away."""
    global BRAVE_API_KEY
    key = key.strip()
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    lines = [l for l in lines if not l.startswith("BRAVE_API_KEY=")]
    if key:
        lines.append(f"BRAVE_API_KEY={key}")
    ENV_PATH.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    BRAVE_API_KEY = key

# Stipend floors in INR per month (guaranteed cash, not the top of an "up to" range).
FLOOR_ENGINEERING = 40_000
FLOOR_RESEARCH = 20_000

# Approximate INR per unit of foreign currency, used only to compare stipends with the floors.
# Edit these if rates move; they are not live rates.
INR_PER = {"INR": 1.0, "USD": 85.0, "EUR": 92.0, "GBP": 108.0, "CHF": 97.0,
           "SGD": 64.0, "CAD": 61.0, "AUD": 56.0, "JPY": 0.57}
FX_NOTE = "Approximate fixed rates (USD 85, EUR 92, GBP 108, CHF 97 INR); edit app/config.py."

# Domains that repost other employers' jobs. Direct employer, ATS, university and lab pages rank first.
AGGREGATORS = {"linkedin.com", "indeed.com", "glassdoor.com", "naukri.com", "internshala.com",
               "himalayas.app", "wellfound.com", "simplyhired.com", "ziprecruiter.com",
               "monster.com", "unstop.com", "foundit.in", "instahyre.com", "remoteok.com"}
EMPLOYER_ATS = {"greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com",
                "myworkdayjobs.com", "recruitee.com", "breezy.hr"}
