"""Funding-source normalization and organization classification."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import pandas as pd
import requests
from rapidfuzz import fuzz

logger = logging.getLogger(__name__)
_WIKIPEDIA_UNAVAILABLE = False


def _registry_cache_path(filename: str) -> Path:
    data_dir = os.environ.get("CHEMNET_DATA_DIR")
    if data_dir:
        return Path(data_dir) / "cache" / filename
    project_root = os.environ.get("CHEMNET_PROJECT_ROOT") or Path.cwd()
    return Path(project_root) / "data" / "cache" / filename


_GOVERNMENT_PATTERNS = [
    r'\bdepartment\s+of\b',
    r'\bgovernment\b',
    r'\bministry\s+of\b',
    r'\bnational\s+institute(s)?\b',
    r'\bnational\s+center(s)?\b',
    r'\bnational\s+lab(oratory|oratories)\b',
    r'\bnational\s+science\s+foundation\b',
    r'\bscience\s+foundation\b',
    r'\bscience\s+and\s+technology\b',
    r'\bpublic\s+health\s+service\b',
    r'\b(research\s+)?council\b',
    r'\bagency\b',
    r'\bbureau\b',
    r'\boffice\b',
]


_FOUNDATION_PATTERNS = [
    r'\bfoundation\b',
    r'\btrust\b',
    r'\bendowment\b',
    r'\bcharity\b',
]


_COMPANY_PATTERNS = [
    r'\binc\.?\b',
    r'\bcorp\.?\b',
    r'\bcorporation\b',
    r'\bcompany\b',
    r'\bco\.?\b',
    r'\bllc\b',
    r'\bltd\b',
    r'\bpharmaceutical\b',
]


_UNIVERSITY_PATTERNS = [
    r'\buniversity\b',
    r'\bcollege\b',
    r'\binstitute of\b',
    r'\binstituto\b',
    r'\buniversidad\b',
    r'\buniversita\b',
    r'\buniversit\b',
]


CORPORATE_SUFFIXES = {

    "inc","inc.",
    "corp","corp.",
    "corporation",
    "company","co","co.",
    "limited","ltd","ltd.",
    "llc",
    "plc",
    "gmbh",
    "ag",
    "sa",
    "spa",
    "s.p.a.",
    "bv",
    "b.v.",
    "nv",
    "n.v.",
    "pty",
    "pte",
    "oy",
    "ab",
    "aps",
    "sarl",
    "kg",
    "kgaa"
}


KNOWN_ALIASES = {
    "nih": "National Institutes of Health",
    "nsf": "National Science Foundation",
    "nasa": "National Aeronautics and Space Administration",
    "epa": "Environmental Protection Agency",
    "cdc": "Centers for Disease Control and Prevention",
    "fda": "Food and Drug Administration",
    "doe": "Department of Energy",
    "dod": "Department of Defense",
    "erc": "European Research Council",
    "mrc": "Medical Research Council",
    "nih nci": "National Cancer Institute",
    "nci": "National Cancer Institute",
    "nsfc": "National Natural Science Foundation of China",
    "dfg": "German Research Foundation",
    "ukri": "UK Research and Innovation",
    "wellcome": "Wellcome Trust",

    "hhmi": "Howard Hughes Medical Institute",

    "cihr": "Canadian Institutes of Health Research",

    "nih niaid": "National Institute of Allergy and Infectious Diseases",

    "nigms": "National Institute of General Medical Sciences",

    "nia": "National Institute on Aging",

    "nhlbi": "National Heart, Lung, and Blood Institute",

    "cnrs": "French National Centre for Scientific Research",

    "inserm": "French National Institute of Health and Medical Research",

    "max planck": "Max Planck Society",

    "embo": "European Molecular Biology Organization",

    "arc": "Australian Research Council",

    "nhmrc": "National Health and Medical Research Council",

    "jsps": "Japan Society for the Promotion of Science",

    "cnpq": "National Council for Scientific and Technological Development",

    "fapesp": "São Paulo Research Foundation"
}


def normalize_entity_name(entity_name):

    if entity_name is None or pd.isna(entity_name):
        return ""

    entity = str(entity_name).strip()

    entity = re.sub(r"\s+", " ", entity)

    entity = entity.replace("&", "and")
    
    entity = entity.replace("/", " ")
    
    entity = entity.replace("-", " ")

    entity = entity.replace(",", " ")

    entity = entity.replace("'", "")

    entity = entity.replace('"', "")

    entity = re.sub(r"\(.*?\)", "", entity)

    entity = entity.lower()

    entity = re.sub(r"\bthe\b", "", entity)

    entity = re.sub(r"\s+", " ", entity)

    entity = entity.strip(" ,.; ")

    # Check aliases BEFORE removing company suffixes
    alias = KNOWN_ALIASES.get(entity)
    if alias:
        return alias

    words = entity.split()

    if len(words) > 1 and words[-1] in CORPORATE_SUFFIXES:
        words = words[:-1]

    entity = " ".join(words)
    entity = re.sub(r"\bgrant\b.*$", "", entity, flags=re.I)

    entity = re.sub(r"\baward\b.*$", "", entity, flags=re.I)

    entity = re.sub(r"\bproject\b.*$", "", entity, flags=re.I)

    entity = re.sub(r"\bcontract\b.*$", "", entity, flags=re.I)
    entity = re.sub(r"\bagreement\b.*$", "", entity, flags=re.I)
    entity = re.sub(r"\bprogram(me)?\b.*$", "", entity, flags=re.I)
    entity = re.sub(r"\bgrant no\.?.*$", "", entity, flags=re.I)
    entity = re.sub(r"\bgrant number\b.*$", "", entity, flags=re.I)
    entity = re.sub(r"\baward number\b.*$", "", entity, flags=re.I)
    entity = re.sub(
        r"\b[A-Z]{1,6}[- ]?\d{2,}[A-Z0-9-]*\b",
        "",
        entity,
        flags=re.I
    )

    entity = re.sub(r"\s+", " ", entity)
    entity = entity.strip()
    return entity


def regex_lookup(entity):

    entity = entity.lower()

    if any(re.search(p, entity) for p in _FOUNDATION_PATTERNS):
        return "Foundation"

    if any(re.search(p, entity) for p in _UNIVERSITY_PATTERNS):
        return "University"

    if any(re.search(p, entity) for p in _GOVERNMENT_PATTERNS):
        return "Government"

    if any(re.search(p, entity) for p in _COMPANY_PATTERNS):
        return "Company"

    return None


@lru_cache(maxsize=1000)
def categorize_funding_source(entity_name):
    if not entity_name or pd.isna(entity_name):
        return "Unknown"

    registry_entity = re.sub(r"\s+", " ", str(entity_name).strip())
    entity = normalize_entity_name(entity_name)

    result = check_government_databases(entity)
    if result != "Unknown":
        return result

    pattern_category = regex_lookup(entity)
    registry_lookups = {
        "Foundation": (check_propublica_nonprofit_api, check_globalgiving_api, check_ror_api),
        "University": (check_ror_api, check_hipo_universities_api, check_college_scorecard_api),
        "Company": (check_companies_house_api, check_sec_edgar_api, check_opencorporates_api),
        "Government": (
            check_govuk_organisations_api,
            check_australia_gov_directory_api,
            check_wikidata_sparql_api,
        ),
    }

    for lookup in registry_lookups.get(pattern_category, ()):
        result = lookup(entity if lookup is check_opencorporates_api else registry_entity)
        if result != "Unknown":
            return result

    if pattern_category:
        return pattern_category

    for lookup in (check_ror_api, check_wikidata_sparql_api):
        result = lookup(registry_entity)
        if result != "Unknown":
            return result

    result = check_wikipedia_api(entity)
    if result != "Unknown":
        return result

    return "Unknown"


def _registry_name(value):
    """Normalize punctuation and whitespace without removing legal name words."""
    text = str(value or "").casefold().replace("&", "and")
    return re.sub(r"[^\w]+", " ", text, flags=re.UNICODE).strip()


def _registry_name_matches(query, candidate):
    query_name = _registry_name(query)
    candidate_name = _registry_name(candidate)
    return bool(query_name and candidate_name and fuzz.ratio(query_name, candidate_name) >= 97)


def _registry_get(url, *, params=None, headers=None, auth=None):
    try:
        response = requests.get(
            url,
            params=params,
            headers=headers,
            auth=auth,
            timeout=5,
        )
        if response.status_code != 200:
            return None
        return response.json()
    except (requests.RequestException, ValueError, TypeError) as exc:
        logger.debug("Organization registry lookup failed for %s: %s", url, exc)
        return None


@lru_cache(maxsize=1000)
def check_propublica_nonprofit_api(entity_name):
    """Use IRS nonprofit records; only classify clear foundation records."""
    data = _registry_get(
        "https://projects.propublica.org/nonprofits/api/v2/search.json",
        params={"q": entity_name, "page": 0},
    )
    if not isinstance(data, dict):
        return "Unknown"

    for organization in data.get("organizations", []):
        name = organization.get("name", "")
        if not _registry_name_matches(entity_name, name):
            continue
        ntee_code = str(organization.get("ntee_code", "")).upper()
        foundation_name = re.search(r"\b(foundation|trust|fund)\b", name, re.I)
        if ntee_code.startswith("T") or foundation_name:
            return "Foundation"
    return "Unknown"


@lru_cache(maxsize=1)
def _load_globalgiving_organization_names():
    """Load GlobalGiving's nonprofit directory, refreshing its local cache weekly."""
    cache_path = str(_registry_cache_path("globalgiving_organizations.json"))
    cached_names = []
    try:
        if os.path.exists(cache_path):
            with open(cache_path, "r", encoding="utf-8") as cache_file:
                cached_names = json.load(cache_file)
            if time.time() - os.path.getmtime(cache_path) < 7 * 24 * 60 * 60:
                return cached_names if isinstance(cached_names, list) else []
    except (OSError, json.JSONDecodeError):
        cached_names = []

    api_key = os.environ.get("GLOBALGIVING_API_KEY")
    if not api_key:
        return cached_names if isinstance(cached_names, list) else []

    try:
        response = requests.get(
            "https://api.globalgiving.org/api/public/orgservice/all/organizations/download",
            params={"api_key": api_key},
            headers={"Accept": "application/json"},
            timeout=10,
        )
        if response.status_code != 200:
            return cached_names if isinstance(cached_names, list) else []

        payload = response.json()
        download_url = payload.get("download", {}).get("url") or payload.get("url")
        if not isinstance(download_url, str) or not download_url.strip():
            return cached_names if isinstance(cached_names, list) else []

        download_response = requests.get(download_url, timeout=30)
        download_response.raise_for_status()
        root = ET.fromstring(download_response.content)
        names = []
        for organization in root.iter():
            if organization.tag.rsplit("}", 1)[-1] != "organization":
                continue
            name = next(
                (
                    child.text.strip()
                    for child in organization
                    if child.tag.rsplit("}", 1)[-1] == "name" and child.text and child.text.strip()
                ),
                None,
            )
            if name:
                names.append(name)

        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as cache_file:
            json.dump(names, cache_file, ensure_ascii=False)
        return names
    except (requests.RequestException, ValueError, ET.ParseError, OSError) as exc:
        logger.debug("GlobalGiving organization lookup failed: %s", exc)
        return cached_names if isinstance(cached_names, list) else []


