import pytest

from app.core.url_validation import normalize_job_url, safe_job_url
from app.models.job import Job
from app.services.job_storage import save_crawler_jobs
from tests.conftest import auth_header, make_job, make_user

VALID = [
    # (entrada, saída normalizada)
    ("https://www.linkedin.com/jobs/view/3912345678/?refId=abc%3D%3D&trackingId=x",
     "https://www.linkedin.com/jobs/view/3912345678/?refId=abc%3D%3D&trackingId=x"),
    ("https://br.indeed.com/viewjob?jk=1a2b3c4d5e6f&from=serp&vjs=3",
     "https://br.indeed.com/viewjob?jk=1a2b3c4d5e6f&from=serp&vjs=3"),
    ("https://www.infojobs.com.br/vaga-de-analista-de-dados-em-sao-paulo__1234567.aspx",
     "https://www.infojobs.com.br/vaga-de-analista-de-dados-em-sao-paulo__1234567.aspx"),
    ("https://remotive.com/remote-jobs/software-dev/data-engineer-123456",
     "https://remotive.com/remote-jobs/software-dev/data-engineer-123456"),
    ("https://boards.greenhouse.io/empresa/jobs/4567#app", "https://boards.greenhouse.io/empresa/jobs/4567#app"),
    ("http://example.com", "http://example.com"),
    ("  HTTPS://WWW.LinkedIn.COM/jobs/view/1  ", "https://www.linkedin.com/jobs/view/1"),
    ("https://example.com:443/vaga", "https://example.com/vaga"),
    ("http://example.com:80/vaga", "http://example.com/vaga"),
    ("https://example.com:8443/vaga", "https://example.com:8443/vaga"),
    ("https://empresa.com.br/vagas?q=engenharia%20de%20dados", "https://empresa.com.br/vagas?q=engenharia%20de%20dados"),
    ("https://münchen.de/jobs", "https://xn--mnchen-3ya.de/jobs"),
    # acentos e outras letras continuam aceitos, sem alteração
    ("https://www.infojobs.com.br/vaga-de-analista-em-são-paulo__1234567.aspx?origem=busca",
     "https://www.infojobs.com.br/vaga-de-analista-em-são-paulo__1234567.aspx?origem=busca"),
    ("https://empresa.com.br/vagas/ação-ç-ñ-ü-é", "https://empresa.com.br/vagas/ação-ç-ñ-ü-é"),
    ("https://example.jp/求人/エンジニア", "https://example.jp/求人/エンジニア"),
    # a forma percent-encoded é preservada (não é exibida como invisível)
    ("https://example.com/a%E2%80%AEb?x=%C2%A0", "https://example.com/a%E2%80%AEb?x=%C2%A0"),
    # portas válidas nos limites
    ("https://example.com:1/", "https://example.com:1/"),
    ("https://example.com:65535/", "https://example.com:65535/"),
    # hosts internos aceitos de propósito (o backend nunca acessa a URL)
    ("http://localhost:8080/vaga", "http://localhost:8080/vaga"),
    # porta com zero à esquerda é a mesma porta (navegadores também aceitam)
    ("https://example.com:080/", "https://example.com:80/"),
    ("http://example.com:080/", "http://example.com/"),
    ("https://example.com:00443/", "https://example.com/"),
    # forma punycode de faß.de é aceita como está (destino inequívoco)
    ("https://xn--fa-hia.de/vaga", "https://xn--fa-hia.de/vaga"),
    # ß/ς fora do host (caminho/query) não mudam o destino: aceitos
    ("https://example.de/straße?q=ς", "https://example.de/straße?q=ς"),
    # espaço Unicode nas pontas é aparado (str.strip), não recusado
    ("\u00a0https://example.com/vaga\u00a0", "https://example.com/vaga"),
]

INVALID = [
    "javascript:alert(1)",
    "JavaScript:alert(document.cookie)",
    " javascript:alert(1)",
    "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
    "file:///C:/Windows/win.ini",
    "ftp://example.com/vaga",
    "mailto:rh@example.com",
    "vbscript:msgbox(1)",
    "//example.com/vaga",
    "www.linkedin.com/jobs/view/1",
    "https://",
    "https:///caminho",
    "https:example.com",
    "http://exa mple.com",
    "https://example.com/vaga com espaco",
    "https://example.com/\nlinha",
    "https://user:senha@example.com",
    "https://www.linkedin.com@evil.example/",
    "https://example.com:99999/",
    "https://example.com:65536/",
    "https://example.com:abc/",
    "https://-invalido.com",
    "https://exa_mple.com",
    "https://300.1.1.1/",
    "https://[::1]/",
    "https:\\\\example.com",
    "https://example.com/" + "a" * 2100,
    "nao é url",
    # porta 0 e caracteres Unicode invisíveis/de formatação
    "https://example.com:0/",
    "http://example.com:0",
    "https://example.com/\u202egnp.exe",          # RIGHT-TO-LEFT OVERRIDE
    "https://example.com/vaga\u200b",              # zero-width space no fim
    "https://www.linkedin.com/jobs/view/1\u200d",  # zero-width joiner
    "https://example.com/a\u00a0b",                # espaço não separável no caminho
    "https://example.com/?q=a\u2028b",             # separador de linha
    "https://example.com/#a\u2029b",                # separador de parágrafo
    "https://example.com/\ufeffx",                 # BOM
    "https://example.com/a\u00adb",                # soft hyphen (invisível)
    "https://example.com/\u2066x\u2069",           # isolamento bidi
    "https://exa\u200bmple.com/",                  # invisível no host
    "https://example.com/a\x85b",                  # NEL (controle C1)
    # porta: só dígitos ASCII (o Python 3.8 aceitaria e converteria)
    "https://example.com:+80/",
    "https://example.com:1_0/",
    "https://example.com:-1/",
    "https://example.com:\u0668\u0660/",            # dígitos arábicos
    "https://example.com:\uff18\uff10/",            # dígitos de largura total
    "https://example.com:123456/",
    "https://example.com:8o/",
    # desvio IDNA 2003 x navegadores: ß e ς mudariam o domínio
    "https://faß.de/vaga",
    "https://FA\u1e9e.DE/vaga",                     # ẞ maiúsculo
    "https://straße.example.com/",
    "https://ςίσυφος.gr/",
]


