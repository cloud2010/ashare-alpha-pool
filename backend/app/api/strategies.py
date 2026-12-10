from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import STRATEGY_CATALOG
from app.db import get_db
from app.services.config_service import get_all_configs, save_config

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


@router.get("")
def read_strategies(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return get_all_configs(db)


@router.get("/catalog")
def read_strategy_catalog(db: Session = Depends(get_db)) -> Dict[str, Any]:
    configs = get_all_configs(db)
    items: List[Dict[str, Any]] = []
    for entry in STRATEGY_CATALOG:
        section = "short_term_params" if entry["engine"] == "short_term" else "swing_params"
        enabled = bool(configs.get(section, {}).get(entry["toggle_key"], True))
        items.append({**entry, "enabled": enabled})
    return {"total": len(items), "items": items}


@router.put("/{key}")
def update_strategy_config(
    key: str,
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    try:
        updated = save_config(db, key, payload)
        return {"key": key, "config": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
