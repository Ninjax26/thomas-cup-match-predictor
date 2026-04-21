"""
Synthetic Data Seeder
======================
Generates realistic badminton player and match data for development and testing.
This allows the ML pipeline, backend API, and frontend to be built without
depending on live BWF scraping.

The generator creates:
  - ~100 players per category (MS + MD) with real player names & countries
  - ~5,000+ matches spanning 24 months with realistic score distributions
  - Tournament assignments matching real BWF calendar patterns

Usage:
    python seed_data.py                    # Seed with defaults
    python seed_data.py --players 50       # Seed 50 players per category
    python seed_data.py --matches 3000     # Seed 3000 total matches
    python seed_data.py --clear            # Clear existing data before seeding
"""

import argparse
import hashlib
import logging
import random
import sys
from datetime import datetime, timedelta

from pymongo import MongoClient

import config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# ─── Realistic Player Data ───────────────────────────────────────────────────
# Real top badminton players (as of 2024-2026 BWF rankings)

MS_PLAYERS = [
    ("Viktor Axelsen", "DEN"),
    ("Kunlavut Vitidsarn", "THA"),
    ("Anders Antonsen", "DEN"),
    ("Shi Yu Qi", "CHN"),
    ("Jonatan Christie", "INA"),
    ("Kodai Naraoka", "JPN"),
    ("Lee Zii Jia", "MAS"),
    ("Chou Tien Chen", "TPE"),
    ("Loh Kean Yew", "SGP"),
    ("Anthony Sinisuka Ginting", "INA"),
    ("Prannoy H.S.", "IND"),
    ("Lakshya Sen", "IND"),
    ("Li Shi Feng", "CHN"),
    ("Weng Hong Yang", "CHN"),
    ("Lu Guang Zu", "CHN"),
    ("Kenta Nishimoto", "JPN"),
    ("Kean Yew Loh", "SGP"),
    ("Rasmus Gemke", "DEN"),
    ("Ng Tze Yong", "MAS"),
    ("Zhao Jun Peng", "CHN"),
    ("Takuma Obayashi", "JPN"),
    ("Brian Yang", "CAN"),
    ("Angus Ng Ka Long", "HKG"),
    ("Toma Junior Popov", "FRA"),
    ("Christo Popov", "FRA"),
    ("Kantaphon Wangcharoen", "THA"),
    ("Sitthikom Thammasin", "THA"),
    ("Mark Caljouw", "NED"),
    ("Kanta Tsuneyama", "JPN"),
    ("Kidambi Srikanth", "IND"),
    ("Liew Daren", "MAS"),
    ("Kiran George", "IND"),
    ("Nhat Nguyen", "IRL"),
    ("Hans-Kristian Solberg Vittinghus", "DEN"),
    ("Lin Chun-Yi", "TPE"),
    ("Wang Tzu Wei", "TPE"),
    ("Jeon Hyeok Jin", "KOR"),
    ("Chico Aura Dwi Wardoyo", "INA"),
    ("Shesar Hiren Rhustavito", "INA"),
    ("Loh Kean Hean", "MAS"),
    ("Parupalli Kashyap", "IND"),
    ("Tommy Sugiarto", "INA"),
    ("Suppanyu Avihingsanon", "THA"),
    ("Ygor Coelho", "BRA"),
    ("Lee Cheuk Yiu", "HKG"),
    ("Ade Resky Dwicahyo", "AZE"),
    ("Misha Zilberman", "ISR"),
    ("Chou Tien-Chen", "TPE"),
    ("Victor Svendsen", "DEN"),
    ("Ratchanok Intanon", "THA"),
    ("Toby Penty", "ENG"),
    ("Jason Anthony Ho-Shue", "CAN"),
    ("Brice Leverdez", "FRA"),
    ("Pablo Abian", "ESP"),
    ("Danylo Bosniuk", "UKR"),
    ("Duc Phat Nguyen", "VIE"),
    ("Chia Hao Lee", "TPE"),
    ("Soong Joo Ven", "MAS"),
    ("Alwi Farhan", "INA"),
    ("S. Sankar Muthusamy Subramanian", "IND"),
    # Pad to 100 with generated names
]

