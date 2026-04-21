/**
 * Player Mongoose Schema
 * =======================
 * Represents a BWF-ranked badminton player (singles or doubles pair).
 *
 * Fields:
 *   _id         — BWF Player ID (string, not ObjectId, to match scraped data)
 *   name        — Full player name (or "PlayerA / PlayerB" for doubles)
 *   country     — 3-letter IOC country code (e.g., "INA", "DEN", "JPN")
 *   current_elo — Dynamic Elo rating, updated by feature_engineering.py
 *   category    — "MS" (Men's Singles) or "MD" (Men's Doubles)
 *   rank        — Latest BWF World Ranking position
 *   profile_url — Full URL to the player's BWF profile page
 */

import mongoose, { Schema, Document } from "mongoose";

// ─── TypeScript Interface ────────────────────────────────────────────────────

export interface IPlayer {
  _id: string;
  name: string;
  country: string;
  current_elo: number;
  category: "MS" | "MD";
  rank?: number;
  profile_url?: string;
}

// ─── Schema Definition ──────────────────────────────────────────────────────

// Use IPlayer & Document to combine our fields with Mongoose Document methods
type PlayerDocument = IPlayer & Document;

const PlayerSchema = new Schema(
  {
    _id: {
      type: String,
      required: [true, "Player ID (BWF ID) is required"],
    },
    name: {
      type: String,
      required: [true, "Player name is required"],
      trim: true,
      index: true,
    },
    country: {
      type: String,
      required: [true, "Country code is required"],
      uppercase: true,
      trim: true,
      minlength: [2, "Country code must be at least 2 characters"],
      maxlength: [3, "Country code must be at most 3 characters"],
      index: true,
    },
    current_elo: {
      type: Number,
      default: 1500,
      min: [0, "Elo rating cannot be negative"],
    },
    category: {
      type: String,
      required: [true, "Category is required"],
      enum: {
        values: ["MS", "MD"],
        message: "Category must be MS (Men's Singles) or MD (Men's Doubles)",
      },
      index: true,
    },
    rank: {
      type: Number,
      min: [1, "Rank must be at least 1"],
    },
    profile_url: {
      type: String,
      trim: true,
    },
  },
  {
    _id: false, // We control _id ourselves (BWF Player ID)
    timestamps: true, // Adds createdAt and updatedAt
    toJSON: { virtuals: true },
    toObject: { virtuals: true },
  }
);

// ─── Indexes ─────────────────────────────────────────────────────────────────

// Compound index for ranking queries within a category
PlayerSchema.index({ category: 1, rank: 1 });

// Text index for search functionality
PlayerSchema.index({ name: "text" });

// ─── Virtual: matches (populated via Match collection) ──────────────────────

PlayerSchema.virtual("matches_as_a", {
  ref: "Match",
  localField: "_id",
  foreignField: "player_a_id",
});

PlayerSchema.virtual("matches_as_b", {
  ref: "Match",
  localField: "_id",
  foreignField: "player_b_id",
});

// ─── Static Methods ─────────────────────────────────────────────────────────

PlayerSchema.statics.findByCategory = function (category: "MS" | "MD") {
  return this.find({ category }).sort({ rank: 1 });
};

PlayerSchema.statics.searchByName = function (query: string) {
  return this.find({ $text: { $search: query } }).limit(20);
};

// ─── Model Export ────────────────────────────────────────────────────────────

const Player = mongoose.model<PlayerDocument>("Player", PlayerSchema);

export default Player;