@pytest.mark.parametrize("raw,expected", VALID)
def test_valid_urls_are_accepted_and_normalized(raw, expected):
    assert normalize_job_url(raw) == expected


@pytest.mark.parametrize("raw", INVALID)
def test_invalid_urls_are_rejected(raw):
    with pytest.raises(ValueError):
        normalize_job_url(raw)
    assert safe_job_url(raw) is None


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_empty_url_becomes_none(raw):
    assert normalize_job_url(raw) is None


def _job_payload(**extra):
    payload = {"title": "Engenheiro de Dados", "company": "ACME"}
    payload.update(extra)
    return payload


def test_create_job_with_valid_url_is_normalized(client, db):
    user = make_user(db)
    r = client.post(
        "/api/jobs",
        json=_job_payload(application_url=" HTTPS://BR.Indeed.com/viewjob?jk=abc "),
        headers=auth_header(user),
    )
    assert r.status_code == 201, r.text
    assert r.json()["application_url"] == "https://br.indeed.com/viewjob?jk=abc"
    db.expire_all()
    assert db.query(Job).one().application_url == "https://br.indeed.com/viewjob?jk=abc"


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "foo"])
def test_create_job_with_invalid_url_returns_422_and_persists_nothing(client, db, bad):
    user = make_user(db)
    r = client.post("/api/jobs", json=_job_payload(application_url=bad), headers=auth_header(user))
    assert r.status_code == 422
    assert "URL inválida" in r.text
    db.expire_all()
    assert db.query(Job).count() == 0


def test_create_job_with_empty_url_stores_null(client, db):
    user = make_user(db)
    r = client.post("/api/jobs", json=_job_payload(application_url=""), headers=auth_header(user))
    assert r.status_code == 201
    assert r.json()["application_url"] is None


def test_update_job_rejects_invalid_url_and_keeps_old(client, db):
    user = make_user(db)
    job = make_job(db, user, url="https://www.linkedin.com/jobs/view/1")
    r = client.put(
        f"/api/jobs/{job.id}",
        json={"application_url": "javascript:alert(1)"},
        headers=auth_header(user),
    )
    assert r.status_code == 422
    db.expire_all()
    assert db.get(Job, job.id).application_url == "https://www.linkedin.com/jobs/view/1"


def test_update_job_can_clear_url(client, db):
    user = make_user(db)
    job = make_job(db, user, url="https://www.linkedin.com/jobs/view/1")
    r = client.put(f"/api/jobs/{job.id}", json={"application_url": None}, headers=auth_header(user))
    assert r.status_code == 200
    assert r.json()["application_url"] is None


def test_listing_survives_legacy_invalid_url_in_db(client, db):
    """Valor antigo inválido no banco não derruba a listagem (vira null)."""
    user = make_user(db)
    make_job(db, user, url="javascript:alert(1)")
    make_job(db, user, title="Boa", url="https://remotive.com/remote-jobs/x-1")
    r = client.get("/api/jobs", headers=auth_header(user))
    assert r.status_code == 200
    urls = sorted((j["application_url"] or "") for j in r.json())
    assert urls == ["", "https://remotive.com/remote-jobs/x-1"]


def test_crawler_storage_drops_invalid_urls(db):
    user = make_user(db)
    result = save_crawler_jobs(
        db,
        user.id,
        [
            {"id": 1, "title": "A", "company_name": "X", "url": "https://remotive.com/remote-jobs/a-1"},
            {"id": 2, "title": "B", "company_name": "X", "url": "javascript:alert(1)"},
            {"id": 3, "title": "C", "company_name": "X", "url": None},
        ],
    )
    assert result["saved"] == 3
    stored = {j.external_id: j.application_url for j in db.query(Job).all()}
    assert stored == {"1": "https://remotive.com/remote-jobs/a-1", "2": None, "3": None}
