import dotenv from "dotenv";
import { Pool, type QueryResult, type QueryResultRow } from "pg";

dotenv.config();

const pool = new Pool({
  host: process.env.POSTGRES_HOST ?? process.env.PGHOST ?? "localhost",
  port: Number(process.env.POSTGRES_PORT ?? process.env.PGPORT ?? 5432),
  user: process.env.POSTGRES_USER ?? process.env.PGUSER ?? "thomas_user",
  password:
    process.env.POSTGRES_PASSWORD ?? process.env.PGPASSWORD ?? "thomas_password",
  database:
    process.env.POSTGRES_DB ?? process.env.PGDATABASE ?? "thomas_cup_predictor",
  max: Number(process.env.POSTGRES_POOL_MAX ?? 20),
  idleTimeoutMillis: Number(process.env.POSTGRES_IDLE_TIMEOUT_MS ?? 30000),
  connectionTimeoutMillis: Number(
    process.env.POSTGRES_CONNECTION_TIMEOUT_MS ?? 5000,
  ),
});

pool.on("error", (err) => {
  console.error("Unexpected PostgreSQL pool error:", err);
});

export async function query<T extends QueryResultRow = QueryResultRow>(
  text: string,
  params: unknown[] = [],
): Promise<QueryResult<T>> {
  return pool.query<T>(text, params);
}

export async function verifyConnection(): Promise<void> {
  const result = await query<{ total: string }>(
    "SELECT COUNT(*)::text AS total FROM players",
  );
  const totalPlayers = Number(result.rows[0]?.total ?? 0);
  console.log(`PostgreSQL connected. players count: ${totalPlayers}`);
}

export { pool };