MD_PLAYERS = [
    ("Fajar Alfian / Muhammad Rian Ardianto", "INA"),
    ("Aaron Chia / Soh Wooi Yik", "MAS"),
    ("Kim Astrup / Anders Skaarup Rasmussen", "DEN"),
    ("Takuro Hoki / Yugo Kobayashi", "JPN"),
    ("Liu Yu Chen / Ou Xuan Yi", "CHN"),
    ("Liang Wei Keng / Wang Chang", "CHN"),
    ("Satwiksairaj Rankireddy / Chirag Shetty", "IND"),
    ("Lee Yang / Wang Chi-Lin", "TPE"),
    ("Goh Sze Fei / Nur Izzuddin", "MAS"),
    ("Muhammad Shohibul Fikri / Bagas Maulana", "INA"),
    ("Ong Yew Sin / Teo Ee Yi", "MAS"),
    ("He Ji Ting / Ren Xiang Yu", "CHN"),
    ("Choi Sol Gyu / Kim Won Ho", "KOR"),
    ("Lu Ching Yao / Yang Po Han", "TPE"),
    ("Mark Lamsfuss / Marvin Seidel", "GER"),
    ("Pramudya Kusumawardana / Yeremia Rambitan", "INA"),
    ("Akira Koga / Taichi Saito", "JPN"),
    ("Ren Xiang Yu / He Ji Ting", "CHN"),
    ("Ben Lane / Sean Vendy", "ENG"),
    ("Ronan Labar / Lucas Corvee", "FRA"),
    ("Leo Rolly Carnando / Daniel Marthin", "INA"),
    ("Kang Min Hyuk / Seo Seung Jae", "KOR"),
    ("Muhammad Rian Ardianto / Fajar Alfian", "INA"),
    ("Mathias Christiansen / Niclas Nohr", "DEN"),
    ("MR Arjun / Dhruv Kapila", "IND"),
    ("Ong Yew Sin / Teo Ee Yi", "MAS"),
    ("Goh V Shem / Tan Wee Kiong", "MAS"),
    ("Vladimir Ivanov / Ivan Sozonov", "RUS"),
    ("Supak Jomkoh / Kittinupong Kedren", "THA"),
    ("Jones Ralfy Jansen / Jan Colin Voelker", "GER"),
    # Pad to 100 with generated names
]

# Thomas Cup participating countries
THOMAS_CUP_COUNTRIES = [
    "CHN", "INA", "JPN", "DEN", "IND", "MAS", "KOR", "TPE",
    "THA", "SGP", "HKG", "FRA", "GER", "ENG", "CAN", "NED",
]

# Realistic tournament list (BWF calendar)
TOURNAMENTS = [
    ("Malaysia Open", "super 750", "MAS"),
    ("India Open", "super 500", "IND"),
    ("All England Open", "super 1000", "ENG"),
    ("Swiss Open", "super 300", "SUI"),
    ("German Open", "super 300", "GER"),
    ("Korea Open", "super 500", "KOR"),
    ("Thailand Open", "super 500", "THA"),
    ("Singapore Open", "super 500", "SGP"),
    ("Indonesia Open", "super 1000", "INA"),
    ("Japan Open", "super 1000", "JPN"),
    ("China Open", "super 1000", "CHN"),
    ("Denmark Open", "super 750", "DEN"),
    ("French Open", "super 750", "FRA"),
    ("BWF World Tour Finals", "world tour finals", ""),
    ("Hylo Open", "super 300", "GER"),
    ("Syed Modi International", "super 300", "IND"),
    ("Malaysia Masters", "super 500", "MAS"),
    ("Indonesia Masters", "super 500", "INA"),
    ("Arctic Open", "super 100", "FIN"),
    ("Taipei Open", "super 300", "TPE"),
    ("Australian Open", "super 500", "AUS"),
    ("US Open", "international", "USA"),
    ("Canada Open", "super 100", "CAN"),
    ("Vietnam Open", "super 100", "VIE"),
    ("Spain Masters", "super 300", "ESP"),
    ("BWF World Championships", "world championships", ""),
    ("Asia Championships", "continental", ""),
    ("European Championships", "continental", ""),
    ("Sudirman Cup", "sudirman cup", ""),
]

ROUNDS = [
    "R32", "R16", "QF", "SF", "F",
]


def generate_id(text: str) -> str:
    """Generate deterministic ID from text."""
    return hashlib.md5(text.encode()).hexdigest()[:12]


