import cors from "cors";
import dotenv from "dotenv";
import express from "express";

import { verifyConnection } from "./db";
import testRoutes from "./routes/test";

dotenv.config();

const app = express();

app.use(cors());
app.use(express.json());
app.use("/api", testRoutes);

app.get("/health", (_req, res) => {
  res.status(200).json({ status: "ok" });
});

const port = Number(process.env.PORT ?? 8000);

async function bootstrap(): Promise<void> {
  try {
    await verifyConnection();

    app.listen(port, () => {
      console.log(`Backend running on port ${port}`);
    });
  } catch (error) {
    console.error("Failed to verify PostgreSQL connection on startup:", error);
    process.exit(1);
  }
}

void bootstrap();