@lru_cache(maxsize=1000)
def check_globalgiving_api(entity_name):
    """Match a source against GlobalGiving's registered nonprofit directory."""
    if any(_registry_name_matches(entity_name, name) for name in _load_globalgiving_organization_names()):
        return "Foundation"
    return "Unknown"


@lru_cache(maxsize=1000)
def check_ror_api(entity_name):
    """Classify exact ROR organization matches by their registered types."""
    data = _registry_get(
        "https://api.ror.org/v2/organizations",
        params={"query": entity_name, "page": 1},
    )
    if not isinstance(data, dict):
        return "Unknown"

    matches = []
    for organization in data.get("items", []):
        names = [entry.get("value", "") for entry in organization.get("names", [])]
        if any(_registry_name_matches(entity_name, name) for name in names):
            matches.append(organization)

    category_priority = (
        ("education", "University"),
        ("government", "Government"),
        ("company", "Company"),
    )
    for organization in matches:
        types = set(organization.get("types", []))
        for ror_type, category in category_priority:
            if ror_type in types:
                return category
        preferred_name = next(
            (name.get("value", "") for name in organization.get("names", []) if "ror_display" in name.get("types", [])),
            entity_name,
        )
        if "nonprofit" in types and re.search(r"\b(foundation|trust|fund)\b", preferred_name, re.I):
            return "Foundation"
    return "Unknown"


