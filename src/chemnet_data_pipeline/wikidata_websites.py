"""Find reviewable official-website candidates through Wikidata's public API."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
USER_AGENT = "ChemNetDataPipeline/0.1 (company official-website candidate lookup)"
OUTPUT_COLUMNS = [
    "company_id",
    "company_name",
    "country",
    "search_query",
    "candidate_rank",
    "wikidata_id",
    "wikidata_label",
    "wikidata_description",
    "website",
    "candidate_source",
    "wikidata_item_url",
    "lookup_status",
    "review_status",
]


LEGAL_SUFFIXES = (
    " incorporated", " incorporation", " corporation", " corp", " company", " co",
    " limited", " ltd", " llc", " lp", " plc", " inc", " usa", " us",
)


def _company_search_queries(company_name: str) -> list[str]:
    value = " ".join(company_name.strip().split())
    queries = [value]
    value = value.replace(" - ", " ")
    value = re.sub(r"^\d+(?:[- :]\d+)*\s+", "", value)
    value = value.strip(" .,&-")
    lower = value.casefold()
    for suffix in sorted(LEGAL_SUFFIXES, key=len, reverse=True):
        if lower.endswith(suffix):
            value = value[: -len(suffix)].strip(" .,&-")
            lower = value.casefold()
    if value and value.casefold() != queries[0].casefold():
        queries.append(value)
    return list(dict.fromkeys(queries))


def _entity_websites(entity: dict[str, Any]) -> list[str]:
    websites: list[str] = []
    claims = entity.get("claims", {})
    for statement in claims.get("P856", []):
        snak = statement.get("mainsnak", {})
        if snak.get("snaktype") != "value":
            continue
        value = snak.get("datavalue", {}).get("value")
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            if value not in websites:
                websites.append(value)
    return websites


def find_company_website_candidates(
    input_file: str | Path,
    output_file: str | Path,
    *,
    delay_seconds: float = 1.0,
    limit: int = 100,
    candidate_limit: int = 5,
) -> dict[str, int | str]:
    """Search company names and export Wikidata P856 URLs for human review."""
    if delay_seconds < 1.0:
        raise ValueError("delay_seconds must be at least 1 second")
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if not 1 <= candidate_limit <= 10:
        raise ValueError("candidate_limit must be between 1 and 10")

    targets = pd.read_csv(input_file, dtype=str, keep_default_na=False).head(limit)
    if "company_name" not in targets.columns:
        raise ValueError("Input CSV must contain a 'company_name' column")

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})
    last_request = 0.0
    output: list[dict[str, str | int]] = []
    checked = 0
    matched = 0
    no_match = 0
    errors = 0

    def request_json(params: dict[str, str | int]) -> dict[str, Any]:
        nonlocal last_request
        elapsed = time.monotonic() - last_request
        if last_request and elapsed < delay_seconds:
            time.sleep(delay_seconds - elapsed)
        response = session.get(WIKIDATA_API, params=params, timeout=(5, 20))
        last_request = time.monotonic()
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            try:
                retry_seconds = min(max(float(retry_after or 15), 1.0), 120.0)
            except ValueError:
                retry_seconds = 15.0
            time.sleep(retry_seconds)
            response = session.get(WIKIDATA_API, params=params, timeout=(5, 20))
            last_request = time.monotonic()
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "unspecified")
            raise RuntimeError(f"Wikidata rate limit reached after retry (Retry-After: {retry_after})")
        response.raise_for_status()
        payload = response.json()
        if "error" in payload:
            error = payload["error"]
            raise RuntimeError(f"Wikidata API error: {error.get('code', 'unknown')} {error.get('info', '')}")
        return payload

    for target in targets.to_dict(orient="records"):
        company_name = target.get("company_name", "").strip()
        country = target.get("site_countries", target.get("country", "")).strip()
        queries = _company_search_queries(company_name)
        query = queries[0]
        common = {
            "company_id": target.get("company_id", ""),
            "company_name": company_name,
            "country": country,
            "search_query": query,
            "candidate_source": "Wikidata (CC0), official website property P856",
            "review_status": "pending",
        }
        if not company_name:
            output.append(
                {
                    **common,
                    "candidate_rank": "",
                    "wikidata_id": "",
                    "wikidata_label": "",
                    "wikidata_description": "",
                    "website": "",
                    "wikidata_item_url": "",
                    "lookup_status": "missing_company_name",
                }
            )
            no_match += 1
            checked += 1
            continue

        try:
            search: list[dict[str, Any]] = []
            used_query = query
            for search_query in queries:
                used_query = search_query
                search = request_json(
                    {
                        "action": "wbsearchentities",
                        "search": search_query,
                        "language": "en",
                        "uselang": "en",
                        "type": "item",
                        "limit": candidate_limit,
                        "format": "json",
                        "maxlag": 5,
                    }
                ).get("search", [])
                candidates = [candidate for candidate in search if candidate.get("id", "").startswith("Q")]
                if candidates:
                    break
            common["search_query"] = used_query
            if not candidates:
                output.append(
                    {
                        **common,
                        "candidate_rank": "",
                        "wikidata_id": "",
                        "wikidata_label": "",
                        "wikidata_description": "",
                        "website": "",
                        "wikidata_item_url": "",
                        "lookup_status": "no_match",
                    }
                )
                no_match += 1
                checked += 1
                continue

            entities_payload = request_json(
                {
                    "action": "wbgetentities",
                    "ids": "|".join(candidate["id"] for candidate in candidates),
                    "props": "claims",
                    "format": "json",
                    "maxlag": 5,
                }
            )
            entities = entities_payload.get("entities", {})
            company_rows: list[dict[str, str | int]] = []
            for rank, candidate in enumerate(candidates, start=1):
                entity_id = candidate["id"]
                entity = entities.get(entity_id, {})
                websites = _entity_websites(entity)
                details = {
                    **common,
                    "candidate_rank": rank,
                    "wikidata_id": entity_id,
                    "wikidata_label": candidate.get("label", ""),
                    "wikidata_description": candidate.get("description", ""),
                    "wikidata_item_url": f"https://www.wikidata.org/wiki/{entity_id}",
                    "lookup_status": "candidate" if websites else "matched_no_website",
                }
                for website in websites:
                    company_rows.append({**details, "website": website})

            if company_rows:
                output.extend(company_rows)
                matched += 1
            else:
                output.extend(
                    [
                        {
                            **common,
                            "candidate_rank": rank,
                            "wikidata_id": candidate["id"],
                            "wikidata_label": candidate.get("label", ""),
                            "wikidata_description": candidate.get("description", ""),
                            "website": "",
                            "wikidata_item_url": f"https://www.wikidata.org/wiki/{candidate['id']}",
                            "lookup_status": "matched_no_website",
                        }
                        for rank, candidate in enumerate(candidates, start=1)
                    ]
                )
                no_match += 1
            checked += 1
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            output.append(
                {
                    **common,
                    "candidate_rank": "",
                    "wikidata_id": "",
                    "wikidata_label": "",
                    "wikidata_description": "",
                    "website": "",
                    "wikidata_item_url": "",
                    "lookup_status": f"error: {exc}",
                }
            )
            errors += 1
            checked += 1
            if "rate limit" in str(exc).casefold():
                break

    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(output, columns=OUTPUT_COLUMNS).to_csv(output_path, index=False)
    return {
        "checked": checked,
        "candidate_companies": matched,
        "no_match": no_match,
        "errors": errors,
        "path": str(output_path),
    }