import json
from typing import Any, Dict
from sqlalchemy.orm import Session

from app.config import (
    DEFAULT_GLOBAL_FILTERS,
    DEFAULT_SHORT_TERM_PARAMS,
    DEFAULT_SWING_PARAMS,
)
from app.models import StrategyConfig

DEFAULTS_MAP: Dict[str, Dict[str, Any]] = {
    "global_filters": DEFAULT_GLOBAL_FILTERS,
    "short_term_params": DEFAULT_SHORT_TERM_PARAMS,
    "swing_params": DEFAULT_SWING_PARAMS,
}


def get_config(db: Session, key: str) -> Dict[str, Any]:
    base = dict(DEFAULTS_MAP.get(key, {}))
    row = db.get(StrategyConfig, key)
    if row and row.value_json:
        try:
            saved = json.loads(row.value_json)
            if isinstance(saved, dict):
                base.update(saved)
        except json.JSONDecodeError:
            pass
    return base


def get_all_configs(db: Session) -> Dict[str, Dict[str, Any]]:
    return {k: get_config(db, k) for k in DEFAULTS_MAP}


def save_config(db: Session, key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    if key not in DEFAULTS_MAP:
        raise ValueError(f"Unknown config key: {key}")
    merged = get_config(db, key)
    merged.update(payload)
    row = db.get(StrategyConfig, key)
    if not row:
        row = StrategyConfig(key=key, value_json=json.dumps(merged, ensure_ascii=False))
        db.add(row)
    else:
        row.value_json = json.dumps(merged, ensure_ascii=False)
    db.commit()
    return merged
