"""Check and extract limited metadata from explicitly authorized company websites."""

from __future__ import annotations

import ipaddress
import socket
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests

USER_AGENT = "ChemNetDataPipeline/0.1 (opt-in, robots-aware metadata check)"
OUTPUT_COLUMNS = [
    "company_id",
    "company_name",
    "website",
    "checked_at_utc",
    "robots_allowed",
    "robots_status",
    "http_status",
    "final_url",
    "page_title",
    "meta_description",
    "page_text",
    "error",
]
_MAX_REDIRECTS = 4
_MAX_ROBOTS_BYTES = 512_000
_MAX_PAGE_BYTES = 2_000_000
_MAX_TEXT_CHARS = 1000
_BLOCKED_DIRECTORY_DOMAINS = (
    "buyersguidechem.com",
    "chemicalregister.com",
    "thomasnet.com",
    "chemnet.com",
)


class _PageMetadataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.description = ""
        self.text_parts: list[str] = []
        self._in_title = False
        self._in_body = False
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "body":
            self._in_body = True
        elif tag in {"script", "style", "noscript", "svg"}:
            self._ignored_depth += 1
        elif tag == "meta" and attributes.get("name", "").casefold() == "description":
            self.description = attributes.get("content") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "body":
            self._in_body = False
        elif tag in {"script", "style", "noscript", "svg"} and self._ignored_depth:
            self._ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if not text:
            return
        if self._in_title:
            self.title_parts.append(text)
        elif self._in_body and not self._ignored_depth:
            self.text_parts.append(text)

    def metadata(self) -> tuple[str, str, str]:
        return (
            " ".join(self.title_parts)[:300],
            " ".join(self.description.split())[:500],
            " ".join(self.text_parts)[:_MAX_TEXT_CHARS],
        )


def _read_limited(response: requests.Response, limit: int) -> tuple[bytes, bool]:
    chunks: list[bytes] = []
    size = 0
    truncated = False
    for chunk in response.iter_content(chunk_size=64_000):
        if not chunk:
            continue
        remaining = limit - size
        if len(chunk) > remaining:
            chunks.append(chunk[:remaining])
            truncated = True
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks), truncated


