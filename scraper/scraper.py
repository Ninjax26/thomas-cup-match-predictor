"""
BWF Data Scraper
=================
Selenium-based scraper to extract player rankings and match results from
bwfbadminton.com for the Thomas Cup 2026 prediction engine.

Usage:
    python scraper.py                    # Scrape all categories (MS + MD)
    python scraper.py --category MS      # Scrape Men's Singles only
    python scraper.py --players-only     # Scrape rankings (skip match history)
    python scraper.py --dry-run          # Print extracted data without saving

Architecture:
    1. Scrape BWF World Rankings → extract top 100 players per category
    2. Visit each player's profile → extract 24 months of match results
    3. Store everything in MongoDB (players + matches collections)

Note:
    bwfbadminton.com is a JavaScript-rendered SPA. Standard HTTP requests return
    403/empty HTML, so Selenium with Chrome is required. The site's DOM structure
    may change — update selectors in config.py if scraping breaks.
"""

import argparse
import hashlib
import logging
import random
import re
import sys
import time
from datetime import datetime, timedelta
from typing import Any, Optional

from bs4 import BeautifulSoup
from pymongo import MongoClient, UpdateOne
from selenium import webdriver
from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

import config

# ─── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("scraper.log"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ─── Utility Functions ───────────────────────────────────────────────────────

def generate_match_id(
    date_str: str,
    player_a: str,
    player_b: str,
    tournament: str = "",
    round_name: str = "",
) -> str:
    """Generate a deterministic unique match ID from key match attributes."""
    # Sort player names to ensure consistency regardless of who is 'A' vs 'B'
    players_sorted = "_".join(sorted([player_a, player_b]))
    tournament_key = tournament.strip().lower()
    round_key = round_name.strip().lower()
    raw = f"{date_str}_{players_sorted}_{tournament_key}_{round_key}"
    return hashlib.md5(raw.encode()).hexdigest()


def classify_tournament_tier(tournament_name: str) -> int:
    """Map a tournament name to its tier (1–5) for Elo K-factor weighting."""
    name_lower = tournament_name.lower()
    for keyword, tier in config.TOURNAMENT_TIERS.items():
        if keyword in name_lower:
            return tier
    return 5  # Default to lowest tier if unrecognized


def extract_player_id_from_url(url: str) -> Optional[str]:
    """Extract BWF player ID from a profile URL like /player/12345/john-doe."""
    match = re.search(r"/player/(\d+)", url)
    return match.group(1) if match else None


def random_delay():
    """Sleep for a random duration to mimic human behavior."""
    delay = random.uniform(config.REQUEST_DELAY_MIN, config.REQUEST_DELAY_MAX)
    time.sleep(delay)


# ─── Browser Setup ───────────────────────────────────────────────────────────

def create_driver() -> webdriver.Chrome:
    """
    Create a Selenium Chrome WebDriver with anti-detection settings.
    Uses webdriver-manager to auto-download the correct ChromeDriver version.
    """
    options = Options()

    if config.HEADLESS:
        options.add_argument("--headless=new")

    # Anti-detection flags
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--disable-infobars")
    options.add_argument("--disable-extensions")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=1920,1080")
    options.add_argument(
        "--user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    # Suppress logging noise
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    driver.set_page_load_timeout(config.PAGE_LOAD_TIMEOUT)

    # Remove webdriver fingerprint
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {
            "source": """
                Object.defineProperty(navigator, 'webdriver', {
                    get: () => undefined
                });
            """
        },
    )

    logger.info("Chrome WebDriver initialized successfully")
    return driver


# ─── Database ─────────────────────────────────────────────────────────────────

