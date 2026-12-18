"""Configuration stored in system_settings (JSON), layered over code defaults."""
import copy
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import SystemSetting

RULES_FILE = Path(__file__).resolve().parent.parent / "rules" / "default_rules.json"

DEFAULTS = {
    "rules": json.loads(RULES_FILE.read_text()),
    "restock": {"lookback_days": 30, "safety_z": 1.65, "cover_days": 30, "default_lead_time_days": 7,
                "min_history_days": 14, "count_pending_approval": True},
    "supplier_score_weights": {"punctuality": 0.30, "price": 0.20, "accuracy": 0.20, "quality": 0.15, "reliability": 0.15},
    "ptis_weights": {"expiry": 0.25, "availability": 0.25, "turnover": 0.20, "supplier": 0.15, "accuracy": 0.15},
    "ptis_params": {"target_annual_turnover": 8.0, "accuracy_penalty_factor": 10.0,
                    "expiry_class_weights": {"expired": 1.0, "critical": 0.6, "warning": 0.3, "upcoming": 0.1}},
    "sales": {"max_discount_percent": 10.0},
    "expiry_risk": {"risk_classes": ["critical", "warning"]},
    "forecast": {"min_days": 28, "min_sale_days": 8, "horizon_days": 30},
    "pharmacy": {"name": "PharmaTrack Pharmacy", "address": "", "gstin": "", "demo_data": False},
}


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def get_setting(db: Session, key: str) -> dict:
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == key))
    stored = json.loads(row.value) if row else {}
    return deep_merge(DEFAULTS.get(key, {}), stored)


def set_setting(db: Session, key: str, value: dict) -> dict:
    if key not in DEFAULTS:
        raise KeyError(key)
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == key))
    merged = deep_merge(DEFAULTS[key], value)
    if row:
        row.value = json.dumps(merged)
    else:
        db.add(SystemSetting(key=key, value=json.dumps(merged)))
    db.flush()
    return merged


def get_rules(db: Session) -> dict:
    return get_setting(db, "rules")


def expiry_thresholds(db: Session) -> dict:
    return get_rules(db)["expiry_rules"]
