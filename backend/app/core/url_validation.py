"""
Validação e normalização de URLs de vagas.

Regras:
- somente http e https (javascript:, data:, file:, ftp:, mailto: etc. são recusados);
- host obrigatório e válido (IDN convertido para punycode); sem usuário/senha
  na URL (https://linkedin.com@site-malicioso.com engana o usuário);
- sem espaços nem caracteres de controle; até 2048 caracteres;
- sem caracteres Unicode invisíveis ou de formatação (categorias Cc, Cf, Cs,
  Zs, Zl, Zp: ex. U+202E, que inverte o texto e disfarça o destino, U+200B,
  U+00A0). Letras acentuadas continuam aceitas; a forma percent-encoded
  (%E2%80%AE) também, pois não é exibida como caractere invisível;
- porta só com dígitos ASCII (1 a 5) e entre 1 e 65535: o urlsplit do Python
  3.8 aceitaria "+80", "1_0" e dígitos não ASCII, transformando uma URL que o
  navegador recusa em outra porta válida (e versões novas do Python recusam);
- domínios com "ß" ou "ς" são recusados: o codec "idna" do Python segue a IDNA
  2003, que troca ß->ss e ς->σ, enquanto os navegadores (UTS #46) mantêm o
  caractere; faß.de viraria fass.de, outro domínio. A forma punycode
  (xn--fa-hia.de) continua aceita;
- hosts internos (localhost, IPs privados) são aceitos: o backend nunca acessa
  application_url (sem risco de SSRF); o link só é aberto no navegador.
- normalização: esquema e host em minúsculas, porta padrão removida.
  Caminho, query e fragmento são preservados como vieram (LinkedIn, Indeed e
  InfoJobs dependem dos parâmetros).
"""

import re
import unicodedata
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

MAX_URL_LENGTH = 2048
ALLOWED_SCHEMES = {"http", "https"}
DEFAULT_PORTS = {"http": 80, "https": 443}

INVALID_URL_MESSAGE = (
    "URL inválida: informe um endereço completo começando com "
    "http:// ou https://."
)

_FORBIDDEN_CHARS = re.compile(r"[\x00-\x20\x7f\\]")
_FORBIDDEN_UNICODE_CATEGORIES = {"Cc", "Cf", "Cs", "Zs", "Zl", "Zp"}
_PORT = re.compile(r"[0-9]{1,5}")        # [0-9], não \d: \d aceita dígitos Unicode
# Caracteres de desvio entre IDNA 2003 (Python) e UTS #46 (navegadores).
# ZWJ/ZWNJ também são desvios, mas já são recusados como categoria Cf.
_IDNA_DEVIATION_CHARS = {"\u00df", "\u03c2"}  # ß, ς


def _has_invisible_unicode(url: str) -> bool:
    return any(
        ord(ch) > 0x7F and unicodedata.category(ch) in _FORBIDDEN_UNICODE_CATEGORIES
        for ch in url
    )


_HOST_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_IPV4 = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _normalize_host(host: str) -> str:
    try:
        ascii_host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise ValueError(INVALID_URL_MESSAGE)

    if _IPV4.match(ascii_host):
        if any(int(part) > 255 for part in ascii_host.split(".")):
            raise ValueError(INVALID_URL_MESSAGE)
        return ascii_host

    labels = ascii_host.rstrip(".").split(".")
    if len(ascii_host) > 253 or not all(_HOST_LABEL.match(label) for label in labels):
        raise ValueError(INVALID_URL_MESSAGE)
    return ascii_host


def normalize_job_url(value: Any) -> Optional[str]:
    """Devolve a URL normalizada, None para vazio, ou lança ValueError."""
    if value is None:
        return None

    url = str(value).strip()
    if not url:
        return None

    if (
        len(url) > MAX_URL_LENGTH
        or _FORBIDDEN_CHARS.search(url)
        or _has_invisible_unicode(url)
    ):
        raise ValueError(INVALID_URL_MESSAGE)

    try:
        parts = urlsplit(url)
    except ValueError:
        raise ValueError(INVALID_URL_MESSAGE)

    # Porta validada como texto ANTES do parser do Python (ver docstring).
    # "@" e IPv6 literal são recusados adiante, então o último ":" do netloc
    # separa a porta; porta vazia ("host:") é aceita e removida.
    netloc = parts.netloc
    if ":" in netloc and not netloc.startswith("["):
        port_text = netloc.rsplit(":", 1)[1]
        if port_text and not _PORT.fullmatch(port_text):
            raise ValueError(INVALID_URL_MESSAGE)

    try:
        port = parts.port  # ValueError se fora de 0..65535
    except ValueError:
        raise ValueError(INVALID_URL_MESSAGE)

    if port == 0:
        raise ValueError(INVALID_URL_MESSAGE)

    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise ValueError(INVALID_URL_MESSAGE)

    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError(INVALID_URL_MESSAGE)

    host = parts.hostname
    if not host or host.startswith("["):
        # IPv6 literal não é esperado em sites de vagas
        raise ValueError(INVALID_URL_MESSAGE)

    # hostname já vem em minúsculas ("ẞ" maiúsculo vira "ß")
    if any(ch in _IDNA_DEVIATION_CHARS for ch in host):
        raise ValueError(INVALID_URL_MESSAGE)

    host = _normalize_host(host)
    netloc = host if port in (None, DEFAULT_PORTS[scheme]) else f"{host}:{port}"

    return urlunsplit((scheme, netloc, parts.path, parts.query, parts.fragment))


def safe_job_url(value: Any) -> Optional[str]:
    """Versão tolerante (crawler e leitura): URL inválida vira None."""
    try:
        return normalize_job_url(value)
    except ValueError:
        return None
