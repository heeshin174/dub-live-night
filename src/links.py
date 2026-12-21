import base64
import hashlib
import ipaddress
import json
import re
import socket
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from youtube import FETCH_TIMEOUT_S, LOW_PRIORITY, ImportRefused, run_yt_dlp

DOWNLOAD_TIMEOUT_S = 3600
WHOLE_FILE = "[protocol^=http][protocol!*=dash]"
PLAYABLE = f"b[ext=mp4][vcodec^=?avc1]{WHOLE_FILE}/b[ext=webm]{WHOLE_FILE}"
PAGE_EXTRACTORS = {"Generic", "HTML5MediaEmbed", "QuotedHTML"}
X_HOST = re.compile(r"(?:www\.|m\.|mobile\.)?(?:x|twitter)\.com")
X_MEDIA = re.compile(r"(/(?:[^/]+/)?status(?:es)?/\d+)/(?:video|photo)/\d+/?$")
LOCAL_NAME = re.compile(r"(?:.*\.)?(?:localhost|localdomain|local|internal|lan|home\.arpa)\.?", re.IGNORECASE)
SCHEME = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
EDGES = re.compile("^[\\s\u200e\u200f\u202a-\u202e\u2066-\u2069]+|[\\s\u200e\u200f\u202a-\u202e\u2066-\u2069]+$")
REFUSED_KINDS = {"Cc", "Cs"}
REFUSALS = {"youtube_unreachable": "site_unreachable", "video_unavailable": "link_unavailable"}


def address_of(link):
    link = EDGES.sub("", link)
    address = link if SCHEME.match(link) else f"https://{link}"
    try:
        parts = urlsplit(address)
        host = parts.hostname or ""
    except ValueError:
        raise ImportRefused("bad_link")
    if parts.scheme not in ("http", "https") or any(c.isspace() or unicodedata.category(c) in REFUSED_KINDS for c in link):
        raise ImportRefused("bad_link")
    if host:
        require_public(host)
    if "." not in host:
        raise ImportRefused("bad_link")
    if X_HOST.fullmatch(host):
        return parts._replace(path=X_MEDIA.sub(r"\1", parts.path)).geturl()
    return address


def require_public(host):
    try:
        host = host.encode("idna").decode()
    except UnicodeError:
        raise ImportRefused("bad_link")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            address = None
    if (address and not address.is_global) or LOCAL_NAME.fullmatch(host):
        raise ImportRefused("private_link")


def ask(url, timeout, *options, launcher=()):
    try:
        return run_yt_dlp(url, timeout, *options, launcher=launcher)
    except ImportRefused as refusal:
        raise ImportRefused(REFUSALS.get(refusal.code, refusal.code))


def fetch_link_info(link):
    info = json.loads(ask(
        address_of(link), FETCH_TIMEOUT_S, "-J", "-f", PLAYABLE, "--ignore-no-formats-error", "--playlist-items", "1",
    ))
    if info.get("_type") == "playlist":
        info = next(iter(info.get("entries") or []), {})
    if info.get("_type", "video") != "video" or "id" not in info:
        raise ImportRefused("link_unavailable")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise ImportRefused("live_video")
    return info


def link_id(info):
    name = info["webpage_url"] if info["extractor_key"] in PAGE_EXTRACTORS else info["id"]
    key = f"{info['extractor_key']}:{name}".encode()
    return base64.urlsafe_b64encode(hashlib.sha256(key).digest())[:11].decode()


def download(info, path, limit):
    if "format_id" not in info:
        raise ImportRefused("link_unavailable")
    require_public(urlsplit(info["url"]).hostname or "")
    with tempfile.TemporaryDirectory() as folder:
        saved = Path(folder) / "info.json"
        saved.write_text(json.dumps({key: value for key, value in info.items() if key != "webpage_url"}))
        ask(
            info["webpage_url"], DOWNLOAD_TIMEOUT_S, "--load-info-json", str(saved), "-f", PLAYABLE, "--playlist-items", "1",
            "--no-progress", "--no-part", "--force-overwrites", "--max-filesize", str(limit), "-o", path,
            launcher=LOW_PRIORITY,
        )
    if not Path(path).is_file():
        raise ImportRefused("too_large")
    return info["ext"]