class Database:
    """MongoDB connection manager for storing scraped BWF data."""

    def __init__(self, uri: str = config.MONGO_URI, db_name: str = config.DB_NAME):
        self.client = MongoClient(uri)
        self.db = self.client[db_name]
        self.players = self.db[config.PLAYERS_COLLECTION]
        self.matches = self.db[config.MATCHES_COLLECTION]
        self._ensure_indexes()
        logger.info(f"Connected to MongoDB: {db_name}")

    def _ensure_indexes(self):
        """Create indexes for efficient querying."""
        self.players.create_index("country")
        self.players.create_index("category")
        self.matches.create_index("date")
        self.matches.create_index("player_a_id")
        self.matches.create_index("player_b_id")
        self.matches.create_index("winner_id")
        self.matches.create_index([("player_a_id", 1), ("player_b_id", 1)])

    def upsert_players(self, players: list[dict]):
        """Bulk upsert player documents."""
        if not players:
            return
        operations = [
            UpdateOne(
                {"_id": p["_id"]},
                {"$set": p},
                upsert=True,
            )
            for p in players
        ]
        result = self.players.bulk_write(operations)
        logger.info(
            f"Players upserted: {result.upserted_count} new, "
            f"{result.modified_count} updated"
        )

    def upsert_matches(self, matches: list[dict]):
        """Bulk upsert match documents."""
        if not matches:
            return
        operations = [
            UpdateOne(
                {"_id": m["_id"]},
                {"$set": m},
                upsert=True,
            )
            for m in matches
        ]
        result = self.matches.bulk_write(operations)
        logger.info(
            f"Matches upserted: {result.upserted_count} new, "
            f"{result.modified_count} updated"
        )

    def close(self):
        self.client.close()


# ─── Scraper Core ─────────────────────────────────────────────────────────────

