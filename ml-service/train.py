"""
ML Model Training Pipeline
============================
Trains and evaluates three classification models for predicting badminton
match outcomes:
  1. Decision Tree Classifier
  2. Random Forest Classifier
  3. Support Vector Machine (SVM)

The pipeline:
  1. Loads feature-engineered match data from MongoDB
  2. Prepares features (elo_diff, h2h_win_rate, form_a, form_b, fatigue_a, fatigue_b)
  3. Trains all three models with cross-validation
  4. Evaluates accuracy, precision, recall, F1-score, ROC-AUC
  5. Selects the best model and saves it for serving via FastAPI

Usage:
    python train.py                    # Train and save best model
    python train.py --compare          # Show detailed model comparison
    python train.py --from-csv features.csv  # Train from CSV instead of MongoDB
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from dotenv import load_dotenv
from pymongo import MongoClient
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import (
    GridSearchCV,
    StratifiedKFold,
    cross_val_score,
    train_test_split,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from sklearn.tree import DecisionTreeClassifier

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# ─── Constants ────────────────────────────────────────────────────────────────

FEATURE_COLUMNS = [
    "elo_diff",
    "h2h_win_rate",
    "form_a",
    "form_b",
    "fatigue_a",
    "fatigue_b",
]

TARGET_COLUMN = "player_a_won"

MODEL_DIR = os.getenv("MODEL_DIR", "./models")
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/thomas_cup_predictor")
DB_NAME = "thomas_cup_predictor"

RANDOM_STATE = 42


# ─── Data Loading ─────────────────────────────────────────────────────────────

def load_data_from_mongodb() -> pd.DataFrame:
    """Load feature-engineered match data from MongoDB."""
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]
    matches = list(db["matches"].find(
        {"features.elo_a": {"$exists": True, "$ne": 0}},
        {
            "player_a_id": 1,
            "player_b_id": 1,
            "winner_id": 1,
            "features": 1,
            "date": 1,
        },
    ))
    client.close()

    if not matches:
        raise ValueError(
            "No feature-engineered matches found in MongoDB. "
            "Run feature_engineering.py first."
        )

    records = []
    for m in matches:
        f = m.get("features", {})
        if not f or f.get("elo_a", 0) == 0:
            continue
        records.append({
            "elo_diff": f.get("elo_diff", 0),
            "h2h_win_rate": f.get("h2h_win_rate", 0.5),
            "form_a": f.get("form_a", 0.5),
            "form_b": f.get("form_b", 0.5),
            "fatigue_a": f.get("fatigue_a", 30),
            "fatigue_b": f.get("fatigue_b", 30),
            "player_a_won": 1 if m["winner_id"] == m["player_a_id"] else 0,
        })

    df = pd.DataFrame(records)
    logger.info(f"Loaded {len(df)} matches from MongoDB")
    return df


def load_data_from_csv(filepath: str) -> pd.DataFrame:
    """Load feature data from a CSV file."""
    df = pd.read_csv(filepath)
    required_cols = FEATURE_COLUMNS + [TARGET_COLUMN]
    missing = [c for c in required_cols if c not in df.columns]
    if missing:
        raise ValueError(f"CSV missing required columns: {missing}")
    logger.info(f"Loaded {len(df)} matches from {filepath}")
    return df


# ─── Model Definitions ───────────────────────────────────────────────────────

def get_model_configs() -> dict:
    """
    Define model pipelines with hyperparameter grids for GridSearchCV.
    Each model is wrapped in a Pipeline with StandardScaler for consistency.
    """
    return {
        "DecisionTree": {
            "pipeline": Pipeline([
                ("scaler", StandardScaler()),
                ("clf", DecisionTreeClassifier(random_state=RANDOM_STATE)),
            ]),
            "param_grid": {
                "clf__max_depth": [3, 5, 7, 10, None],
                "clf__min_samples_split": [2, 5, 10],
                "clf__min_samples_leaf": [1, 2, 4],
                "clf__criterion": ["gini", "entropy"],
            },
        },
        "RandomForest": {
            "pipeline": Pipeline([
                ("scaler", StandardScaler()),
                ("clf", RandomForestClassifier(random_state=RANDOM_STATE)),
            ]),
            "param_grid": {
                "clf__n_estimators": [50, 100, 200],
                "clf__max_depth": [5, 10, 15, None],
                "clf__min_samples_split": [2, 5],
                "clf__min_samples_leaf": [1, 2],
                "clf__max_features": ["sqrt", "log2"],
            },
        },
        "SVM": {
            "pipeline": Pipeline([
                ("scaler", StandardScaler()),
                ("clf", SVC(
                    probability=True,
                    random_state=RANDOM_STATE,
                )),
            ]),
            "param_grid": {
                "clf__C": [0.1, 1.0, 10.0],
                "clf__kernel": ["rbf", "linear"],
                "clf__gamma": ["scale", "auto"],
            },
        },
    }


# ─── Training Pipeline ───────────────────────────────────────────────────────

def train_and_evaluate(df: pd.DataFrame, compare: bool = False) -> dict:
    """
    Train all models, evaluate, select the best.

    Returns:
        Dict with best model name, pipeline, and metrics.
    """
    X = df[FEATURE_COLUMNS].values
    y = df[TARGET_COLUMN].values

    logger.info(f"Dataset: {len(df)} samples, {len(FEATURE_COLUMNS)} features")
    logger.info(f"Target distribution: {dict(zip(*np.unique(y, return_counts=True)))}")

    # Train/test split (80/20, stratified)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=RANDOM_STATE, stratify=y
    )
    logger.info(f"Train: {len(X_train)} samples, Test: {len(X_test)} samples")

    model_configs = get_model_configs()
    results = {}
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=RANDOM_STATE)

    for name, config in model_configs.items():
        logger.info(f"\n{'─'*50}")
        logger.info(f"Training: {name}")
        logger.info(f"{'─'*50}")

        # GridSearchCV for hyperparameter tuning
        grid_search = GridSearchCV(
            config["pipeline"],
            config["param_grid"],
            cv=cv,
            scoring="accuracy",
            n_jobs=-1,
            verbose=0,
            refit=True,
        )
        grid_search.fit(X_train, y_train)

        best_pipeline = grid_search.best_estimator_
        y_pred = best_pipeline.predict(X_test)
        y_proba = best_pipeline.predict_proba(X_test)[:, 1]

        # Metrics
        accuracy = accuracy_score(y_test, y_pred)
        precision = precision_score(y_test, y_pred, zero_division=0)
        recall = recall_score(y_test, y_pred, zero_division=0)
        f1 = f1_score(y_test, y_pred, zero_division=0)
        roc_auc = roc_auc_score(y_test, y_proba)

        # Cross-validation score
        cv_scores = cross_val_score(
            best_pipeline, X, y, cv=cv, scoring="accuracy"
        )

        results[name] = {
            "pipeline": best_pipeline,
            "best_params": grid_search.best_params_,
            "accuracy": accuracy,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "roc_auc": roc_auc,
            "cv_mean": cv_scores.mean(),
            "cv_std": cv_scores.std(),
            "confusion_matrix": confusion_matrix(y_test, y_pred).tolist(),
        }

        logger.info(f"  Best params: {grid_search.best_params_}")
        logger.info(f"  Accuracy:  {accuracy:.4f}")
        logger.info(f"  Precision: {precision:.4f}")
        logger.info(f"  Recall:    {recall:.4f}")
        logger.info(f"  F1-Score:  {f1:.4f}")
        logger.info(f"  ROC-AUC:   {roc_auc:.4f}")
        logger.info(f"  CV Mean:   {cv_scores.mean():.4f} ± {cv_scores.std():.4f}")

        if compare:
            print(f"\n  Classification Report ({name}):")
            print(classification_report(y_test, y_pred, target_names=["B wins", "A wins"]))

    # Select best model by ROC-AUC
    best_name = max(results, key=lambda k: results[k]["roc_auc"])
    logger.info(f"\n{'═'*50}")
    logger.info(f"BEST MODEL: {best_name} (ROC-AUC: {results[best_name]['roc_auc']:.4f})")
    logger.info(f"{'═'*50}")

    return {
        "best_model_name": best_name,
        "best_pipeline": results[best_name]["pipeline"],
        "all_results": results,
    }


# ─── Model Saving ────────────────────────────────────────────────────────────

def save_model(pipeline, model_name: str, metrics: dict):
    """Save the trained model and its metadata."""
    os.makedirs(MODEL_DIR, exist_ok=True)

    # Save the pipeline (includes scaler + model)
    model_path = os.path.join(MODEL_DIR, "best_model.joblib")
    joblib.dump(pipeline, model_path)
    logger.info(f"Model saved to: {model_path}")

    # Save metadata
    metadata = {
        "model_name": model_name,
        "trained_at": datetime.now().isoformat(),
        "features": FEATURE_COLUMNS,
        "metrics": {
            k: v
            for k, v in metrics.items()
            if k != "pipeline"
        },
    }
    metadata_path = os.path.join(MODEL_DIR, "model_metadata.json")
    with open(metadata_path, "w") as f:
        json.dump(metadata, f, indent=2, default=str)
    logger.info(f"Metadata saved to: {metadata_path}")


# ─── Comparison Report ────────────────────────────────────────────────────────

def print_comparison(results: dict):
    """Print a formatted comparison table of all models."""
    print("\n" + "═" * 80)
    print("MODEL COMPARISON")
    print("═" * 80)
    print(
        f"{'Model':<18} {'Accuracy':>10} {'Precision':>10} {'Recall':>10} "
        f"{'F1':>10} {'ROC-AUC':>10} {'CV ± Std':>14}"
    )
    print("─" * 80)
    for name, m in results.items():
        print(
            f"{name:<18} {m['accuracy']:>10.4f} {m['precision']:>10.4f} "
            f"{m['recall']:>10.4f} {m['f1']:>10.4f} {m['roc_auc']:>10.4f} "
            f"{m['cv_mean']:>7.4f}±{m['cv_std']:.4f}"
        )
    print("═" * 80)

    best = max(results, key=lambda k: results[k]["roc_auc"])
    print(f"\n  ★ Winner: {best} (ROC-AUC: {results[best]['roc_auc']:.4f})")
    print(f"  Best hyperparameters: {results[best]['best_params']}")
    print()


# ─── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ML Training Pipeline for Thomas Cup Match Predictor"
    )
    parser.add_argument(
        "--from-csv",
        type=str,
        metavar="FILE",
        help="Load data from CSV instead of MongoDB",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Show detailed model comparison report",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # Load data
    if args.from_csv:
        df = load_data_from_csv(args.from_csv)
    else:
        df = load_data_from_mongodb()

    # Train and evaluate
    result = train_and_evaluate(df, compare=args.compare)

    # Print comparison
    print_comparison(result["all_results"])

    # Save best model
    best_name = result["best_model_name"]
    best_metrics = result["all_results"][best_name]
    save_model(result["best_pipeline"], best_name, best_metrics)

    logger.info("Training pipeline complete!")


if __name__ == "__main__":
    main()