@lru_cache(maxsize=1000)
def check_hipo_universities_api(entity_name):
    """Use the Hipo open-data university list as a university-only confirmation."""
    data = _registry_get(
        "https://universities.hipolabs.com/search",
        params={"name": entity_name},
    )
    if isinstance(data, list) and any(
        _registry_name_matches(entity_name, item.get("name", "")) for item in data
    ):
        return "University"
    return "Unknown"


@lru_cache(maxsize=1000)
def check_college_scorecard_api(entity_name):
    """Use College Scorecard when a data.gov API key is configured."""
    api_key = os.environ.get("COLLEGE_SCORECARD_API_KEY")
    if not api_key:
        return "Unknown"

    data = _registry_get(
        "https://api.data.gov/ed/collegescorecard/v1/schools",
        params={
            "school.name": entity_name,
            "fields": "school.name,school.type",
            "per_page": 10,
            "api_key": api_key,
        },
    )
    if isinstance(data, dict) and any(
        _registry_name_matches(entity_name, school.get("school", {}).get("name", ""))
        for school in data.get("results", [])
    ):
        return "University"
    return "Unknown"


@lru_cache(maxsize=1000)
def check_companies_house_api(entity_name):
    """Use the UK Companies House search API when its key is configured."""
    api_key = os.environ.get("COMPANIES_HOUSE_API_KEY")
    if not api_key:
        return "Unknown"

    data = _registry_get(
        "https://api.company-information.service.gov.uk/search/companies",
        params={"q": entity_name, "items_per_page": 10},
        auth=(api_key, ""),
    )
    if isinstance(data, dict) and any(
        _registry_name_matches(entity_name, item.get("title", ""))
        for item in data.get("items", [])
    ):
        return "Company"
    return "Unknown"