def _load_authorized_domains(path: Path) -> set[str]:
    domains = {
        line.strip().lower().rstrip(".")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    if not domains:
        raise ValueError(f"Authorized domain file is empty: {path}")
    if any("/" in domain or ":" in domain or " " in domain for domain in domains):
        raise ValueError("Authorized domains must be hostnames only, one per line")
    return domains


def _validate_target(url: str, authorized_domains: set[str]) -> tuple[str, int]:
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("Website must be a full http:// or https:// URL")
    if parts.username or parts.password:
        raise ValueError("Website URLs must not contain credentials")
    host = parts.hostname.lower().rstrip(".")
    if any(host == domain or host.endswith(f".{domain}") for domain in _BLOCKED_DIRECTORY_DOMAINS):
        raise ValueError("This directory domain is excluded pending reuse permission")
    if not any(host == domain or host.endswith(f".{domain}") for domain in authorized_domains):
        raise ValueError(f"Website host is not in the authorized-domain list: {host}")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("Website URL has an invalid port") from exc

    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Could not resolve website host: {host}") from exc
    if not addresses:
        raise ValueError(f"Could not resolve website host: {host}")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("Website host resolves to a non-public IP address")
    return host, port


class _WebsiteFetcher:
    def __init__(self, authorized_domains: set[str], delay_seconds: float) -> None:
        self.authorized_domains = authorized_domains
        self.delay_seconds = delay_seconds
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.1"})
        self.last_request_by_host: dict[str, float] = {}

    def get(self, url: str, *, follow_redirects: bool = False) -> tuple[requests.Response, str]:
        current_url = url
        original_host: str | None = None
        for redirect_count in range(_MAX_REDIRECTS + 1):
            host, _ = _validate_target(current_url, self.authorized_domains)
            if original_host is None:
                original_host = host
            elif host != original_host:
                raise ValueError("Cross-host redirects are blocked; add the final host as a target")

            elapsed = time.monotonic() - self.last_request_by_host.get(host, 0.0)
            if host in self.last_request_by_host and elapsed < self.delay_seconds:
                time.sleep(self.delay_seconds - elapsed)
            response = self.session.get(
                current_url,
                timeout=(5, 15),
                stream=True,
                allow_redirects=False,
            )
            self.last_request_by_host[host] = time.monotonic()
            if response.status_code not in {301, 302, 303, 307, 308} or not follow_redirects:
                return response, current_url

            location = response.headers.get("Location")
            response.close()
            if not location:
                raise ValueError("Website returned a redirect without a Location header")
            if redirect_count == _MAX_REDIRECTS:
                raise ValueError("Website exceeded the redirect limit")
            current_url = urljoin(current_url, location)
        raise ValueError("Website exceeded the redirect limit")


def _robots_permission(
    fetcher: _WebsiteFetcher,
    page_url: str,
    cache: dict[str, tuple[RobotFileParser | None, int | None, str]],
) -> tuple[bool, int | None, str]:
    parts = urlsplit(page_url)
    origin = urlunsplit((parts.scheme, parts.netloc, "", "", ""))
    if origin not in cache:
        robots_url = urljoin(f"{origin}/", "robots.txt")
        try:
            response, _ = fetcher.get(robots_url, follow_redirects=True)
            try:
                status = response.status_code
                if status == 404:
                    parser = RobotFileParser()
                    parser.parse([])
                    result = (parser, status, "")
                elif 200 <= status < 300:
                    content, truncated = _read_limited(response, _MAX_ROBOTS_BYTES)
                    if truncated:
                        result = (None, status, "robots.txt exceeded the size limit")
                    else:
                        parser = RobotFileParser()
                        parser.parse(content.decode("utf-8", errors="replace").splitlines())
                        result = (parser, status, "")
                else:
                    result = (None, status, f"robots.txt returned HTTP {status}")
            finally:
                response.close()
        except (requests.RequestException, ValueError) as exc:
            result = (None, None, f"robots.txt check failed: {exc}")
        cache[origin] = result

    parser, status, error = cache[origin]
    if parser is None:
        return False, status, error
    return parser.can_fetch(USER_AGENT, page_url), status, ""


def check_company_websites(
    input_file: str | Path,
    output_file: str | Path,
    authorized_domains_file: str | Path,
    *,
    delay_seconds: float = 2.0,
    limit: int = 500,
) -> dict[str, int | str]:
    """Fetch one supplied homepage per row after allowlist and robots checks."""
    if delay_seconds < 1.0:
        raise ValueError("delay_seconds must be at least 1 second")
    if limit < 1:
        raise ValueError("limit must be at least 1")

    input_path = Path(input_file)
    output_path = Path(output_file)
    authorized_domains = _load_authorized_domains(Path(authorized_domains_file))
    targets = pd.read_csv(input_path, dtype=str, keep_default_na=False)
    website_column = next((name for name in ("website", "websites") if name in targets.columns), None)
    if website_column is None:
        raise ValueError("Input CSV must contain a 'website' or 'websites' column")
    targets = targets.head(limit)
    fetcher = _WebsiteFetcher(authorized_domains, delay_seconds)
    robots_cache: dict[str, tuple[RobotFileParser | None, int | None, str]] = {}
    results: list[dict[str, str | int | bool]] = []
    fetched = 0
    blocked = 0
    errors = 0

    for target in targets.to_dict(orient="records"):
        website = (target.get(website_column) or "").split(";")[0].strip()
        row: dict[str, str | int | bool] = {
            "company_id": target.get("company_id", ""),
            "company_name": target.get("company_name", ""),
            "website": website,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "robots_allowed": False,
            "robots_status": "",
            "http_status": "",
            "final_url": "",
            "page_title": "",
            "meta_description": "",
            "page_text": "",
            "error": "",
        }
        try:
            if not website:
                raise ValueError("No website URL supplied")
            _validate_target(website, authorized_domains)
            allowed, robots_status, robots_error = _robots_permission(fetcher, website, robots_cache)
            row["robots_allowed"] = allowed
            if robots_status is not None:
                row["robots_status"] = robots_status
            if not allowed:
                blocked += 1
                row["error"] = robots_error or "robots.txt disallows this URL"
            else:
                current_url = website
                for redirect_count in range(_MAX_REDIRECTS + 1):
                    allowed, robots_status, robots_error = _robots_permission(
                        fetcher, current_url, robots_cache
                    )
                    row["robots_allowed"] = allowed
                    if robots_status is not None:
                        row["robots_status"] = robots_status
                    if not allowed:
                        blocked += 1
                        row["error"] = robots_error or "robots.txt disallows this URL"
                        break

                    response, requested_url = fetcher.get(current_url)
                    try:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            location = response.headers.get("Location")
                            if not location:
                                raise ValueError("Website returned a redirect without a Location header")
                            if redirect_count == _MAX_REDIRECTS:
                                raise ValueError("Website exceeded the redirect limit")
                            current_url = urljoin(requested_url, location)
                            continue

                        row["http_status"] = response.status_code
                        row["final_url"] = requested_url
                        if response.status_code >= 400:
                            row["error"] = f"Website returned HTTP {response.status_code}"
                            errors += 1
                        elif "html" not in response.headers.get("Content-Type", "text/html").lower():
                            row["error"] = "Website response is not HTML"
                            errors += 1
                        else:
                            content, _ = _read_limited(response, _MAX_PAGE_BYTES)
                            parser = _PageMetadataParser()
                            parser.feed(content.decode(response.encoding or "utf-8", errors="replace"))
                            title, description, page_text = parser.metadata()
                            row["page_title"] = title
                            row["meta_description"] = description
                            row["page_text"] = page_text
                            fetched += 1
                        break
                    finally:
                        response.close()
        except (requests.RequestException, ValueError) as exc:
            row["error"] = str(exc)
            errors += 1
        results.append(row)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(results, columns=OUTPUT_COLUMNS).to_csv(output_path, index=False)
    return {
        "checked": len(results),
        "pages_fetched": fetched,
        "robots_blocked": blocked,
        "errors": errors,
        "path": str(output_path),
    }