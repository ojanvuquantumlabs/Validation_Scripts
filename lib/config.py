"""Configuration, path resolution, TLS setup, and API key loading for Planck 2 validation."""

import os
import ssl
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent


def get_api_base() -> str:
    return os.environ.get("OJANVU_API_BASE", "https://api.ojanvu.com").rstrip("/")


def get_device_id() -> str:
    return os.environ.get("OJANVU_DEVICE_ID", "qpu_254f9eac3455")


def get_results_dir() -> Path:
    return Path(os.environ.get("OJANVU_RESULTS_DIR", str(REPO_DIR / "results")))


def get_external_dir() -> Path:
    env_ext = os.environ.get("OJANVU_EXTERNAL_DIR", "").strip()
    if env_ext:
        return Path(env_ext)
    return REPO_DIR / "external_benchmarks"


def load_api_key() -> str:
    """Read OJANVU_API_KEY from the environment, OJANVU_ENV_FILE, or local .env."""
    val = os.environ.get("OJANVU_API_KEY", "").strip().strip("'\"")
    if val:
        return val

    candidates = []
    env_file = os.environ.get("OJANVU_ENV_FILE", "").strip()
    if env_file:
        candidates.append(Path(env_file))
    candidates.append(REPO_DIR / ".env")

    for path in candidates:
        if path.is_file():
            with open(path, "r", encoding="utf-8") as fh:
                for raw in fh:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    if k.strip() == "OJANVU_API_KEY":
                        key_val = v.strip().strip("'\"")
                        if key_val:
                            return key_val

    raise RuntimeError(
        "OJANVU_API_KEY is not set. Export OJANVU_API_KEY or point OJANVU_ENV_FILE to an env file."
    )


def get_ssl_context() -> ssl.SSLContext:
    """Return a verified TLS context using SSL_CERT_FILE, certifi, or system CAs."""
    env_ca = os.environ.get("SSL_CERT_FILE", "").strip()
    if env_ca and os.path.isfile(env_ca):
        return ssl.create_default_context(cafile=env_ca)
    try:
        import certifi  # type: ignore

        cafile = certifi.where()
        if cafile and os.path.isfile(cafile):
            return ssl.create_default_context(cafile=cafile)
    except ImportError:
        pass
    for cafile in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
        if os.path.isfile(cafile):
            return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()