@lru_cache(maxsize=1)
def _load_sec_company_tickers():
    user_agent = os.environ.get("SEC_USER_AGENT", "").strip()
    if not user_agent:
        return []
    data = _registry_get(
        "https://www.sec.gov/files/company_tickers.json",
        headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
    )
    return list(data.values()) if isinstance(data, dict) else []


@lru_cache(maxsize=1000)
def check_sec_edgar_api(entity_name):
    """Match against SEC registrants; set SEC_USER_AGENT per SEC guidance."""
    if any(_registry_name_matches(entity_name, item.get("title", "")) for item in _load_sec_company_tickers()):
        return "Company"
    return "Unknown"


@lru_cache(maxsize=1000)
def check_govuk_organisations_api(entity_name):
    """Check the GOV.UK organisation record identified by its title slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(entity_name).casefold()).strip("-")
    if not slug:
        return "Unknown"
    data = _registry_get(f"https://www.gov.uk/api/organisations/{slug}")
    if not isinstance(data, dict) or not _registry_name_matches(entity_name, data.get("title", "")):
        return "Unknown"
    org_format = str(data.get("format", "")).casefold()
    if any(token in org_format for token in ("department", "agency", "public body", "government")):
        return "Government"
    return "Unknown"


@lru_cache(maxsize=1)
def _load_australia_gov_organizations():
    """Load and cache data.gov.au publisher organizations for one week."""
    cache_path = str(_registry_cache_path("australia_gov_organizations.json"))
    cached_organizations = []
    try:
        if os.path.exists(cache_path):
            with open(cache_path, "r", encoding="utf-8") as cache_file:
                cached_organizations = json.load(cache_file)
            if time.time() - os.path.getmtime(cache_path) < 7 * 24 * 60 * 60:
                return cached_organizations if isinstance(cached_organizations, list) else []
    except (OSError, json.JSONDecodeError):
        cached_organizations = []

    data = _registry_get(
        "https://data.gov.au/data/api/3/action/organization_list",
        params={"all_fields": "true"},
    )
    organizations = data.get("result", []) if isinstance(data, dict) else []
    if not isinstance(organizations, list):
        return cached_organizations if isinstance(cached_organizations, list) else []

    compact = [
        {
            "title": organization.get("title", ""),
            "name": organization.get("name", ""),
            "description": organization.get("description", ""),
        }
        for organization in organizations
        if isinstance(organization, dict)
    ]
    try:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as cache_file:
            json.dump(compact, cache_file, ensure_ascii=False)
    except OSError as exc:
        logger.debug("Could not cache data.gov.au organizations: %s", exc)
    return compact


@lru_cache(maxsize=1000)
def check_australia_gov_directory_api(entity_name):
    """Match Australian government data publishers by exact organization name."""
    for organization in _load_australia_gov_organizations():
        candidate_names = (organization.get("title", ""), organization.get("name", ""))
        if not any(_registry_name_matches(entity_name, name) for name in candidate_names):
            continue
        slug = str(organization.get("name", "")).casefold()
        if "government" in slug:
            return "Government"
    return "Unknown"


@lru_cache(maxsize=1000)
def check_wikidata_sparql_api(entity_name):
    """Use exact English labels in Wikidata's public SPARQL endpoint."""
    escaped_name = json.dumps(str(entity_name), ensure_ascii=True)
    query = f'''SELECT DISTINCT ?category WHERE {{
      VALUES (?class ?category) {{
        (wd:Q3918 "University")
        (wd:Q157031 "Foundation")
        (wd:Q327333 "Government")
        (wd:Q192350 "Government")
      }}
      ?item wdt:P31/wdt:P279* ?class;
            rdfs:label ?label.
      FILTER(LANG(?label) = "en" && LCASE(STR(?label)) = LCASE({escaped_name}))
    }}
    LIMIT 5'''
    data = _registry_get(
        "https://query.wikidata.org/sparql",
        params={"query": query, "format": "json"},
        headers={
            "Accept": "application/sparql-results+json",
            "User-Agent": "ChemNet Classification Tool (Python requests)",
        },
    )
    bindings = data.get("results", {}).get("bindings", []) if isinstance(data, dict) else []
    categories = [binding.get("category", {}).get("value") for binding in bindings]
    for category in ("University", "Government", "Foundation"):
        if category in categories:
            return category
    return "Unknown"


