import io
import os
import time
from typing import Any, Dict, Optional, Tuple

try:
    import cloudinary
    import cloudinary.uploader
    import cloudinary.utils
except ImportError:
    cloudinary = None

try:
    from .config import AUDIO_DIR
except (ImportError, ValueError):
    try:
        from backend.config import AUDIO_DIR
    except (ImportError, ValueError):
        from config import AUDIO_DIR


def _get_cloudinary_creds() -> Tuple[str, str, str]:
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    api_key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    return cloud_name, api_key, api_secret


def is_cloudinary_configured() -> bool:
    cloud_name, api_key, api_secret = _get_cloudinary_creds()
    if cloudinary is None:
        return False
    if not (cloud_name and api_key and api_secret):
        return False
    if any("your_" in v.lower() or "placeholder" in v.lower() for v in (cloud_name, api_key, api_secret)):
        return False
    return True


def configure_cloudinary() -> bool:
    if not is_cloudinary_configured():
        return False
    cloud_name, api_key, api_secret = _get_cloudinary_creds()
    cloudinary.config(
        cloud_name=cloud_name,
        api_key=api_key,
        api_secret=api_secret,
        secure=True,
    )
    return True


def build_audio_public_id(org_id: str, note_id: str) -> str:
    """Canonical Cloudinary public_id for a tenant-scoped note audio asset."""
    return f"vocalis/{org_id}/{note_id}"


def generate_signed_upload_params(org_id: str, note_id: str) -> Dict[str, Any]:
    """
    Generates a Cloudinary signed direct-to-cloud upload payload so clients
    upload audio directly to Cloudinary without routing 100MB files through FastAPI.
    Includes a clean local fallback when Cloudinary keys are absent in unit tests.
    """
    timestamp = int(time.time())
    folder = f"vocalis/{org_id}"
    effective_public_id = build_audio_public_id(org_id, note_id)

    if configure_cloudinary():
        cloud_name, api_key, api_secret = _get_cloudinary_creds()
        params_to_sign = {
            "folder": folder,
            "public_id": str(note_id),
            "timestamp": timestamp,
        }
        signature = cloudinary.utils.api_sign_request(params_to_sign, api_secret)
        return {
            "upload_url": f"https://api.cloudinary.com/v1_1/{cloud_name}/video/upload",
            "signature": signature,
            "timestamp": timestamp,
            "api_key": api_key,
            "cloud_name": cloud_name,
            "folder": folder,
            "public_id": str(note_id),
            "effective_public_id": effective_public_id,
            "resource_type": "video",
            "local_fallback": False,
        }

    return {
        "upload_url": "",
        "signature": "local_test_signature",
        "timestamp": timestamp,
        "api_key": "local_test_key",
        "cloud_name": "local",
        "folder": folder,
        "public_id": str(note_id),
        "effective_public_id": effective_public_id,
        "resource_type": "video",
        "local_fallback": True,
    }


def get_audio_playback_url(public_id: Optional[str], org_id: Optional[str] = None) -> str:
    """
    Returns a secure HTTPS Cloudinary delivery URL (resource_type='video')
    for audio playback and Deepgram URL ingestion.
    """
    if not public_id:
        return ""
    pid = str(public_id).strip()
    if pid.startswith("http://") or pid.startswith("https://"):
        return pid

    # Legacy local paths remain playable.
    if os.path.exists(pid):
        return pid

    if not pid.startswith("vocalis/") and org_id:
        pid = build_audio_public_id(org_id, pid)

    if configure_cloudinary():
        url, _options = cloudinary.utils.cloudinary_url(
            pid,
            resource_type="video",
            secure=True,
        )
        return url

    return ""


def upload_audio_bytes(
    audio_bytes: bytes,
    org_id: str,
    note_id: str,
    ext: str = "wav",
) -> Tuple[str, str]:
    """
    Server-side upload helper (used by backward-compatible endpoints / Streamlit).
    Returns (audio_public_id, playback_url). Falls back to local AUDIO_DIR if
    Cloudinary is unconfigured.
    """
    folder = f"vocalis/{org_id}"
    if configure_cloudinary():
        res = cloudinary.uploader.upload(
            io.BytesIO(audio_bytes),
            resource_type="video",
            folder=folder,
            public_id=str(note_id),
            overwrite=True,
        )
        public_id = res.get("public_id") or f"{folder}/{note_id}"
        secure_url = res.get("secure_url") or get_audio_playback_url(public_id)
        return public_id, secure_url

    clean_ext = (ext or "wav").lstrip(".")
    dest = AUDIO_DIR / f"{note_id}.{clean_ext}"
    with open(dest, "wb") as f:
        f.write(audio_bytes)
    return str(dest), str(dest)


def delete_audio_object(public_id: Optional[str]) -> bool:
    """
    Deletes an audio asset from Cloudinary (resource_type='video') or local fallback disk
    to guarantee Zero-Orphan Storage when a note is deleted.
    """
    if not public_id:
        return False
    pid = str(public_id).strip()

    if os.path.exists(pid):
        try:
            os.remove(pid)
            return True
        except Exception:
            return False

    if configure_cloudinary():
        try:
            res = cloudinary.uploader.destroy(pid, resource_type="video", invalidate=True)
            return res.get("result") in ("ok", "not found")
        except Exception:
            return False

    return False