class BWFScraper:
    """
    Selenium-based scraper for bwfbadminton.com.
    Extracts player rankings and match history for Thomas Cup predictions.
    """

    def __init__(self, db: Optional[Database] = None, dry_run: bool = False):
        self.driver = create_driver()
        self.wait = WebDriverWait(
            self.driver,
            config.ELEMENT_WAIT_TIMEOUT,
            ignored_exceptions=[StaleElementReferenceException],
        )
        self.db = db
        self.dry_run = dry_run
        self.scraped_players: list[dict] = []
        self.scraped_matches: list[dict] = []

    def _navigate(self, url: str, retries: int = config.MAX_RETRIES) -> bool:
        """Navigate to a URL with retry logic and random delay."""
        for attempt in range(1, retries + 1):
            try:
                random_delay()
                self.driver.get(url)
                # Wait for the page body to be present
                self.wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))
                return True
            except (TimeoutException, WebDriverException) as e:
                logger.warning(
                    f"Navigation failed (attempt {attempt}/{retries}): {url} — {e}"
                )
                if attempt < retries:
                    backoff = 2 ** attempt + random.uniform(0, 1)
                    logger.info(f"Retrying in {backoff:.1f}s...")
                    time.sleep(backoff)
        logger.error(f"Failed to load page after {retries} retries: {url}")
        return False

    def _find_elements_safe(self, selector: str) -> list:
        """Find elements using a CSS selector, trying multiple comma-separated options."""
        selectors = [s.strip() for s in selector.split(",")]
        for sel in selectors:
            try:
                elements = self.driver.find_elements(By.CSS_SELECTOR, sel)
                if elements:
                    return elements
            except Exception:
                continue
        return []

    def _find_element_safe(self, selector: str) -> Optional[Any]:
        """Find a single element using a CSS selector with fallbacks."""
        elements = self._find_elements_safe(selector)
        return elements[0] if elements else None

    def _get_page_source_soup(self) -> BeautifulSoup:
        """Get BeautifulSoup parsed page source."""
        return BeautifulSoup(self.driver.page_source, "lxml")

    def _wait_for_element(self, selector: str, timeout: int = None) -> Optional[Any]:
        """Wait for an element to appear on the page."""
        timeout = timeout or config.ELEMENT_WAIT_TIMEOUT
        selectors = [s.strip() for s in selector.split(",")]
        for sel in selectors:
            try:
                element = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, sel))
                )
                return element
            except TimeoutException:
                continue
        return None

    # ── Rankings Scraping ─────────────────────────────────────────────────────

    def scrape_rankings(self, category: str = "MS") -> list[dict]:
        """
        Scrape the BWF World Rankings page for a given category.

        Args:
            category: "MS" (Men's Singles) or "MD" (Men's Doubles)

        Returns:
            List of player dicts with _id, name, country, category, rank, profile_url
        """
        cat_info = config.RANKING_CATEGORIES[category]
        url = config.BWF_RANKINGS_URL.format(
            base=config.BWF_BASE_URL,
            category_id=cat_info["id"],
            category_slug=cat_info["slug"],
        )

        logger.info(f"Scraping {cat_info['label']} rankings from: {url}")

        if not self._navigate(url):
            logger.error(f"Could not load rankings page for {category}")
            return []

        players = []
        page = 1

        while len(players) < config.TOP_N_PLAYERS:
            logger.info(
                f"Processing rankings page {page} "
                f"({len(players)}/{config.TOP_N_PLAYERS} players collected)"
            )

            # Wait for rankings content to load
            self._wait_for_element(config.SELECTORS["rankings_table"], timeout=10)

            # Try to parse rankings from the rendered page
            soup = self._get_page_source_soup()
            new_players = self._parse_rankings_page(soup, category)

            if not new_players:
                # Fallback: try to extract from any tabular data on the page
                logger.warning(
                    "Standard selectors failed. Attempting fallback extraction..."
                )
                new_players = self._parse_rankings_fallback(soup, category)

            if not new_players:
                logger.warning(f"No players found on page {page}. Stopping.")
                break

            # Deduplicate
            existing_ids = {p["_id"] for p in players}
            for p in new_players:
                if p["_id"] not in existing_ids and len(players) < config.TOP_N_PLAYERS:
                    players.append(p)
                    existing_ids.add(p["_id"])

            # Try to go to the next page
            if len(players) < config.TOP_N_PLAYERS:
                if not self._go_to_next_rankings_page():
                    # Try "load more" button as alternative
                    if not self._click_load_more():
                        logger.info("No more pages available.")
                        break
                page += 1

        logger.info(
            f"Scraped {len(players)} {cat_info['label']} players from rankings"
        )

        self.scraped_players.extend(players)

        if not self.dry_run and self.db:
            self.db.upsert_players(players)

        return players

    def _parse_rankings_page(
        self, soup: BeautifulSoup, category: str
    ) -> list[dict]:
        """Parse player data from the rankings page using configured selectors."""
        players = []

        # Try finding rows in the rankings table
        selectors = [s.strip() for s in config.SELECTORS["rankings_row"].split(",")]
        rows = []
        for sel in selectors:
            rows = soup.select(sel)
            if rows:
                break

        for row in rows:
            try:
                # Extract rank
                rank_el = row.select_one(
                    config.SELECTORS["player_rank_cell"].split(",")[0].strip()
                )
                rank_text = rank_el.get_text(strip=True) if rank_el else ""
                rank = int(re.sub(r"[^\d]", "", rank_text)) if rank_text else None

                # Extract player name and profile link
                name_el = row.select_one(
                    config.SELECTORS["player_name_cell"].split(",")[0].strip()
                )
                if not name_el:
                    # Try the second selector
                    name_el = row.select_one(
                        config.SELECTORS["player_name_cell"].split(",")[1].strip()
                    )

                if not name_el:
                    continue

                name = name_el.get_text(strip=True)
                profile_url = name_el.get("href", "")
                if profile_url and not profile_url.startswith("http"):
                    profile_url = config.BWF_BASE_URL + profile_url

                # Extract player ID from URL
                player_id = extract_player_id_from_url(profile_url)
                if not player_id:
                    # Generate an ID from the name if URL parsing fails
                    player_id = hashlib.md5(name.encode()).hexdigest()[:12]

                # Extract country
                country_el = row.select_one(
                    config.SELECTORS["player_country_cell"].split(",")[0].strip()
                )
                country = country_el.get_text(strip=True) if country_el else "Unknown"

                players.append(
                    {
                        "_id": player_id,
                        "name": name,
                        "country": country,
                        "current_elo": 1500,
                        "category": category,
                        "rank": rank,
                        "profile_url": profile_url,
                    }
                )
            except Exception as e:
                logger.debug(f"Error parsing ranking row: {e}")
                continue

        return players

    def _parse_rankings_fallback(
        self, soup: BeautifulSoup, category: str
    ) -> list[dict]:
        """
        Fallback parser when standard selectors fail.
        Attempts to find any table or list structure with player data.
        """
        players = []

        # Try any table on the page
        tables = soup.find_all("table")
        for table in tables:
            rows = table.find_all("tr")
            for row in rows[1:]:  # Skip header row
                cells = row.find_all(["td", "th"])
                if len(cells) < 3:
                    continue

                # Look for a link (likely player profile)
                link = row.find("a", href=True)
                if not link:
                    continue

                name = link.get_text(strip=True)
                href = link["href"]
                player_id = extract_player_id_from_url(href)

                if not player_id:
                    player_id = hashlib.md5(name.encode()).hexdigest()[:12]

                # Try to extract rank from first cell
                rank_text = cells[0].get_text(strip=True)
                rank = int(re.sub(r"[^\d]", "", rank_text)) if rank_text else None

                # Try to extract country — look for flag images or text
                country = "Unknown"
                for cell in cells:
                    img = cell.find("img")
                    if img and img.get("alt"):
                        country = img["alt"]
                        break
                    text = cell.get_text(strip=True)
                    if len(text) == 3 and text.isupper():  # IOC country code
                        country = text
                        break

                if name:
                    players.append(
                        {
                            "_id": player_id,
                            "name": name,
                            "country": country,
                            "current_elo": 1500,
                            "category": category,
                            "rank": rank,
                            "profile_url": (
                                href
                                if href.startswith("http")
                                else config.BWF_BASE_URL + href
                            ),
                        }
                    )

        return players

    def _go_to_next_rankings_page(self) -> bool:
        """Click the 'Next' pagination button."""
        try:
            next_btn = self._find_element_safe(config.SELECTORS["pagination_next"])
            if next_btn and next_btn.is_enabled():
                next_btn.click()
                time.sleep(2)  # Wait for page transition
                return True
        except Exception as e:
            logger.debug(f"Pagination next failed: {e}")
        return False

    def _click_load_more(self) -> bool:
        """Click a 'Load More' or 'Show More' button if present."""
        try:
            btn = self._find_element_safe(config.SELECTORS["load_more_button"])
            if btn and btn.is_displayed():
                btn.click()
                time.sleep(2)
                return True
        except Exception as e:
            logger.debug(f"Load more button not found: {e}")
        return False

    # ── Player Match History Scraping ─────────────────────────────────────────

    def scrape_player_matches(
        self, player: dict, lookback_months: int = config.LOOKBACK_MONTHS
    ) -> list[dict]:
        """
        Scrape match history for a single player from their BWF profile page.

        Args:
            player: Player dict with at least '_id', 'name', 'profile_url'
            lookback_months: Number of months of history to collect

        Returns:
            List of match dicts ready for MongoDB insertion
        """
        profile_url = player.get("profile_url", "")
        if not profile_url:
            logger.warning(f"No profile URL for player {player['name']}")
            return []

        logger.info(f"Scraping matches for: {player['name']} ({profile_url})")

        if not self._navigate(profile_url):
            return []

        # Try to click on the "Results" tab
        results_tab = self._find_element_safe(config.SELECTORS["match_results_tab"])
        if results_tab:
            try:
                results_tab.click()
                time.sleep(2)
            except Exception as e:
                logger.debug(f"Could not click results tab: {e}")

        matches = []
        cutoff_date = datetime.now() - timedelta(days=lookback_months * 30)

        # Parse match results from the page
        soup = self._get_page_source_soup()
        raw_matches = self._parse_match_results(soup, player, cutoff_date)
        matches.extend(raw_matches)

        # Try loading more results if available
        max_load_more_clicks = 10
        for _ in range(max_load_more_clicks):
            if not self._click_load_more():
                break
            time.sleep(1.5)
            soup = self._get_page_source_soup()
            more_matches = self._parse_match_results(soup, player, cutoff_date)

            # Check if we got new matches
            existing_ids = {m["_id"] for m in matches}
            new_matches = [m for m in more_matches if m["_id"] not in existing_ids]
            if not new_matches:
                break
            matches.extend(new_matches)

        logger.info(
            f"Scraped {len(matches)} matches for {player['name']} "
            f"(cutoff: {cutoff_date.strftime('%Y-%m-%d')})"
        )

        self.scraped_matches.extend(matches)

        if not self.dry_run and self.db:
            self.db.upsert_matches(matches)

        return matches

    def _parse_match_results(
        self,
        soup: BeautifulSoup,
        player: dict,
        cutoff_date: datetime,
    ) -> list[dict]:
        """Parse match results from a player's profile page."""
        matches = []

        # Try finding match rows
        selectors = [
            s.strip() for s in config.SELECTORS["match_result_row"].split(",")
        ]
        rows = []
        for sel in selectors:
            rows = soup.select(sel)
            if rows:
                break

        for row in rows:
            try:
                match = self._parse_single_match_row(row, player, cutoff_date)
                if match:
                    matches.append(match)
            except Exception as e:
                logger.debug(f"Error parsing match row: {e}")
                continue

        return matches

    def _parse_single_match_row(
        self,
        row: Any,
        player: dict,
        cutoff_date: datetime,
    ) -> Optional[dict]:
        """Parse a single match result row."""

        # Extract date
        date_el = row.select_one(
            config.SELECTORS["match_date"].split(",")[0].strip()
        )
        if not date_el:
            return None

        date_text = date_el.get_text(strip=True)
        match_date = self._parse_date(date_text)
        if not match_date or match_date < cutoff_date:
            return None

        # Extract tournament name
        tournament_el = row.select_one(
            config.SELECTORS["match_tournament"].split(",")[0].strip()
        )
        tournament = tournament_el.get_text(strip=True) if tournament_el else "Unknown"

        # Extract round
        round_el = row.select_one(
            config.SELECTORS["match_round"].split(",")[0].strip()
        )
        round_name = round_el.get_text(strip=True) if round_el else ""

        # Extract opponent
        opponent_el = row.select_one(
            config.SELECTORS["match_opponent"].split(",")[0].strip()
        )
        if not opponent_el:
            # Try second selector
            selectors = config.SELECTORS["match_opponent"].split(",")
            if len(selectors) > 1:
                opponent_el = row.select_one(selectors[1].strip())

        if not opponent_el:
            return None

        opponent_name = opponent_el.get_text(strip=True)
        opponent_href = opponent_el.get("href", "")
        opponent_id = extract_player_id_from_url(opponent_href)
        if not opponent_id:
            opponent_id = hashlib.md5(opponent_name.encode()).hexdigest()[:12]

        # Extract score
        score_el = row.select_one(
            config.SELECTORS["match_score"].split(",")[0].strip()
        )
        score = score_el.get_text(strip=True) if score_el else ""

        # Determine winner
        result_el = row.select_one(
            config.SELECTORS["match_result_indicator"].split(",")[0].strip()
        )
        result_text = result_el.get_text(strip=True).upper() if result_el else ""

        # Determine winner based on result indicator or CSS classes
        won = False
        if "W" in result_text or "WIN" in result_text:
            won = True
        elif row.get("class") and any("win" in c.lower() for c in row.get("class", [])):
            won = True

        # Build the match document
        player_a_id = player["_id"]
        player_b_id = opponent_id
        winner_id = player_a_id if won else player_b_id

        match_id = generate_match_id(
            match_date.strftime("%Y-%m-%d"),
            player_a_id,
            player_b_id,
            tournament=tournament,
            round_name=round_name,
        )

        return {
            "_id": match_id,
            "date": match_date,
            "tournament": tournament,
            "round": round_name,
            "player_a_id": player_a_id,
            "player_b_id": player_b_id,
            "winner_id": winner_id,
            "score_string": score,
            "tournament_tier": classify_tournament_tier(tournament),
            "features": {},  # Populated later by feature_engineering.py
        }

    def _parse_date(self, date_text: str) -> Optional[datetime]:
        """Try multiple date formats to parse a date string."""
        formats = [
            "%Y-%m-%d",
            "%d/%m/%Y",
            "%d %b %Y",
            "%d %B %Y",
            "%b %d, %Y",
            "%B %d, %Y",
            "%Y/%m/%d",
            "%d-%m-%Y",
        ]
        # Clean the text
        date_text = date_text.strip().replace("\n", " ").replace("  ", " ")
        for fmt in formats:
            try:
                return datetime.strptime(date_text, fmt)
            except ValueError:
                continue
        logger.debug(f"Could not parse date: '{date_text}'")
        return None

    # ── Main Run Method ───────────────────────────────────────────────────────

    def run(
        self,
        categories: list[str] = None,
        players_only: bool = False,
    ):
        """
        Execute the full scraping pipeline.

        Args:
            categories: List of category codes to scrape (default: from config)
            players_only: If True, only scrape rankings (skip match history)
        """
        categories = categories or config.CATEGORIES_TO_SCRAPE
        all_players = []

        try:
            # Phase 1: Scrape rankings for each category
            for cat in categories:
                logger.info(f"{'='*60}")
                logger.info(f"PHASE 1: Scraping {cat} Rankings")
                logger.info(f"{'='*60}")
                players = self.scrape_rankings(cat)
                all_players.extend(players)

            if players_only:
                logger.info(
                    f"Players-only mode: scraped {len(all_players)} players. Done."
                )
                return

            # Phase 2: Scrape match history for each player
            logger.info(f"{'='*60}")
            logger.info(
                f"PHASE 2: Scraping match history for {len(all_players)} players"
            )
            logger.info(f"{'='*60}")

            for i, player in enumerate(all_players, 1):
                logger.info(
                    f"[{i}/{len(all_players)}] Processing: {player['name']}"
                )
                self.scrape_player_matches(player)

            # Summary
            logger.info(f"{'='*60}")
            logger.info("SCRAPING COMPLETE")
            logger.info(f"  Players scraped: {len(self.scraped_players)}")
            logger.info(f"  Matches scraped: {len(self.scraped_matches)}")
            logger.info(f"{'='*60}")

        except KeyboardInterrupt:
            logger.warning("Scraping interrupted by user.")
        except Exception as e:
            logger.error(f"Fatal scraping error: {e}", exc_info=True)
        finally:
            self.close()

    def close(self):
        """Clean up resources."""
        try:
            self.driver.quit()
            logger.info("WebDriver closed.")
        except Exception:
            pass

        if self.db:
            self.db.close()