@lru_cache(maxsize=1000)
def check_opencorporates_api(entity_name):

    try:

        url = "https://api.opencorporates.com/v0.4/companies/search"

        response = requests.get(
            url,
            params={
                "q": entity_name,
                "limit": 5,
                "order": "score",
                "format": "json"
            },
            timeout=10
        )

        if response.status_code != 200:
            return "Unknown"

        results = response.json().get("results", {}).get("companies", [])

        entity = normalize_entity_name(entity_name)

        for result in results:

            company = result.get("company", {})

            company_name = normalize_entity_name(
                company.get("name", "")
            )

            if fuzz.ratio(company_name, entity) < 92:
                continue

            company_type = (
                company.get("company_type", "")
                .lower()
            )

            if any(x in company_type for x in [
                "non-profit",
                "nonprofit",
                "foundation",
                "charity"
            ]):
                return "Foundation"

            return "Company"

    except Exception as e:

        print(f"OpenCorporates API error for {entity_name}: {e}")

    finally:

        time.sleep(0.2)

    return "Unknown"


@lru_cache(maxsize=1000)
def check_wikipedia_api(entity_name):
    global _WIKIPEDIA_UNAVAILABLE
    if _WIKIPEDIA_UNAVAILABLE:
        return "Unknown"

    try:
        search_url = "https://en.wikipedia.org/api/rest_v1/page/summary/"
        entity_encoded = entity_name.replace(" ", "_")

        response = requests.get(
            f"{search_url}{entity_encoded}",
            timeout=10
        )

        if response.status_code != 200:
            return "Unknown"

        data = response.json()

        summary = (
            data.get("title", "") +
            " " +
            data.get("extract", "")
        ).lower()



        #
        # Universities
        #

        if (
            "university" in summary or
            "college" in summary or
            "higher education" in summary or
            "medical school" in summary
        ):
            return "University"

        #
        # Government agencies
        #

        if (
            "government agency" in summary or
            "federal agency" in summary or
            "government department" in summary or
            "department of" in summary or
            "ministry of" in summary or
            "government of" in summary or
            "public agency" in summary
        ):
            return "Government"

        #
        # Foundations / charities
        #

        if (
            "charitable foundation" in summary or
            "charity" in summary or
            "philanthropic" in summary or
            "nonprofit organization" in summary or
            "non-profit organization" in summary
        ):
            return "Foundation"

        #
        # Companies
        #

        if (
            "public company" in summary or
            "private company" in summary or
            "corporation" in summary or
            "multinational" in summary or
            "manufacturer" in summary or
            "pharmaceutical company" in summary or
            "biotechnology company" in summary
        ):
            return "Company"

    except requests.ConnectionError as exc:
        _WIKIPEDIA_UNAVAILABLE = True
        logger.warning("Wikipedia lookup unavailable; skipping further attempts: %s", exc)
    except Exception as exc:
        logger.debug("Wikipedia lookup failed for %s: %s", entity_name, exc)
    finally:
        time.sleep(0.2)
    return "Unknown"


