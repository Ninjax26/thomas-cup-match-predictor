import { Router } from "express";

import { query } from "../db";

const router = Router();

router.get("/test-db", async (_req, res) => {
  try {
    // This join works for singles seed data where each team description is the player name.
    const result = await query<{
      player_id: string;
      player_name: string;
      country: string;
      current_elo: number;
      team_id: string;
      match_id: string;
      match_date: string;
      discipline: string;
      status: string;
      is_winner: boolean;
      tournament_name: string;
      tournament_year: number;
      tournament_level: string;
    }>(
      `
      SELECT
        p.player_id,
        p.name AS player_name,
        p.country,
        p.current_elo,
        t.team_id,
        m.match_id,
        m.date::text AS match_date,
        m.discipline,
        m.status,
        mt.is_winner,
        tr.name AS tournament_name,
        tr.year AS tournament_year,
        tr.level AS tournament_level
      FROM players p
      INNER JOIN teams t
        ON t.description = p.name
      INNER JOIN match_teams mt
        ON mt.team_id = t.team_id
      INNER JOIN matches m
        ON m.match_id = mt.match_id
      INNER JOIN tournaments tr
        ON tr.tournament_id = m.tournament_id
      ORDER BY m.date DESC, p.name ASC;
      `,
    );

    res.status(200).json({
      success: true,
      count: result.rowCount,
      data: result.rows,
    });
  } catch (error) {
    console.error("Failed /api/test-db query:", error);
    res.status(500).json({
      success: false,
      message: "Database test query failed",
    });
  }
});

export default router;
