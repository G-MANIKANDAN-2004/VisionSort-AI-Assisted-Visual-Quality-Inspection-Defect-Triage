from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session
from ..auth import current_user
from ..database import get_db
from ..models import Inspection, Prediction, User

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/summary")
def summary(db: Session = Depends(get_db), _: User = Depends(current_user)):
    total = db.query(func.count(Inspection.id)).scalar() or 0
    by_verdict = dict(db.query(Inspection.verdict, func.count()).group_by(Inspection.verdict).all())
    by_label = dict(db.query(Prediction.label, func.count()).group_by(Prediction.label).all())
    passed = by_verdict.get("PASS", 0)
    return {"total": total, "by_verdict": by_verdict, "defects_by_label": by_label,
            "pass_rate": round(passed / total * 100, 1) if total else None}
