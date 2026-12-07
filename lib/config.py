"""Configuration, path resolution, TLS setup, and API key loading for Planck 2 validation."""

import os
import ssl
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_DIR = Path(__file__).resolve().parent.parent


def get_api_base() -> str:
    return os.environ.get("OJANVU_API_BASE", "https://api.ojanvu.com").rstrip("/")


def get_device_id() -> Optional[str]:
    val = os.environ.get("OJANVU_DEVICE_ID", "").strip()
    return val or None


def attach_device_id(payload: Dict[str, Any], device_id: Optional[str]) -> Dict[str, Any]:
    out = dict(payload)
    if device_id:
        out["device_id"] = device_id
    return out


def select_online_device(devices: List[Dict[str, Any]], device_id: Optional[str] = None) -> Dict[str, Any]:
    if device_id:
        target = next((d for d in devices if d.get("id") == device_id), None)
        if not target:
            raise RuntimeError(f"Device {device_id} not found in /v1/devices")
        if target.get("status") != "ONLINE" or target.get("optical_status") != "PASS":
            raise RuntimeError(
                f"Device {device_id} not ready: status={target.get('status')}, optical={target.get('optical_status')}"
            )
        return target

    target = next(
        (d for d in devices if d.get("status") == "ONLINE" and d.get("optical_status") == "PASS"),
        None,
    )
    if not target:
        raise RuntimeError("No ONLINE device with optical_status=PASS found in /v1/devices")
    return target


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
