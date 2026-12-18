
import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.database import get_db
from app.models.application import Application
from app.models.job import Job
from app.models.user import User
from app.schemas.application import (
    ApplicationCreate,
    ApplicationUpdate,
    ApplicationResponse,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/applications",
    tags=["Applications"],
)

DUPLICATE_APPLICATION_MESSAGE = (
    "Você já registrou uma candidatura para esta vaga. "
    "A candidatura existente foi mantida."
)


def _find_application(db: Session, user_id: int, job_id: int, lock: bool = False):
    query = db.query(Application).filter(
        Application.job_id == job_id,
        Application.user_id == user_id,
    )
    if lock:
        # Leitura com bloqueio: no InnoDB (REPEATABLE READ) lê a versão mais
        # recente confirmada, e não o snapshot criado pela primeira leitura da
        # transação (o SELECT de users feito pela autenticação).
        query = query.with_for_update()
    return query.first()


# Lista as candidaturas do usuário autenticado
@router.get("", response_model=List[ApplicationResponse])
def list_applications(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return (
        db.query(Application)
        .filter(Application.user_id == current_user.id)
        .order_by(
            Application.created_at.desc(),
            Application.id.desc(),
        )
        .all()
    )


# Cadastra uma candidatura vinculada a uma vaga
@router.post(
    "",
    response_model=ApplicationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_application(
    data: ApplicationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # FOR UPDATE na vaga: no MySQL (InnoDB) trava a linha até o commit, e
    # requisições simultâneas para a mesma vaga entram em fila. A verificação
    # de duplicidade abaixo TAMBÉM precisa ser leitura com bloqueio: em
    # REPEATABLE READ uma leitura comum usaria o snapshot tirado antes da
    # espera e não veria a candidatura recém-confirmada pela outra requisição.
    # O SQLite ignora a cláusula. A garantia definitiva é
    # UNIQUE(user_id, job_id) — migration pendente.
    job = (
        db.query(Job)
        .filter(
            Job.id == data.job_id,
            Job.user_id == current_user.id,
        )
        .with_for_update()
        .first()
    )

    if job is None:
        raise HTTPException(
            status_code=404,
            detail="Vaga não encontrada",
        )

    if _find_application(db, current_user.id, data.job_id, lock=True) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=DUPLICATE_APPLICATION_MESSAGE,
        )

    application = Application(
        user_id=current_user.id,
        job_id=data.job_id,
        stage=data.stage,
    )

    db.add(application)
    try:
        db.commit()
    except IntegrityError:
        # Corrida (ou constraint futura): não expõe a mensagem do banco.
        db.rollback()
        logger.warning(
            "Candidatura recusada pelo banco (usuário %s, vaga %s)",
            current_user.id,
            data.job_id,
        )
        if _find_application(db, current_user.id, data.job_id) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=DUPLICATE_APPLICATION_MESSAGE,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Não foi possível registrar a candidatura: a vaga foi "
                "alterada ou removida. Atualize a página e tente novamente."
            ),
        )
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Erro inesperado ao registrar candidatura")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Não foi possível registrar a candidatura. Tente novamente.",
        )

    db.refresh(application)

    return application


# Consulta uma candidatura específica
@router.get(
    "/{application_id}",
    response_model=ApplicationResponse,
)
def get_application(
    application_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    application = (
        db.query(Application)
        .filter(
            Application.id == application_id,
            Application.user_id == current_user.id,
        )
        .first()
    )

    if application is None:
        raise HTTPException(
            status_code=404,
            detail="Candidatura não encontrada",
        )

    return application


# Atualiza a etapa de uma candidatura
@router.put(
    "/{application_id}",
    response_model=ApplicationResponse,
)
def update_application(
    application_id: int,
    data: ApplicationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    application = (
        db.query(Application)
        .filter(
            Application.id == application_id,
            Application.user_id == current_user.id,
        )
        .first()
    )

    if application is None:
        raise HTTPException(
            status_code=404,
            detail="Candidatura não encontrada",
        )

    updates = data.model_dump(exclude_unset=True)

    if "stage" in updates:
        if updates["stage"] is None:
            raise HTTPException(
                status_code=422,
                detail="A etapa não pode ser nula",
            )

        application.stage = updates["stage"]

    db.commit()
    db.refresh(application)

    return application


# Exclui uma candidatura
@router.delete(
    "/{application_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_application(
    application_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    application = (
        db.query(Application)
        .filter(
            Application.id == application_id,
            Application.user_id == current_user.id,
        )
        .first()
    )

    if application is None:
        raise HTTPException(
            status_code=404,
            detail="Candidatura não encontrada",
        )

    db.delete(application)
    db.commit()

    return None