def check_government_databases(entity_name):
    entity_lower = normalize_entity_name(entity_name)

    us_government = {
        'national science foundation': 'Government',
        'national institutes of health': 'Government',
        'department of energy': 'Government',
        'department of defense': 'Government',
        'environmental protection agency': 'Government',
        'nasa': 'Government',
        'nih': 'Government',
        'nsf': 'Government',
        'doe': 'Government',
        'dod': 'Government',
        'epa': 'Government',
        'cdc': 'Government',
        'fda': 'Government',
        "national cancer institute" : 'Government',
        "national institute on aging" : 'Government',
        "national institute of allergy and infectious diseases" : 'Government',
        "national institute of general medical sciences": 'Government',
        "uk research and innovation" : 'Government',
        "medical research council" : 'Government',
        "european research council" : 'Government',
        "australian research council" : 'Government',
        "canadian institutes of health research" : 'Government',
        "national natural science foundation of china":"Government",
        "german research foundation":"Government",
        "french national centre for scientific research":"Government",
        "french national institute of health and medical research":"Government",
        "japan society for the promotion of science":"Government",
        "national health and medical research council":"Government",
        "engineering and physical sciences research council":"Government",
        "biotechnology and biological sciences research council":"Government",
        "economic and social research council":"Government",
        "natural sciences and engineering research council":"Government",
        "social sciences and humanities research council":"Government",
        "academy of finland":"Government",
        "swedish research council":"Government",
        "research council of norway":"Government",
        "irish research council":"Government",
        "national research foundation of korea":"Government",
        "national research foundation":"Government",
        "scientific and technological research council of turkey":"Government",
        "consejo nacional de investigaciones cientificas y tecnicas":"Government",
        "national council for scientific and technological development":"Government",
    }
    for agency, classification in us_government.items():
        if agency in entity_lower:
            return classification
    government_patterns = [
        r'\b(u\.?s\.?|united states)\s+(department|agency|office)\b',
        r'\bnational\s+(institute|institutes|center|centers|laboratory|laboratories)\b',
        r'\bministry\s+of\b',
        r'\bscience\s+foundation\b',
        r'\bresearch\s+council\b',
        r'\bpublic\s+health\s+service\b',
    ]

    if any(re.search(pattern, entity_lower) for pattern in government_patterns):
            return 'Government'
    
    return 'Unknown'


def clear_funding_source_caches():
    """Clear cached classifications and registry results before a retry run."""
    global _WIKIPEDIA_UNAVAILABLE
    _WIKIPEDIA_UNAVAILABLE = False
    cached_lookups = (
        categorize_funding_source,
        check_propublica_nonprofit_api,
        _load_globalgiving_organization_names,
        check_globalgiving_api,
        check_ror_api,
        check_hipo_universities_api,
        check_college_scorecard_api,
        check_companies_house_api,
        _load_sec_company_tickers,
        check_sec_edgar_api,
        check_govuk_organisations_api,
        _load_australia_gov_organizations,
        check_australia_gov_directory_api,
        check_wikidata_sparql_api,
        check_opencorporates_api,
        check_wikipedia_api,
    )
    for lookup in cached_lookups:
        lookup.cache_clear()
