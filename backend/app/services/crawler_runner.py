
from typing import Dict, Any

from sqlalchemy.orm import Session

from app.models.crawler_preference import CrawlerPreference
from app.services.job_crawler import fetch_remote_jobs
from app.services.job_matcher import rank_jobs
from app.services.job_storage import save_crawler_jobs


MINIMUM_MATCH_SCORE = 50


def run_crawler_for_user(
    db: Session,
    user_id: int,
) -> Dict[str, Any]:
    """
    Busca, classifica e salva vagas para um usuario.
    Pode ser executado sem uma requisicao HTTP.
    """

    preferences = (
        db.query(CrawlerPreference)
        .filter(CrawlerPreference.user_id == user_id)
        .first()
    )

    if preferences is None:
        return {
            "status": "skipped",
            "reason": "Preferencias nao configuradas.",
        }

    if not preferences.enabled:
        return {
            "status": "skipped",
            "reason": "Crawler desativado.",
        }

    # Buscar vagas reais
    jobs = fetch_remote_jobs(
        category=None,
        limit=preferences.max_results,
    )

    # Classificar por compatibilidade
    ranked_jobs = rank_jobs(
        jobs=jobs,
        preferences=preferences,
    )

    # Salvar apenas vagas com score >= 50
    eligible_jobs = [
        job
        for job in ranked_jobs
        if job.get("match_score", 0) >= MINIMUM_MATCH_SCORE
    ]

    # Salvar no banco, ignorando duplicadas
    result = save_crawler_jobs(
        db=db,
        user_id=user_id,
        jobs=eligible_jobs,
        source="Remotive",
    )

    return {
        "status": "success",
        "user_id": user_id,
        "source": "Remotive",
        "minimum_score": MINIMUM_MATCH_SCORE,
        "total_found": len(ranked_jobs),
        "filtered_out": len(ranked_jobs) - len(eligible_jobs),
        **result,
    }
