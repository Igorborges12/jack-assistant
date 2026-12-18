from unittest.mock import patch

from sqlalchemy.exc import IntegrityError, OperationalError

from app.models.application import Application
from tests.conftest import auth_header, make_application, make_job, make_user
from tests.test_jobs_delete import assert_safe


def test_create_application_returns_201(client, db):
    user = make_user(db)
    job = make_job(db, user)
    r = client.post(
        "/api/applications",
        json={"job_id": job.id, "stage": "applied"},
        headers=auth_header(user),
    )
    assert r.status_code == 201, r.text
    assert r.json()["job_id"] == job.id
    assert db.query(Application).count() == 1


def test_duplicate_application_returns_409_and_keeps_original(client, db):
    user = make_user(db)
    job = make_job(db, user)
    original = make_application(db, user, job, stage="interview")

    r = client.post(
        "/api/applications",
        json={"job_id": job.id, "stage": "applied"},
        headers=auth_header(user),
    )

    assert r.status_code == 409
    assert "já registrou uma candidatura" in r.json()["detail"]
    assert_safe(r)
    db.expire_all()
    rows = db.query(Application).all()
    assert len(rows) == 1
    assert rows[0].id == original.id and rows[0].stage == "interview"


def test_second_post_in_sequence_is_rejected(client, db):
    user = make_user(db)
    job = make_job(db, user)
    h = auth_header(user)
    assert client.post("/api/applications", json={"job_id": job.id}, headers=h).status_code == 201
    assert client.post("/api/applications", json={"job_id": job.id}, headers=h).status_code == 409
    assert db.query(Application).count() == 1


def test_application_for_other_users_job_returns_404(client, db):
    owner = make_user(db, email="owner@example.com")
    other = make_user(db, email="other@example.com")
    job = make_job(db, owner)
    r = client.post("/api/applications", json={"job_id": job.id}, headers=auth_header(other))
    assert r.status_code == 404
    assert db.query(Application).count() == 0


def test_race_integrity_error_with_existing_application_returns_409(client, db):
    """Simula a corrida: a verificação prévia não viu a candidatura, outra
    requisição a gravou, e o banco recusou o INSERT."""
    user = make_user(db)
    job = make_job(db, user)
    original = make_application(db, user, job, stage="interview")

    import app.api.applications as api

    real_find = api._find_application
    calls = {"n": 0}

    def find_misses_first_time(*args, **kwargs):
        calls["n"] += 1
        return None if calls["n"] == 1 else real_find(*args, **kwargs)

    err = IntegrityError(
        "INSERT INTO applications", {},
        Exception("(1062, \"Duplicate entry '1-1' for key 'applications.uq_user_job'\")"),
    )
    with patch.object(api, "_find_application", find_misses_first_time), \
            patch("sqlalchemy.orm.Session.commit", side_effect=err):
        r = client.post("/api/applications", json={"job_id": job.id}, headers=auth_header(user))

    assert r.status_code == 409
    assert "já registrou uma candidatura" in r.json()["detail"]
    assert_safe(r)
    assert "Duplicate entry" not in r.text
    db.expire_all()
    rows = db.query(Application).all()
    assert [(a.id, a.stage) for a in rows] == [(original.id, "interview")]


def test_integrity_error_without_duplicate_returns_safe_409(client, db):
    user = make_user(db)
    job = make_job(db, user)
    err = IntegrityError("INSERT", {}, Exception("(1452, 'foreign key constraint fails')"))
    with patch("sqlalchemy.orm.Session.commit", side_effect=err):
        r = client.post("/api/applications", json={"job_id": job.id}, headers=auth_header(user))
    assert r.status_code == 409
    assert_safe(r)
    assert db.query(Application).count() == 0


def test_unexpected_db_error_returns_generic_500(client, db):
    user = make_user(db)
    job = make_job(db, user)
    err = OperationalError("INSERT", {}, Exception("(2013, 'Lost connection to MySQL server')"))
    with patch("sqlalchemy.orm.Session.commit", side_effect=err):
        r = client.post("/api/applications", json={"job_id": job.id}, headers=auth_header(user))
    assert r.status_code == 500
    assert r.json()["detail"] == "Não foi possível registrar a candidatura. Tente novamente."
    assert_safe(r)


def _capture_mysql_sql(client, user, job_id):
    """Executa o POST registrando o SQL de cada Query.first() como o dialeto
    MySQL o geraria (o SQLite descarta FOR UPDATE, por isso compila à parte)."""
    from sqlalchemy.dialects import mysql
    from sqlalchemy.orm import Query

    captured = []
    real_first = Query.first

    def first_capturing(self):
        captured.append(str(self.statement.compile(dialect=mysql.dialect())))
        return real_first(self)

    with patch.object(Query, "first", first_capturing):
        r = client.post("/api/applications", json={"job_id": job_id}, headers=auth_header(user))
    return r, captured


def test_job_and_duplicate_check_are_locking_reads_in_mysql(client, db):
    """No InnoDB em REPEATABLE READ, só a leitura com bloqueio enxerga a
    candidatura confirmada por outra requisição enquanto esta esperava."""
    user = make_user(db)
    job = make_job(db, user)

    r, sql = _capture_mysql_sql(client, user, job.id)
    assert r.status_code == 201

    job_reads = [q for q in sql if "FROM jobs" in q]
    app_reads = [q for q in sql if "FROM applications" in q]
    assert job_reads and all(q.rstrip().endswith("FOR UPDATE") for q in job_reads)
    assert app_reads and app_reads[0].rstrip().endswith("FOR UPDATE")
    # Ordem: a vaga é travada antes da verificação de duplicidade
    assert sql.index(job_reads[0]) < sql.index(app_reads[0])


def test_duplicate_detected_by_locking_read(client, db):
    user = make_user(db)
    job = make_job(db, user)
    make_application(db, user, job)

    r, sql = _capture_mysql_sql(client, user, job.id)
    assert r.status_code == 409
    assert any("FROM applications" in q and q.rstrip().endswith("FOR UPDATE") for q in sql)
    assert db.query(Application).count() == 1
