import os
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SECRET_KEY = os.environ["SUPABASE_SECRET_KEY"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

# Fast/cheap model for 40-headline triage; flagship Flash for crisp 2-part synthesis
GEMINI_TRIAGE_MODEL = os.getenv("GEMINI_TRIAGE_MODEL", "gemini-3.5-flash-lite")
GEMINI_CARD_MODEL = os.getenv("GEMINI_CARD_MODEL", "gemini-3.8-flash")

TTS_VOICE = os.getenv("TTS_VOICE", "en-IN-NeerjaNeural")
TTS_RATE = os.getenv("TTS_RATE", "+5%")

LOOKBACK_HOURS = 28
MAX_DAILY_CARDS = 10
MIN_RELEVANCE_SCORE = 7
DEDUP_SIMILARITY_THRESHOLD = 0.68

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml, text/html;q=0.9,*/*;q=0.8",
}

# Priority determines which version survives cross-source deduplication (higher wins)
RSS_FEEDS = [
    {
        "source_name": "The Indian Express",
        "section": "Explained",
        "url": "https://indianexpress.com/section/explained/feed/",
        "priority": 4,
    },
    {
        "source_name": "The Indian Express",
        "section": "Explained Economics",
        "url": "https://indianexpress.com/section/explained/explained-economics/feed/",
        "priority": 4,
    },
    {
        "source_name": "The Indian Express",
        "section": "Editorial",
        "url": "https://indianexpress.com/section/opinion/editorials/feed/",
        "priority": 3,
    },
    {
        "source_name": "PIB",
        "section": "Official Release",
        "url": "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1",
        "priority": 3,
    },
    {
        "source_name": "The Indian Express",
        "section": "Economy",
        "url": "https://indianexpress.com/section/business/economy/feed/",
        "priority": 2,
    },
    {
        "source_name": "The Indian Express",
        "section": "India",
        "url": "https://indianexpress.com/section/india/feed/",
        "priority": 1,
    },
]

# Deterministic Stage 2 regex blocklist (zero LLM cost)
NOISE_PATTERNS = [
    r"\b(ipl|bcci|wicket|innings|cricket|football|tennis|badminton|box office|bollywood|tollywood|trailer)\b",
    r"\b(murder|arrested|bail plea|road accident|drowns|suicide|robbery|theft|fir lodged)\b",
    r"\b(sensex|nifty|multibagger|share price|quarterly profit|q[1-4] earnings|stock tip)\b",
    r"\b(election rally|slams opposition|hits back at|defection|ticket distribution|poll manifesto)\b",
    r"\b(pm congratulates|condolence message|greets people on|inaugurates pavilion|wins gold medal at iitf)\b",
]