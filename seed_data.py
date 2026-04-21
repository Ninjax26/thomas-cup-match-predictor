import os
import uuid
from datetime import datetime

import psycopg2
from psycopg2.extras import execute_batch


def get_connection():
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        user=os.getenv("POSTGRES_USER", "thomas_user"),
        password=os.getenv("POSTGRES_PASSWORD", "thomas_password"),
        dbname=os.getenv("POSTGRES_DB", "thomas_cup_predictor"),
    )


def seed():
    players = [
        {
            "player_id": str(uuid.uuid4()),
            "bwf_id": "SHIYUQI-001",
            "name": "Shi Yu Qi",
            "country": "CHN",
            "current_elo": 1568.2,
        },
        {
            "player_id": str(uuid.uuid4()),
            "bwf_id": "AXELSEN-001",
            "name": "Viktor Axelsen",
            "country": "DEN",
            "current_elo": 1592.4,
        },
        {
            "player_id": str(uuid.uuid4()),
            "bwf_id": "LAKSHYA-001",
            "name": "Lakshya Sen",
            "country": "IND",
            "current_elo": 1512.7,
        },
        {
            "player_id": str(uuid.uuid4()),
            "bwf_id": "JONATAN-001",
            "name": "Jonatan Christie",
            "country": "INA",
            "current_elo": 1540.9,
        },
    ]

    tournament_id = str(uuid.uuid4())

    matches = [
        {
            "match_id": str(uuid.uuid4()),
            "date": datetime.fromisoformat("2024-05-01T10:00:00"),
            "discipline": "MS",
            "status": "completed",
            "a": "Shi Yu Qi",
            "b": "Viktor Axelsen",
            "winner": "Shi Yu Qi",
        },
        {
            "match_id": str(uuid.uuid4()),
            "date": datetime.fromisoformat("2024-05-01T12:30:00"),
            "discipline": "MS",
            "status": "completed",
            "a": "Lakshya Sen",
            "b": "Jonatan Christie",
            "winner": "Jonatan Christie",
        },
        {
            "match_id": str(uuid.uuid4()),
            "date": datetime.fromisoformat("2024-05-02T11:00:00"),
            "discipline": "MS",
            "status": "completed",
            "a": "Shi Yu Qi",
            "b": "Lakshya Sen",
            "winner": "Shi Yu Qi",
        },
    ]

    team_rows = []
    match_team_rows = []

    for m in matches:
        team_a_id = str(uuid.uuid4())
        team_b_id = str(uuid.uuid4())

        team_rows.append((team_a_id, m["a"]))
        team_rows.append((team_b_id, m["b"]))

        match_team_rows.append((m["match_id"], team_a_id, m["winner"] == m["a"]))
        match_team_rows.append((m["match_id"], team_b_id, m["winner"] == m["b"]))

    conn = get_connection()
    conn.autocommit = False

    try:
        with conn.cursor() as cur:
            execute_batch(
                cur,
                """
                INSERT INTO players (player_id, bwf_id, name, country, current_elo)
                VALUES (%(player_id)s, %(bwf_id)s, %(name)s, %(country)s, %(current_elo)s)
                ON CONFLICT (bwf_id)
                DO UPDATE SET
                    name = EXCLUDED.name,
                    country = EXCLUDED.country,
                    current_elo = EXCLUDED.current_elo;
                """,
                players,
            )

            cur.execute(
                """
                INSERT INTO tournaments (tournament_id, name, year, level)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (name, year)
                DO UPDATE SET level = EXCLUDED.level
                RETURNING tournament_id;
                """,
                (tournament_id, "2024 Thomas Cup", 2024, "Thomas Cup"),
            )
            returned = cur.fetchone()
            if returned:
                tournament_id = str(returned[0])
            else:
                cur.execute(
                    "SELECT tournament_id FROM tournaments WHERE name = %s AND year = %s",
                    ("2024 Thomas Cup", 2024),
                )
                tournament_id = str(cur.fetchone()[0])

            match_rows = []
            for m in matches:
                row = dict(m)
                row["tournament_id"] = tournament_id
                match_rows.append(row)

            execute_batch(
                cur,
                """
                INSERT INTO matches (match_id, tournament_id, date, discipline, status)
                VALUES (%(match_id)s, %(tournament_id)s, %(date)s, %(discipline)s, %(status)s)
                ON CONFLICT (match_id) DO NOTHING;
                """,
                match_rows,
                page_size=100,
            )

            execute_batch(
                cur,
                """
                INSERT INTO teams (team_id, description)
                VALUES (%s, %s)
                ON CONFLICT (team_id) DO NOTHING;
                """,
                team_rows,
            )

            execute_batch(
                cur,
                """
                INSERT INTO match_teams (match_id, team_id, is_winner)
                VALUES (%s, %s, %s)
                ON CONFLICT (match_id, team_id)
                DO UPDATE SET is_winner = EXCLUDED.is_winner;
                """,
                match_team_rows,
            )

        conn.commit()
        print("Seed complete: inserted players, tournament, matches, teams, match_teams.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    seed()