# ─── CLI Entry Point ─────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BWF Badminton Data Scraper for Thomas Cup 2026 Predictions"
    )
    parser.add_argument(
        "--category",
        choices=["MS", "MD", "ALL"],
        default="ALL",
        help="Category to scrape: MS (Men's Singles), MD (Men's Doubles), or ALL",
    )
    parser.add_argument(
        "--players-only",
        action="store_true",
        help="Only scrape player rankings (skip match history)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Extract and print data without saving to MongoDB",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=config.TOP_N_PLAYERS,
        help=f"Number of top players to scrape (default: {config.TOP_N_PLAYERS})",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # Override config
    if args.top_n:
        config.TOP_N_PLAYERS = args.top_n

    categories = (
        config.CATEGORIES_TO_SCRAPE
        if args.category == "ALL"
        else [args.category]
    )

    # Initialize database (unless dry run)
    db = None if args.dry_run else Database()

    scraper = BWFScraper(db=db, dry_run=args.dry_run)

    logger.info("Starting BWF Data Scraper")
    logger.info(f"  Categories: {categories}")
    logger.info(f"  Top N: {config.TOP_N_PLAYERS}")
    logger.info(f"  Lookback: {config.LOOKBACK_MONTHS} months")
    logger.info(f"  Dry run: {args.dry_run}")
    logger.info(f"  Players only: {args.players_only}")

    scraper.run(categories=categories, players_only=args.players_only)

    if args.dry_run:
        print("\n══════ DRY RUN RESULTS ══════")
        print(f"\nPlayers ({len(scraper.scraped_players)}):")
        for p in scraper.scraped_players[:10]:
            print(f"  #{p.get('rank', '?')} {p['name']} ({p['country']}) — ID: {p['_id']}")
        if len(scraper.scraped_players) > 10:
            print(f"  ... and {len(scraper.scraped_players) - 10} more")

        print(f"\nMatches ({len(scraper.scraped_matches)}):")
        for m in scraper.scraped_matches[:10]:
            print(
                f"  {m['date'].strftime('%Y-%m-%d')} | {m['tournament']} | "
                f"{m['player_a_id']} vs {m['player_b_id']} | {m['score_string']}"
            )
        if len(scraper.scraped_matches) > 10:
            print(f"  ... and {len(scraper.scraped_matches) - 10} more")


if __name__ == "__main__":
    main()