def pad_player_list(base_list: list, target_count: int, category: str) -> list:
    """Pad a player list with generated names to reach target_count."""
    players = list(base_list)

    # Add synthetic players from Thomas Cup countries
    i = len(players)
    while len(players) < target_count:
        country = random.choice(THOMAS_CUP_COUNTRIES)
        if category == "MD":
            name = f"Player {i+1}A / Player {i+1}B"
        else:
            name = f"Player {i+1}"
        players.append((name, country))
        i += 1

    return players[:target_count]


def generate_realistic_score(winner_strength: float = 0.6) -> str:
    """
    Generate a realistic badminton score string.

    Args:
        winner_strength: 0.5 (even match) to 1.0 (dominant winner)

    Returns:
        Score string like "21-15, 21-18" or "21-19, 14-21, 21-17"
    """
    games = []
    games_needed = 2  # Best of 3
    winner_games = 0
    loser_games = 0

    while winner_games < 2 and loser_games < 2:
        if random.random() < winner_strength:
            # Winner wins this game
            winner_score = 21
            loser_score = random.choices(
                range(5, 22),
                weights=[
                    1, 1, 1, 2, 2, 3, 3, 4, 5, 6, 7, 8, 8, 7, 5, 3, 2
                ],
                k=1,
            )[0]
            if loser_score >= 20:
                # Deuce scenario
                winner_score = loser_score + 2
                if winner_score > 30:
                    winner_score = 30
                    loser_score = 29
            games.append(f"{winner_score}-{loser_score}")
            winner_games += 1
        else:
            # Loser wins this game
            loser_score = 21
            winner_score = random.choices(
                range(8, 22),
                weights=[1, 1, 2, 3, 4, 5, 6, 7, 8, 8, 7, 5, 3, 2],
                k=1,
            )[0]
            if winner_score >= 20:
                loser_score = winner_score + 2
                if loser_score > 30:
                    loser_score = 30
                    winner_score = 29
            games.append(f"{winner_score}-{loser_score}")
            loser_games += 1

    return ", ".join(games)


def generate_match_date(start_date: datetime, end_date: datetime) -> datetime:
    """Generate a random match date, biased toward tournament weeks."""
    delta = (end_date - start_date).days
    return start_date + timedelta(days=random.randint(0, delta))


