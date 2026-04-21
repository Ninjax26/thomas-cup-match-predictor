CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE IF NOT EXISTS players (
    player_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    bwf_id VARCHAR(128) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    country VARCHAR(3) NOT NULL,
    current_elo DOUBLE PRECISION NOT NULL DEFAULT 1500
);

CREATE TABLE IF NOT EXISTS tournaments (
    tournament_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    year INTEGER NOT NULL,
    level VARCHAR(64) NOT NULL,
    UNIQUE (name, year)
);

CREATE TABLE IF NOT EXISTS matches (
    match_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tournament_id UUID NOT NULL REFERENCES tournaments(tournament_id) ON DELETE RESTRICT,
    date TIMESTAMPTZ NOT NULL,
    discipline VARCHAR(8) NOT NULL,
    status VARCHAR(32) NOT NULL,
    CHECK (discipline IN ('MS', 'WS', 'MD', 'WD', 'XD'))
);

CREATE TABLE IF NOT EXISTS teams (
    team_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    description VARCHAR(255) NOT NULL
);

CREATE TABLE IF NOT EXISTS match_teams (
    match_id UUID NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    team_id UUID NOT NULL REFERENCES teams(team_id) ON DELETE CASCADE,
    is_winner BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (match_id, team_id)
);

CREATE TABLE IF NOT EXISTS games (
    game_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id UUID NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    game_number INTEGER NOT NULL,
    score_string VARCHAR(32) NOT NULL,
    UNIQUE (match_id, game_number),
    CHECK (game_number BETWEEN 1 AND 3)
);

CREATE INDEX IF NOT EXISTS idx_players_country ON players(country);
CREATE INDEX IF NOT EXISTS idx_tournaments_year ON tournaments(year);
CREATE INDEX IF NOT EXISTS idx_matches_tournament_id ON matches(tournament_id);
CREATE INDEX IF NOT EXISTS idx_matches_date ON matches(date);
CREATE INDEX IF NOT EXISTS idx_matches_discipline ON matches(discipline);
CREATE INDEX IF NOT EXISTS idx_match_teams_team_id ON match_teams(team_id);
CREATE INDEX IF NOT EXISTS idx_games_match_id ON games(match_id);