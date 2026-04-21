/**
 * Match Mongoose Schema
 * ======================
 * Represents a single badminton match between two players (or pairs).
 *
 * Design decisions:
 *   - _id is a string hash of (date + sorted player IDs) for deterministic dedup
 *   - player_a / player_b ordering is arbitrary (whoever the scraper encounters first)
 *   - features{} is an embedded sub-document populated by feature_engineering.py
 *     AFTER all matches are sorted chronologically (to prevent data leakage)
 *   - tournament_tier (1–5) drives the Elo K-factor weighting
 *
 * Relationships:
 *   player_a_id → Player._id
 *   player_b_id → Player._id
 *   winner_id   → Player._id
 */

import mongoose, { Schema, Document } from "mongoose";

// ─── TypeScript Interfaces ───────────────────────────────────────────────────

/**
 * Predictive features computed for each match.
 * These are calculated chronologically by feature_engineering.py to avoid
 * data leakage — every value represents the state BEFORE this match was played.
 */
export interface IMatchFeatures {
  /** Player A's Elo rating before this match */
  elo_a: number;
  /** Player B's Elo rating before this match */
  elo_b: number;
  /** Elo difference (elo_a - elo_b). Positive = A is stronger */
  elo_diff: number;
  /** Player A's historical win rate vs Player B (0.0–1.0) before this match */
  h2h_win_rate: number;
  /** Player A's win rate in last 5 matches (0.0–1.0) */
  form_a: number;
  /** Player B's win rate in last 5 matches (0.0–1.0) */
  form_b: number;
  /** Days since Player A's last match (higher = potentially rusty) */
  fatigue_a: number;
  /** Days since Player B's last match (higher = potentially rusty) */
  fatigue_b: number;
}

export interface IMatch {
  _id: string;
  date: Date;
  tournament: string;
  round: string;
  player_a_id: string;
  player_b_id: string;
  winner_id: string;
  score_string: string;
  tournament_tier: number;
  features: IMatchFeatures;
}

// ─── Sub-Schema: Match Features ──────────────────────────────────────────────

type MatchDocument = IMatch & Document;

const MatchFeaturesSchema = new Schema(
  {
    elo_a: { type: Number, default: 0 },
    elo_b: { type: Number, default: 0 },
    elo_diff: { type: Number, default: 0 },
    h2h_win_rate: {
      type: Number,
      default: 0.5,
      min: [0, "H2H rate cannot be below 0"],
      max: [1, "H2H rate cannot exceed 1"],
    },
    form_a: {
      type: Number,
      default: 0.5,
      min: [0, "Form cannot be below 0"],
      max: [1, "Form cannot exceed 1"],
    },
    form_b: {
      type: Number,
      default: 0.5,
      min: [0, "Form cannot be below 0"],
      max: [1, "Form cannot exceed 1"],
    },
    fatigue_a: { type: Number, default: 0, min: 0 },
    fatigue_b: { type: Number, default: 0, min: 0 },
  },
  { _id: false } // No separate _id for embedded sub-doc
);

// ─── Main Schema ─────────────────────────────────────────────────────────────

const MatchSchema = new Schema(
  {
    _id: {
      type: String,
      required: [true, "Match ID is required"],
    },
    date: {
      type: Date,
      required: [true, "Match date is required"],
      index: true,
    },
    tournament: {
      type: String,
      required: [true, "Tournament name is required"],
      trim: true,
    },
    round: {
      type: String,
      trim: true,
      default: "",
    },
    player_a_id: {
      type: String,
      ref: "Player",
      required: [true, "Player A ID is required"],
      index: true,
    },
    player_b_id: {
      type: String,
      ref: "Player",
      required: [true, "Player B ID is required"],
      index: true,
    },
    winner_id: {
      type: String,
      ref: "Player",
      required: [true, "Winner ID is required"],
      index: true,
    },
    score_string: {
      type: String,
      trim: true,
      default: "",
    },
    tournament_tier: {
      type: Number,
      required: true,
      min: [1, "Tournament tier must be between 1 and 5"],
      max: [5, "Tournament tier must be between 1 and 5"],
      default: 5,
    },
    features: {
      type: MatchFeaturesSchema,
      default: () => ({}),
    },
  },
  {
    _id: false, // We control _id ourselves
    timestamps: true,
    toJSON: { virtuals: true },
    toObject: { virtuals: true },
  }
);

// ─── Indexes ─────────────────────────────────────────────────────────────────

// Compound index: efficiently query all matches between two specific players
MatchSchema.index({ player_a_id: 1, player_b_id: 1 });

// Compound index: efficiently query matches by date range for a player
MatchSchema.index({ player_a_id: 1, date: -1 });
MatchSchema.index({ player_b_id: 1, date: -1 });

// Index for chronological feature engineering
MatchSchema.index({ date: 1, _id: 1 });

// Tournament-based queries
MatchSchema.index({ tournament: 1, date: -1 });

// ─── Virtuals ────────────────────────────────────────────────────────────────

/** Computed field: did player_a win? (used as ML target variable) */
MatchSchema.virtual("player_a_won").get(function (this: MatchDocument) {
  return this.winner_id === this.player_a_id;
});

/** Populate player_a details */
MatchSchema.virtual("player_a", {
  ref: "Player",
  localField: "player_a_id",
  foreignField: "_id",
  justOne: true,
});

/** Populate player_b details */
MatchSchema.virtual("player_b", {
  ref: "Player",
  localField: "player_b_id",
  foreignField: "_id",
  justOne: true,
});

/** Populate winner details */
MatchSchema.virtual("winner", {
  ref: "Player",
  localField: "winner_id",
  foreignField: "_id",
  justOne: true,
});

// ─── Instance Methods ────────────────────────────────────────────────────────

/**
 * Parse score_string into structured game scores.
 * e.g., "21-19, 21-15" → [{ winner: 21, loser: 19 }, { winner: 21, loser: 15 }]
 */
MatchSchema.methods.parseScore = function () {
  if (!this.score_string) return [];

  return this.score_string.split(",").map((game: string) => {
    const parts = game.trim().split("-").map(Number);
    if (parts.length !== 2 || isNaN(parts[0]) || isNaN(parts[1])) {
      return null;
    }
    return {
      score_a: parts[0],
      score_b: parts[1],
    };
  }).filter(Boolean);
};

// ─── Static Methods ─────────────────────────────────────────────────────────

/**
 * Find all matches involving a specific player, sorted by date descending.
 */
MatchSchema.statics.findByPlayer = function (playerId: string, limit = 50) {
  return this.find({
    $or: [{ player_a_id: playerId }, { player_b_id: playerId }],
  })
    .sort({ date: -1 })
    .limit(limit);
};

/**
 * Find head-to-head matches between two players.
 */
MatchSchema.statics.findH2H = function (
  playerIdA: string,
  playerIdB: string
) {
  return this.find({
    $or: [
      { player_a_id: playerIdA, player_b_id: playerIdB },
      { player_a_id: playerIdB, player_b_id: playerIdA },
    ],
  }).sort({ date: -1 });
};

/**
 * Get all matches sorted chronologically (for feature engineering).
 */
MatchSchema.statics.findChronological = function () {
  return this.find({}).sort({ date: 1, _id: 1 });
};

// ─── Model Export ────────────────────────────────────────────────────────────

const Match = mongoose.model<MatchDocument>("Match", MatchSchema);

export default Match;
