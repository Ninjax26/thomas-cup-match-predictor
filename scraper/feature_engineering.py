"""
Feature Engineering Pipeline
==============================
Processes all matches chronologically and computes dynamic predictive features
for each match. This script MUST process matches in date order to prevent
data leakage — every feature value represents the state BEFORE the match.

Features computed per match:
  1. Dynamic Elo Rating  — Custom Elo with tournament-tier K-factor weighting
  2. H2H Win Percentage  — Player A's historical win rate vs Player B
  3. Recent Form         — Win % of each player's last 5 matches
  4. Fatigue Index       — Days since each player's last recorded match

Elo Formula:
  Expected score:  E_A = 1 / (1 + 10^((R_B - R_A) / 400))
  Rating update:   R_A' = R_A + K * (S_A - E_A)
  Where K is weighted by tournament tier (Tier 1 = 40, Tier 5 = 24)

Usage:
    python feature_engineering.py                    # Process all matches
    python feature_engineering.py --dry-run           # Compute without saving
    python feature_engineering.py --export features.csv  # Export as CSV for ML
    python feature_engineering.py --stats             # Print player stats after
"""

import argparse
import csv
import logging
import sys
from collections import defaultdict
from datetime import datetime
from typing import Optional

from pymongo import MongoClient

import config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("feature_engineering.log"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ─── Elo Rating System ───────────────────────────────────────────────────────

class EloSystem:
    """
    Custom Elo rating system with tournament-tier K-factor weighting.

    The standard Elo expectation formula:
        E_A = 1 / (1 + 10^((R_B - R_A) / 400))

    Update formula:
        R_A' = R_A + K * (S_A - E_A)

    Where:
        S_A = 1 if Player A wins, 0 if Player A loses
        K is determined by tournament tier (higher tier = higher K)
    """

    def __init__(self, initial_rating: float = 1500.0):
        self.initial_rating = initial_rating
        self.ratings: dict[str, float] = defaultdict(lambda: initial_rating)

    def get_rating(self, player_id: str) -> float:
        """Get current Elo rating for a player."""
        return self.ratings[player_id]

    def expected_score(self, rating_a: float, rating_b: float) -> float:
        """
        Calculate expected score (win probability) for player A.

        E_A = 1 / (1 + 10^((R_B - R_A) / 400))
        """
        return 1.0 / (1.0 + 10.0 ** ((rating_b - rating_a) / 400.0))

    def update_ratings(
        self,
        player_a_id: str,
        player_b_id: str,
        player_a_won: bool,
        tournament_tier: int = 5,
    ) -> tuple[float, float]:
        """
        Update Elo ratings after a match.

        Args:
            player_a_id: ID of player A
            player_b_id: ID of player B
            player_a_won: True if player A won
            tournament_tier: 1 (Super 1000) to 5 (International)

        Returns:
            Tuple of (new_rating_a, new_rating_b)
        """
        rating_a = self.ratings[player_a_id]
        rating_b = self.ratings[player_b_id]

        # K-factor based on tournament tier
        k_factor = config.K_FACTORS.get(tournament_tier, 32)

        # Expected scores
        expected_a = self.expected_score(rating_a, rating_b)
        expected_b = 1.0 - expected_a

        # Actual scores
        actual_a = 1.0 if player_a_won else 0.0
        actual_b = 1.0 - actual_a

        # Update ratings
        new_rating_a = rating_a + k_factor * (actual_a - expected_a)
        new_rating_b = rating_b + k_factor * (actual_b - expected_b)

        self.ratings[player_a_id] = new_rating_a
        self.ratings[player_b_id] = new_rating_b

        return new_rating_a, new_rating_b


# ─── Player History Tracker ──────────────────────────────────────────────────

class PlayerHistory:
    """
    Tracks match history per player for computing H2H, form, and fatigue.
    All lookups are O(1) or O(n) where n = number of relevant matches.
    """

    def __init__(self):
        # match_results[player_id] = list of (date, opponent_id, won: bool)
        self.match_results: dict[str, list[tuple[datetime, str, bool]]] = defaultdict(list)

        # h2h_record[player_a][player_b] = {"wins": int, "total": int}
        self.h2h_record: dict[str, dict[str, dict[str, int]]] = defaultdict(
            lambda: defaultdict(lambda: {"wins": 0, "total": 0})
        )

        # last_match_date[player_id] = most recent match datetime
        self.last_match_date: dict[str, datetime] = {}

    def get_h2h_win_rate(self, player_a: str, player_b: str) -> float:
        """
        Get Player A's historical win rate against Player B.
        Returns 0.5 (neutral) if no prior H2H record exists.
        """
        record = self.h2h_record[player_a][player_b]
        if record["total"] == 0:
            return 0.5  # No history → assume even
        return record["wins"] / record["total"]

    def get_recent_form(self, player_id: str, n: int = 5) -> float:
        """
        Get win percentage of a player's last N matches.
        Returns 0.5 if fewer than 1 match in history.
        """
        history = self.match_results[player_id]
        if len(history) == 0:
            return 0.5  # No history → assume average

        recent = history[-n:]  # Last N matches (already in chronological order)
        wins = sum(1 for _, _, won in recent if won)
        return wins / len(recent)

    def get_fatigue_days(self, player_id: str, current_date: datetime) -> float:
        """
        Get the number of days since the player's last match.
        Returns 30.0 (default rest period) if no prior matches.
        """
        last_date = self.last_match_date.get(player_id)
        if last_date is None:
            return 30.0  # No prior match → assume well-rested

        delta = (current_date - last_date).days
        return max(0.0, float(delta))

    def record_match(
        self,
        player_a: str,
        player_b: str,
        player_a_won: bool,
        match_date: datetime,
    ):
        """
        Record a match result into all tracking structures.
        Must be called AFTER features are computed (to avoid leakage).
        """
        # Update match results history
        self.match_results[player_a].append((match_date, player_b, player_a_won))
        self.match_results[player_b].append((match_date, player_a, not player_a_won))

        # Update H2H record
        self.h2h_record[player_a][player_b]["total"] += 1
        self.h2h_record[player_b][player_a]["total"] += 1
        if player_a_won:
            self.h2h_record[player_a][player_b]["wins"] += 1
        else:
            self.h2h_record[player_b][player_a]["wins"] += 1

        # Update last match date
        self.last_match_date[player_a] = match_date
        self.last_match_date[player_b] = match_date


# ─── Feature Engineering Pipeline ────────────────────────────────────────────

class FeatureEngineer:
    """
    Main pipeline that processes matches chronologically and computes
    all predictive features for each match.
    """

    def __init__(self, dry_run: bool = False):
        self.client = MongoClient(config.MONGO_URI)
        self.db = self.client[config.DB_NAME]
        self.players_col = self.db[config.PLAYERS_COLLECTION]
        self.matches_col = self.db[config.MATCHES_COLLECTION]

        self.elo = EloSystem(initial_rating=1500.0)
        self.history = PlayerHistory()
        self.dry_run = dry_run

        # Stats tracking
        self.processed_count = 0
        self.skipped_count = 0
        self.feature_records: list[dict] = []  # For CSV export

    def run(self):
        """
        Execute the full feature engineering pipeline.

        Algorithm:
            1. Load all matches sorted by date ASC
            2. For each match chronologically:
               a. SNAPSHOT current Elo for both players (before update)
               b. CALCULATE H2H win rate (before this match)
               c. CALCULATE recent form for each player (before this match)
               d. CALCULATE fatigue for each player
               e. STORE features in the match document
               f. UPDATE Elo ratings with match outcome
               g. RECORD match in player histories
        """
        logger.info("=" * 60)
        logger.info("FEATURE ENGINEERING PIPELINE")
        logger.info("=" * 60)

        # Step 1: Load all matches chronologically
        matches = list(
            self.matches_col.find({}).sort([("date", 1), ("_id", 1)])
        )
        total = len(matches)
        logger.info(f"Loaded {total} matches to process")

        if total == 0:
            logger.warning("No matches found in database. Run seed_data.py first.")
            return

        # Step 2: Process each match
        for i, match in enumerate(matches, 1):
            try:
                self._process_match(match)
            except Exception as e:
                self.skipped_count += 1
                logger.warning(
                    "Skipping match %s due to invalid record: %s",
                    match.get("_id", "unknown"),
                    e,
                )
                continue

            # Log progress every 500 matches
            if i % 500 == 0 or i == total:
                logger.info(
                    f"Progress: {i}/{total} matches processed "
                    f"({i/total*100:.1f}%)"
                )

        # Step 3: Update final Elo ratings in Player collection
        if not self.dry_run:
            self._update_player_elos()

        # Step 4: Report
        self._print_summary()

    def _process_match(self, match: dict):
        """Process a single match: compute features, update state."""
        player_a = match.get("player_a_id")
        player_b = match.get("player_b_id")
        winner = match.get("winner_id")
        match_date = match.get("date")
        tournament_tier = match.get("tournament_tier", 5)

        if not player_a or not player_b or not winner or not match_date:
            raise ValueError("missing required fields")

        # Ensure match_date is a datetime
        if isinstance(match_date, str):
            match_date = datetime.fromisoformat(match_date)

        if not isinstance(match_date, datetime):
            raise ValueError("invalid match date type")

        if winner not in {player_a, player_b}:
            raise ValueError("winner is not one of the two players")

        player_a_won = (winner == player_a)

        # ── Step A: Snapshot current Elo ratings (BEFORE update) ──────────
        elo_a = self.elo.get_rating(player_a)
        elo_b = self.elo.get_rating(player_b)
        elo_diff = elo_a - elo_b

        # ── Step B: Calculate H2H win rate (BEFORE this match) ────────────
        h2h_win_rate = self.history.get_h2h_win_rate(player_a, player_b)

        # ── Step C: Calculate recent form (BEFORE this match) ─────────────
        form_a = self.history.get_recent_form(player_a, n=5)
        form_b = self.history.get_recent_form(player_b, n=5)

        # ── Step D: Calculate fatigue (days since last match) ─────────────
        fatigue_a = self.history.get_fatigue_days(player_a, match_date)
        fatigue_b = self.history.get_fatigue_days(player_b, match_date)

        # ── Step E: Build feature document ────────────────────────────────
        features = {
            "elo_a": round(elo_a, 2),
            "elo_b": round(elo_b, 2),
            "elo_diff": round(elo_diff, 2),
            "h2h_win_rate": round(h2h_win_rate, 4),
            "form_a": round(form_a, 4),
            "form_b": round(form_b, 4),
            "fatigue_a": round(fatigue_a, 1),
            "fatigue_b": round(fatigue_b, 1),
        }

        # Store for CSV export
        self.feature_records.append({
            "match_id": match["_id"],
            "date": match_date.strftime("%Y-%m-%d") if isinstance(match_date, datetime) else str(match_date),
            "player_a_id": player_a,
            "player_b_id": player_b,
            "player_a_won": 1 if player_a_won else 0,
            **features,
        })

        # ── Step E (cont): Save features to MongoDB ──────────────────────
        if not self.dry_run:
            self.matches_col.update_one(
                {"_id": match["_id"]},
                {"$set": {"features": features}},
            )

        # ── Step F: Update Elo ratings (AFTER feature snapshot) ───────────
        self.elo.update_ratings(player_a, player_b, player_a_won, tournament_tier)

        # ── Step G: Record match in history (AFTER feature computation) ───
        self.history.record_match(player_a, player_b, player_a_won, match_date)

        self.processed_count += 1

    def _update_player_elos(self):
        """Write final Elo ratings back to the Player collection."""
        logger.info("Updating player Elo ratings in database...")
        updated = 0
        for player_id, elo_rating in self.elo.ratings.items():
            result = self.players_col.update_one(
                {"_id": player_id},
                {"$set": {"current_elo": round(elo_rating, 2)}},
            )
            if result.modified_count > 0:
                updated += 1
        logger.info(f"Updated Elo for {updated} players")

    def _print_summary(self):
        """Print a summary of the feature engineering run."""
        print("\n" + "═" * 60)
        print("FEATURE ENGINEERING SUMMARY")
        print("═" * 60)
        print(f"  Matches processed: {self.processed_count}")
        print(f"  Matches skipped:   {self.skipped_count}")

        # Elo statistics
        if self.elo.ratings:
            ratings = list(self.elo.ratings.values())
            ratings.sort(reverse=True)
            print(f"\n  Elo Rating Distribution:")
            print(f"    Highest: {ratings[0]:.1f}")
            print(f"    Lowest:  {ratings[-1]:.1f}")
            print(f"    Mean:    {sum(ratings)/len(ratings):.1f}")
            print(f"    Median:  {ratings[len(ratings)//2]:.1f}")

        # Top 10 players by Elo
        if self.elo.ratings:
            sorted_players = sorted(
                self.elo.ratings.items(), key=lambda x: x[1], reverse=True
            )
            print(f"\n  Top 10 Players by Elo:")
            for i, (pid, elo) in enumerate(sorted_players[:10], 1):
                # Try to fetch name from DB
                player = self.players_col.find_one({"_id": pid})
                name = player["name"] if player else pid
                country = player.get("country", "???") if player else "???"
                print(f"    {i:2}. {name:<35} ({country}) — Elo: {elo:.1f}")

        # Feature statistics
        if self.feature_records:
            elo_diffs = [r["elo_diff"] for r in self.feature_records]
            h2h_rates = [r["h2h_win_rate"] for r in self.feature_records]
            forms_a = [r["form_a"] for r in self.feature_records]

            print(f"\n  Feature Statistics:")
            print(f"    Elo Diff  — mean: {sum(elo_diffs)/len(elo_diffs):7.2f}, "
                  f"range: [{min(elo_diffs):.1f}, {max(elo_diffs):.1f}]")
            print(f"    H2H Rate  — mean: {sum(h2h_rates)/len(h2h_rates):7.4f}, "
                  f"range: [{min(h2h_rates):.4f}, {max(h2h_rates):.4f}]")
            print(f"    Form A    — mean: {sum(forms_a)/len(forms_a):7.4f}, "
                  f"range: [{min(forms_a):.4f}, {max(forms_a):.4f}]")

        # Win correlation check
        if self.feature_records:
            higher_elo_wins = sum(
                1
                for r in self.feature_records
                if (r["elo_diff"] > 0 and r["player_a_won"] == 1)
                or (r["elo_diff"] < 0 and r["player_a_won"] == 0)
            )
            total = len(self.feature_records)
            pct = higher_elo_wins / total * 100 if total > 0 else 0
            print(f"\n  Validation:")
            print(
                f"    Higher-Elo player wins: {higher_elo_wins}/{total} "
                f"({pct:.1f}%) — should be >50% if Elo is predictive"
            )

        print("═" * 60)

    def export_csv(self, filepath: str):
        """Export all computed features to a CSV file for ML training."""
        if not self.feature_records:
            logger.warning("No features to export. Run the pipeline first.")
            return

        fieldnames = [
            "match_id", "date", "player_a_id", "player_b_id",
            "elo_a", "elo_b", "elo_diff",
            "h2h_win_rate", "form_a", "form_b",
            "fatigue_a", "fatigue_b",
            "player_a_won",
        ]

        with open(filepath, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(self.feature_records)

        logger.info(f"Exported {len(self.feature_records)} records to {filepath}")

    def close(self):
        """Clean up database connection."""
        self.client.close()


# ─── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Feature Engineering Pipeline for Thomas Cup Predictor"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute features without saving to MongoDB",
    )
    parser.add_argument(
        "--export",
        type=str,
        metavar="FILE",
        help="Export features to CSV file (e.g., features.csv)",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="Print detailed player statistics after processing",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    engineer = FeatureEngineer(dry_run=args.dry_run)

    try:
        logger.info("Starting feature engineering pipeline...")
        logger.info(f"  Dry run: {args.dry_run}")
        if args.export:
            logger.info(f"  Export to: {args.export}")

        engineer.run()

        if args.export:
            engineer.export_csv(args.export)

    except KeyboardInterrupt:
        logger.warning("Pipeline interrupted by user.")
    except Exception as e:
        logger.error(f"Pipeline error: {e}", exc_info=True)
    finally:
        engineer.close()


if __name__ == "__main__":
    main()