def seed_database(
    num_players_per_category: int = 60,
    num_matches: int = 5000,
    clear_existing: bool = False,
):
    """
    Generate and insert synthetic player and match data into MongoDB.
    """
    client = MongoClient(config.MONGO_URI)
    db = client[config.DB_NAME]
    players_col = db[config.PLAYERS_COLLECTION]
    matches_col = db[config.MATCHES_COLLECTION]

    if clear_existing:
        logger.info("Clearing existing data...")
        players_col.delete_many({})
        matches_col.delete_many({})

    # ── Generate Players ──────────────────────────────────────────────────────

    all_players = []

    for category, base_list in [("MS", MS_PLAYERS), ("MD", MD_PLAYERS)]:
        padded = pad_player_list(base_list, num_players_per_category, category)

        for rank, (name, country) in enumerate(padded, 1):
            player_id = generate_id(f"{category}_{name}")
            player = {
                "_id": player_id,
                "name": name,
                "country": country,
                "current_elo": 1500,
                "category": category,
                "rank": rank,
                "profile_url": f"https://bwfbadminton.com/player/{player_id}/{name.lower().replace(' ', '-')}",
            }
            all_players.append(player)

    # Insert players
    for p in all_players:
        players_col.update_one({"_id": p["_id"]}, {"$set": p}, upsert=True)

    logger.info(f"Seeded {len(all_players)} players ({num_players_per_category} per category)")

    # ── Generate Matches ──────────────────────────────────────────────────────

    end_date = datetime(2026, 4, 20)
    start_date = end_date - timedelta(days=config.LOOKBACK_MONTHS * 30)

    # Group players by category
    ms_players = [p for p in all_players if p["category"] == "MS"]
    md_players = [p for p in all_players if p["category"] == "MD"]

    matches = []
    matches_per_category = {
        "MS": num_matches // 2 + (num_matches % 2),
        "MD": num_matches // 2,
    }

    for category_players, cat_label in [
        (ms_players, "MS"),
        (md_players, "MD"),
    ]:
        category_match_count = matches_per_category[cat_label]
        logger.info(f"Generating {category_match_count} {cat_label} matches...")

        for _ in range(category_match_count):
            # Pick two different players
            player_a, player_b = random.sample(category_players, 2)

            # Higher-ranked players win more often (weighted by rank difference)
            rank_a = player_a.get("rank", 50)
            rank_b = player_b.get("rank", 50)

            # Win probability based on rank (lower rank = better)
            strength_diff = (rank_b - rank_a) / 100.0
            win_prob_a = 1 / (1 + 10 ** (-strength_diff))

            player_a_wins = random.random() < win_prob_a
            winner = player_a if player_a_wins else player_b

            # Generate match details
            tournament = random.choice(TOURNAMENTS)
            match_date = generate_match_date(start_date, end_date)
            round_name = random.choice(ROUNDS)

            # Generate score
            winner_strength = 0.55 + abs(strength_diff) * 0.3
            winner_strength = min(winner_strength, 0.85)
            score = generate_realistic_score(winner_strength)

            match_id = hashlib.md5(
                f"{match_date.strftime('%Y-%m-%d')}_{player_a['_id']}_{player_b['_id']}_{random.randint(0,9999)}".encode()
            ).hexdigest()

            match_doc = {
                "_id": match_id,
                "date": match_date,
                "tournament": tournament[0],
                "round": round_name,
                "player_a_id": player_a["_id"],
                "player_b_id": player_b["_id"],
                "winner_id": winner["_id"],
                "score_string": score,
                "tournament_tier": config.TOURNAMENT_TIERS.get(
                    tournament[1], 5
                ),
                "features": {},
            }
            matches.append(match_doc)

    # Bulk insert matches
    if matches:
        for m in matches:
            matches_col.update_one({"_id": m["_id"]}, {"$set": m}, upsert=True)

    logger.info(f"Seeded {len(matches)} matches total")

    # ── Summary ───────────────────────────────────────────────────────────────

    print("\n" + "═" * 60)
    print("SEED DATA SUMMARY")
    print("═" * 60)
    print(f"  Players: {players_col.count_documents({})}")
    print(f"    MS: {players_col.count_documents({'category': 'MS'})}")
    print(f"    MD: {players_col.count_documents({'category': 'MD'})}")
    print(f"  Matches: {matches_col.count_documents({})}")
    print(f"  Date range: {start_date.strftime('%Y-%m-%d')} → {end_date.strftime('%Y-%m-%d')}")

    # Show sample data
    print(f"\n  Top 5 MS Players:")
    for p in players_col.find({"category": "MS"}).sort("rank", 1).limit(5):
        print(f"    #{p['rank']} {p['name']} ({p['country']})")

    print(f"\n  Sample Matches:")
    for m in matches_col.find().sort("date", -1).limit(5):
        pa = players_col.find_one({"_id": m["player_a_id"]})
        pb = players_col.find_one({"_id": m["player_b_id"]})
        pa_name = pa["name"] if pa else m["player_a_id"]
        pb_name = pb["name"] if pb else m["player_b_id"]
        w = "A" if m["winner_id"] == m["player_a_id"] else "B"
        print(
            f"    {m['date'].strftime('%Y-%m-%d')} | {m['tournament']:<25} | "
            f"{pa_name} vs {pb_name} | {m['score_string']} | Winner: {w}"
        )

    print("═" * 60)
    client.close()


# ─── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed MongoDB with synthetic badminton match data"
    )
    parser.add_argument(
        "--players",
        type=int,
        default=60,
        help="Number of players per category (default: 60)",
    )
    parser.add_argument(
        "--matches",
        type=int,
        default=5000,
        help="Total number of matches to generate (default: 5000)",
    )
    parser.add_argument(
        "--clear",
        action="store_true",
        help="Clear existing data before seeding",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    logger.info("Starting synthetic data seeder...")
    logger.info(f"  Players per category: {args.players}")
    logger.info(f"  Total matches: {args.matches}")
    logger.info(f"  Clear existing: {args.clear}")

    seed_database(
        num_players_per_category=args.players,
        num_matches=args.matches,
        clear_existing=args.clear,
    )
    logger.info("Seeding complete!")


if __name__ == "__main__":
    main()
