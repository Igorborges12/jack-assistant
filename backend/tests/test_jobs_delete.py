from unittest.mock import patch

import pytest

from sqlalchemy.exc import IntegrityError, OperationalError

from app.models.application import Application
from app.models.job import Job
from tests.conftest import auth_header, make_application, make_job, make_user

FORBIDDEN_IN_ERRORS = (
    "foreign key",
    "constraint",
    "integrityerror",
    "sqlalchemy",
    "pymysql",
    "sqlite",
    "mysql",
    "applications_ibfk",
    "traceback",
)


def assert_safe(response):
    body = response.text.lower()
    for word in FORBIDDEN_IN_ERRORS:
        assert word not in body, f"resposta expõe '{word}': {response.text}"


def test_delete_job_with_application_returns_409(client, db):
    user = make_user(db)
    job = make_job(db, user)
    make_application(db, user, job)

    r = client.delete(f"/api/jobs/{job.id}", headers=auth_header(user))

    assert r.status_code == 409
    assert "candidaturas associadas" in r.json()["detail"]
    assert_safe(r)


def test_job_and_application_preserved_after_409(client, db):
    user = make_user(db)
    job = make_job(db, user, title="Engenharia de Dados")
    application = make_application(db, user, job, stage="interview")

    r = client.delete(f"/api/jobs/{job.id}", headers=auth_header(user))
    assert r.status_code == 409

    db.expire_all()
    kept_job = db.get(Job, job.id)
    kept_app = db.get(Application, application.id)
    assert kept_job is not None and kept_job.title == "Engenharia de Dados"
    assert kept_app is not None
    assert kept_app.job_id == job.id and kept_app.stage == "interview"

    # A vaga continua listada para o usuário
    listed = client.get("/api/jobs", headers=auth_header(user)).json()
    assert [j["id"] for j in listed] == [job.id]


def test_delete_job_without_applications_returns_204(client, db):
    user = make_user(db)
    job_id = make_job(db, user).id

    r = client.delete(f"/api/jobs/{job_id}", headers=auth_header(user))

    assert r.status_code == 204
    assert r.content == b""
    db.expire_all()
    assert db.get(Job, job_id) is None


def test_delete_only_target_job(client, db):
    user = make_user(db)
    keep = make_job(db, user, title="Fica")
    gone = make_job(db, user, title="Sai")

    assert client.delete(f"/api/jobs/{gone.id}", headers=auth_header(user)).status_code == 204
    db.expire_all()
    assert db.get(Job, keep.id) is not None


def test_delete_job_of_other_user_returns_404(client, db):
    owner = make_user(db, email="owner@example.com")
    other = make_user(db, email="other@example.com")
    job = make_job(db, owner)

    r = client.delete(f"/api/jobs/{job.id}", headers=auth_header(other))

    assert r.status_code == 404
    db.expire_all()
    assert db.get(Job, job.id) is not None


def test_delete_missing_job_returns_404(client, db):
    user = make_user(db)
    r = client.delete("/api/jobs/9999", headers=auth_header(user))
    assert r.status_code == 404


@pytest.mark.parametrize("headers", [
    {},                                              # sem token
    {"Authorization": "Bearer token-invalido"},      # token inválido
    {"Authorization": "Basic dXNlcjpzZW5oYQ=="},     # esquema errado
])
def test_delete_requires_auth(client, db, headers):
    """O frontend trata 401 encerrando a sessão; o status precisa ser exato."""
    user = make_user(db)
    job = make_job(db, user)
    r = client.delete(f"/api/jobs/{job.id}", headers=headers)
    assert r.status_code == 401
    db.expire_all()
    assert db.get(Job, job.id) is not None


def test_delete_with_expired_token_returns_401(client, db):
    from datetime import datetime, timedelta, timezone

    import jwt

    from app.core.security import JWT_ALGORITHM, JWT_SECRET_KEY

    user = make_user(db)
    job = make_job(db, user)
    expired = jwt.encode(
        {"sub": str(user.id), "type": "access",
         "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )
    r = client.delete(f"/api/jobs/{job.id}", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401
    db.expire_all()
    assert db.get(Job, job.id) is not None


def test_race_integrity_error_returns_409_without_db_details(client, db):
    """Candidatura criada entre a verificação e o DELETE: a FK recusa."""
    user = make_user(db)
    job = make_job(db, user)

    err = IntegrityError(
        "DELETE FROM jobs WHERE jobs.id = 1",
        {},
        Exception("(1451, 'Cannot delete or update a parent row: a foreign key "
                  "constraint fails (`jack_db`.`applications`, CONSTRAINT "
                  "`applications_ibfk_2` ...)')"),
    )
    with patch("sqlalchemy.orm.Session.commit", side_effect=err):
        r = client.delete(f"/api/jobs/{job.id}", headers=auth_header(user))

    assert r.status_code == 409
    assert "candidaturas associadas" in r.json()["detail"]
    assert_safe(r)
    db.expire_all()
    assert db.get(Job, job.id) is not None


def test_real_fk_violation_is_converted_to_409(client, db):
    """Sem o patch: força a corrida real, escondendo a candidatura da
    verificação prévia. A FK do SQLite (PRAGMA foreign_keys=ON) recusa."""
    user = make_user(db)
    job = make_job(db, user)
    make_application(db, user, job)

    from sqlalchemy.orm import Query

    real_first = Query.first

    def first_hiding_applications(self):
        desc = self.column_descriptions
        if desc and desc[0].get("entity") is Application:
            return None
        return real_first(self)

    with patch.object(Query, "first", first_hiding_applications):
        r = client.delete(f"/api/jobs/{job.id}", headers=auth_header(user))

    assert r.status_code == 409
    assert_safe(r)
    db.expire_all()
    assert db.get(Job, job.id) is not None
    assert db.query(Application).filter_by(job_id=job.id).count() == 1


def test_unexpected_db_error_returns_generic_500(client, db):
    user = make_user(db)
    job = make_job(db, user)

    err = OperationalError(
        "DELETE FROM jobs", {}, Exception("(2013, 'Lost connection to MySQL server at 10.0.0.5')")
    )
    with patch("sqlalchemy.orm.Session.commit", side_effect=err):
        r = client.delete(f"/api/jobs/{job.id}", headers=auth_header(user))

    assert r.status_code == 500
    assert r.json()["detail"] == "Não foi possível excluir a vaga. Tente novamente."
    assert_safe(r)
    assert "10.0.0.5" not in r.text
    db.expire_all()
    assert db.get(Job, job.id) is not None
