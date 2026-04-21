"""
ML Prediction Model
====================
Loads the trained model and provides prediction functionality.
Used by the FastAPI app to serve predictions.
"""

import os
import json
import logging
from typing import Optional

import joblib
import numpy as np
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

MODEL_DIR = os.getenv("MODEL_DIR", "./models")


class MatchPredictor:
    """
    Loads a trained scikit-learn pipeline and provides match outcome predictions.
    The pipeline includes StandardScaler + Classifier, so raw feature values
    can be passed directly.
    """

    def __init__(self):
        self.pipeline = None
        self.metadata: dict = {}
        self.feature_names: list[str] = []
        self._load_model()

    def _load_model(self):
        """Load the saved model and metadata."""
        model_path = os.path.join(MODEL_DIR, "best_model.joblib")
        metadata_path = os.path.join(MODEL_DIR, "model_metadata.json")

        if not os.path.exists(model_path):
            logger.warning(
                f"No trained model found at {model_path}. "
                "Run train.py first. Predictions will return defaults."
            )
            return

        self.pipeline = joblib.load(model_path)
        logger.info(f"Model loaded from {model_path}")

        if os.path.exists(metadata_path):
            with open(metadata_path) as f:
                self.metadata = json.load(f)
            self.feature_names = self.metadata.get("features", [])
            logger.info(
                f"Model: {self.metadata.get('model_name', 'unknown')} | "
                f"Features: {self.feature_names}"
            )

    @property
    def is_loaded(self) -> bool:
        return self.pipeline is not None

    def predict(
        self,
        elo_diff: float,
        h2h_win_rate: float,
        form_a: float,
        form_b: float,
        fatigue_a: float = 7.0,
        fatigue_b: float = 7.0,
    ) -> dict:
        """
        Predict match outcome probabilities.

        Args:
            elo_diff:     Elo rating difference (player_a - player_b)
            h2h_win_rate: Player A's historical win rate vs Player B (0.0–1.0)
            form_a:       Player A's win rate in last 5 matches (0.0–1.0)
            form_b:       Player B's win rate in last 5 matches (0.0–1.0)
            fatigue_a:    Days since Player A's last match
            fatigue_b:    Days since Player B's last match

        Returns:
            Dict with win_probability_a, win_probability_b, predicted_winner,
            confidence, and model metadata.
        """
        if not self.is_loaded:
            # Fallback: simple Elo-based probability
            expected = 1.0 / (1.0 + 10.0 ** (-elo_diff / 400.0))
            return {
                "win_probability_a": round(expected * 100, 2),
                "win_probability_b": round((1 - expected) * 100, 2),
                "predicted_winner": "A" if expected > 0.5 else "B",
                "confidence": round(abs(expected - 0.5) * 200, 2),
                "model": "elo_fallback",
                "warning": "No trained model available. Using Elo-only estimate.",
            }

        # Build feature vector in the correct order
        features = np.array([[elo_diff, h2h_win_rate, form_a, form_b, fatigue_a, fatigue_b]])

        # Get probability predictions
        probabilities = self.pipeline.predict_proba(features)[0]
        prediction = self.pipeline.predict(features)[0]

        # probabilities[0] = P(player_b_wins), probabilities[1] = P(player_a_wins)
        prob_a = float(probabilities[1])
        prob_b = float(probabilities[0])

        return {
            "win_probability_a": round(prob_a * 100, 2),
            "win_probability_b": round(prob_b * 100, 2),
            "predicted_winner": "A" if prediction == 1 else "B",
            "confidence": round(abs(prob_a - 0.5) * 200, 2),
            "model": self.metadata.get("model_name", "unknown"),
            "features_used": {
                "elo_diff": elo_diff,
                "h2h_win_rate": h2h_win_rate,
                "form_a": form_a,
                "form_b": form_b,
                "fatigue_a": fatigue_a,
                "fatigue_b": fatigue_b,
            },
        }


# Singleton instance for the FastAPI app
_predictor: Optional[MatchPredictor] = None


def get_predictor() -> MatchPredictor:
    """Get or create the singleton predictor instance."""
    global _predictor
    if _predictor is None:
        _predictor = MatchPredictor()
    return _predictor
