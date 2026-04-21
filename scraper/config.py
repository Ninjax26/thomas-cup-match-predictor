"""
Configuration for BWF Data Scraper
===================================
Central configuration for URLs, CSS selectors, constants, and database settings.
All scraping targets point to bwfbadminton.com (the current official BWF website
since tournamentsoftware.com was retired in Jan 2025).
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ─── Database ────────────────────────────────────────────────────────────────
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/thomas_cup_predictor")
DB_NAME = "thomas_cup_predictor"
PLAYERS_COLLECTION = "players"
MATCHES_COLLECTION = "matches"

# ─── Scraper Behavior ────────────────────────────────────────────────────────
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
REQUEST_DELAY_MIN = int(os.getenv("REQUEST_DELAY_MIN", "2"))
REQUEST_DELAY_MAX = int(os.getenv("REQUEST_DELAY_MAX", "5"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
PAGE_LOAD_TIMEOUT = 30  # seconds
ELEMENT_WAIT_TIMEOUT = 15  # seconds

# ─── BWF Website URLs ────────────────────────────────────────────────────────
BWF_BASE_URL = "https://bwfbadminton.com"

# Rankings pages — {category_id}: 6 = Men's Singles, 8 = Men's Doubles
BWF_RANKINGS_URL = (
    "{base}/rankings/2/bwf-world-rankings/{category_id}/{category_slug}"
)

RANKING_CATEGORIES = {
    "MS": {"id": "6", "slug": "men-s-singles", "label": "Men's Singles"},
    "MD": {"id": "8", "slug": "men-s-doubles", "label": "Men's Doubles"},
}

# Player profile — {player_id} is the BWF unique identifier
BWF_PLAYER_PROFILE_URL = "{base}/player/{player_id}"

# ─── CSS Selectors (BWF SPA) ─────────────────────────────────────────────────
# These selectors target the bwfbadminton.com React/Next.js SPA.
# They may need updating if BWF changes their frontend.

SELECTORS = {
    # Rankings page
    "rankings_table": "table.ranking-table, div.ranking-table, [class*='ranking']",
    "rankings_row": "table.ranking-table tbody tr, div.ranking-table [class*='row']",
    "player_name_cell": "td:nth-child(3) a, [class*='player-name'] a",
    "player_country_cell": "td:nth-child(4), [class*='country']",
    "player_rank_cell": "td:nth-child(1), [class*='rank']",
    "pagination_next": "button[aria-label='Next'], a.next, [class*='pagination'] [class*='next']",
    "load_more_button": "button[class*='load-more'], button[class*='show-more']",

    # Player profile page
    "player_profile_name": "h1, [class*='player-name'], [class*='profile-name']",
    "player_profile_country": "[class*='player-country'], [class*='nationality']",
    "match_results_tab": "[class*='results'], a[href*='results'], button[class*='results']",
    "match_results_table": "table[class*='results'], [class*='match-results']",
    "match_result_row": "table[class*='results'] tbody tr, [class*='match-row']",

    # Match result cells (within a row)
    "match_date": "td:nth-child(1), [class*='date']",
    "match_tournament": "td:nth-child(2), [class*='tournament']",
    "match_round": "td:nth-child(3), [class*='round']",
    "match_opponent": "td:nth-child(4) a, [class*='opponent'] a",
    "match_score": "td:nth-child(5), [class*='score']",
    "match_result_indicator": "td:nth-child(6), [class*='result'], [class*='win-loss']",
}

# ─── Tournament Tier Mapping ─────────────────────────────────────────────────
# Used for Elo K-factor weighting. Higher tier = higher K-factor.
TOURNAMENT_TIERS = {
    # Tier 1: Major Finals & Super 1000
    "thomas cup": 1,
    "uber cup": 1,
    "sudirman cup": 1,
    "world championships": 1,
    "world tour finals": 1,
    "super 1000": 1,
    "all england": 1,
    "indonesia open": 1,
    "china open": 1,
    "japan open": 1,

    # Tier 2: Super 750
    "super 750": 2,
    "malaysia open": 2,
    "denmark open": 2,
    "french open": 2,

    # Tier 3: Super 500
    "super 500": 3,
    "india open": 3,
    "korea open": 3,
    "singapore open": 3,

    # Tier 4: Super 300 / Super 100
    "super 300": 4,
    "super 100": 4,

    # Tier 5: International / Other
    "international": 5,
    "continental": 5,
}

# K-factor by tier (higher tier = more impactful rating change)
K_FACTORS = {
    1: 40,
    2: 36,
    3: 32,
    4: 28,
    5: 24,
}

# ─── Scrape Parameters ───────────────────────────────────────────────────────
TOP_N_PLAYERS = 100  # Number of players to scrape per category
LOOKBACK_MONTHS = 24  # How many months of match history to collect
CATEGORIES_TO_SCRAPE = ["MS", "MD"]  # Men's Singles and Men's Doubles
