
import logging
from datetime import datetime, timezone

from app.db.database import SessionLocal

# Registrar os modelos antes de executar consultas
from app.models.user import User
from app.models.job import Job
from app.models.crawler_preference import CrawlerPreference

from app.services.crawler_runner import run_crawler_for_user


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger("jack.crawler")


def main():
    logger.info("Iniciando busca automatica de vagas do Jack")

    db = SessionLocal()

    try:
        user_ids = [
            user_id
            for (user_id,) in (
                db.query(CrawlerPreference.user_id)
                .filter(CrawlerPreference.enabled.is_(True))
                .distinct()
                .all()
            )
        ]

        logger.info("Usuarios ativos encontrados: %s", len(user_ids))

        for user_id in user_ids:
            try:
                result = run_crawler_for_user(
                    db=db,
                    user_id=user_id,
                )

                logger.info(
                    "Usuario %s | Resultado: %s",
                    user_id,
                    result,
                )

            except Exception:
                db.rollback()
                logger.exception(
                    "Erro ao processar usuario %s",
                    user_id,
                )

        logger.info("Busca automatica finalizada")

    finally:
        db.close()


if __name__ == "__main__":
    main()
