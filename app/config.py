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
# Demo mode: forced on by DEMO_MODE=1, and automatically on when there is no Brave key.
DEMO_MODE = os.getenv("DEMO_MODE", "0") == "1" or not BRAVE_API_KEY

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
