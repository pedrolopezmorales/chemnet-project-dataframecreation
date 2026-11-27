"""Build a company-level chemical industry dataset from downloaded CSV sources."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

SOURCE_RECORD_COLUMNS = [
    "company_id",
    "company_name",
    "chemical_relationship",
    "parent_company",
    "chemical_name",
    "chemical_identifier",
    "identifier_type",
    "activity_type",
    "industrial_operation",
    "consumer_category",
    "industry_code",
    "industry_description",
    "volume_or_capacity",
    "volume_unit",
    "country",
    "region",
    "city",
    "postal_code",
    "website",
    "site_name",
    "source_name",
    "source_record_id",
    "source_url",
    "facility_id",
    "relation_mode",
    "default_relation_type",
]

COMPANY_COLUMNS = [
    "company_name",
    "chemical_relationship",
    "company_id",
    "normalized_name",
    "company_ids",
    "parent_companies",
    "chemical_names",
    "chemical_identifiers",
    "industry_codes",
    "industry_descriptions",
    "countries",
    "regions",
    "cities",
    "postal_codes",
    "websites",
    "sources",
    "source_record_ids",
    "source_urls",
    "source_record_count",
]

COMPANY_MASTER_COLUMNS = [
    "company_id",
    "normalized_name",
    "company_name",
    "parent_company",
    "site_countries",
    "industry_codes",
    "company_ids",
    "sources",
    "source_record_count",
]

CHEMICAL_COLUMNS = [
    "chemical_key",
    "cas_rn",
    "chemical_name",
    "alternate_names",
    "identifier_type",
    "other_identifiers",
    "inchikey",
    "category",
    "sources",
]

COMPANY_CHEMICAL_RELATION_COLUMNS = [
    "company_id",
    "chemical_key",
    "cas_rn",
    "chemical_name",
    "relation_type",
    "relation_detail",
    "site_name",
    "site_location",
    "facility_id",
    "volume_or_capacity",
    "volume_unit",
    "data_source",
    "source_record_id",
    "source_url",
]

_COLUMN_ALIASES = {
    "company_name": (
        "company_name",
        "company",
        "name",
        "organization_name",
        "organization",
        "standardized_parent_company_name",
        "standard_parent_co_name",
        "facility_name",
        "primary_name",
        "legal_name",
        "entity_name",
        "submitter_name",
        "owner_name",
    ),
    "company_id": (
        "company_id",
        "lei",
        "lei_code",
        "duns",
        "business_number",
        "parent_co_db_num",
        "domestic_pc_dun_bradstreet_number",
    ),
    "parent_company": (
        "parent_company",
        "parent_company_name",
        "parent_name",
        "parent_co_name",
        "foreign_parent_company_name",
        "standard_foreign_parent_co_name",
    ),
    "chemical_relationship": (
        "chemical_relationship",
        "relationship",
        "business_activity",
        "activity_type",
        "activity",
    ),
    "industry_description": (
        "industry_description",
        "naics_description",
        "naics_desc",
        "sector_description",
        "industry_desc",
    ),
    "volume_or_capacity": (
        "volume_or_capacity",
        "production_volume",
        "reported_volume",
        "2023_pv",
    ),
    "volume_unit": ("volume_unit", "unit_of_measure", "production_volume_unit"),
    "chemical_name": ("chemical_name", "chemical", "substance_name", "substance"),
    "chemical_identifier": (
        "chemical_identifier",
        "casrn",
        "cas_number",
        "cas_no",
        "cas",
        "chemical_id",
    ),
    "identifier_type": ("identifier_type", "chemical_id_type", "cas_type"),
    "activity_type": ("activity_type", "activity", "manufacturing_activity"),
    "industrial_operation": (
        "industrial_operation",
        "industrial_type_of_process_or_use_operation",
        "process_or_use_operation",
    ),
    "consumer_category": (
        "consumer_category",
        "consumer_commercial_product_category",
        "consumer_product_category",
    ),
    "chemical_category": ("chemical_category", "chemical_family"),
    "industry_code": (
        "industry_code",
        "naics_code",
        "primary_naics_code",
        "primary_naics",
        "site_naics_code_1",
        "sic_code",
    ),
    "country": ("country", "country_name", "country_code"),
    "region": ("region", "state", "state_code", "province", "territory"),
    "city": ("city", "city_name", "municipality"),
    "postal_code": ("postal_code", "zip", "zip_code", "postcode"),
    "website": ("website", "url", "company_website"),
    "site_name": ("site_name", "site", "facility_name", "primary_name"),
    "source_record_id": ("source_record_id", "record_id", "reporting_id"),
    "source_url": ("source_url", "record_url"),
    "facility_id": (
        "facility_id",
        "registry_id",
        "frs_registry_id",
        "epa_facility_registry_id",
        "frs_id",
        "trifd",
    ),
}


def _normalize_header(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    normalized = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return re.sub(r"^\d+_+", "", normalized)


def _clean(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    cleaned = re.sub(r"\s+", " ", str(value).strip())
    return "" if cleaned.casefold() in {"na", "n/a", "none", "null", "unknown", "-"} else cleaned


def _resolve_columns(
    frame: pd.DataFrame,
    mapping: dict[str, Any],
    file_path: Path,
) -> dict[str, str | None]:
    configured_columns = mapping.get("columns", {})
    if not isinstance(configured_columns, dict):
        raise ValueError(f"The columns mapping for {file_path.name} must be a JSON object")

    normalized_headers = {_normalize_header(column): str(column) for column in frame.columns}
    resolved: dict[str, str | None] = {}
    for field, aliases in _COLUMN_ALIASES.items():
        configured_header = configured_columns.get(field)
        if configured_header:
            header_key = _normalize_header(configured_header)
            if header_key not in normalized_headers:
                raise ValueError(
                    f"Configured column {configured_header!r} for {field} was not found "
                    f"in {file_path.name}"
                )
            resolved[field] = normalized_headers[header_key]
            continue
        resolved[field] = next(
            (normalized_headers[_normalize_header(alias)] for alias in aliases
             if _normalize_header(alias) in normalized_headers),
            None,
        )

    fallback_names = mapping.get("company_name_fallbacks", [])
    if not isinstance(fallback_names, list):
        raise ValueError(f"company_name_fallbacks for {file_path.name} must be a JSON list")
    fallback_columns = []
    for fallback_name in fallback_names:
        normalized_fallback = _normalize_header(fallback_name)
        if normalized_fallback not in normalized_headers:
            raise ValueError(
                f"Configured company-name fallback {fallback_name!r} was not found "
                f"in {file_path.name}"
            )
        fallback_columns.append(normalized_headers[normalized_fallback])
    resolved["_company_name_fallbacks"] = fallback_columns

    company_header = configured_columns.get("company_name")
    if not resolved["company_name"] and not fallback_columns:
        raise ValueError(
            f"No company-name column found in {file_path.name}; configure "
            "columns.company_name in column_mappings.json"
        )
    if company_header:
        resolved["company_name"] = normalized_headers[_normalize_header(company_header)]
    return resolved


def _relationship_from_industry_code(code: str, description: str = "") -> str:
    codes = _normalize_industry_codes(code)
    digits = re.sub(r"\D", "", codes.split(";", 1)[0])
    description_text = description.casefold()
    if digits.startswith("325"):
        return "Chemical manufacturing (NAICS 325)"
    if digits.startswith("4246"):
        return "Chemical wholesale/distribution (NAICS 4246)"
    chemical_context = any(
        term in description_text
        for term in ("chemical", "chemistry", "environmental", "analytical", "toxicology", "materials")
    )
    if digits.startswith("541380") and chemical_context:
        return "Testing laboratory (NAICS 541380)"
    if digits.startswith("54171") and chemical_context:
        return "Scientific R&D (NAICS 54171)"
    if digits.startswith(("562211", "562219")) and any(
        term in description_text for term in ("hazardous", "chemical")
    ):
        return "Hazardous/chemical waste management"
    return ""


def _normalize_industry_codes(value: str) -> str:
    text = _clean(value)
    matches = re.findall(r"(?<!\d)\d{2,6}(?!\d)", text)
    codes = list(dict.fromkeys(matches))
    return "; ".join(codes) if codes else text


def _unique_values(records: list[dict[str, str]], field: str) -> str:
    values = {record[field].strip() for record in records if record[field].strip()}
    return "; ".join(sorted(values, key=str.casefold))


def _company_key(record: dict[str, str]) -> str:
    if record["company_id"]:
        identifier = re.sub(r"[^\w]+", "", record["company_id"], flags=re.UNICODE).casefold()
        return f"id:{identifier}"
    name = unicodedata.normalize("NFKC", record["company_name"]).casefold()
    name = re.sub(r"[^\w]+", " ", name, flags=re.UNICODE).strip()
    country = unicodedata.normalize("NFKC", record["country"]).casefold().strip()
    return f"name:{name}|country:{country}"


def _stable_company_id(company_key: str) -> str:
    return company_key


def _normalized_company_name(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w]+", " ", text, flags=re.UNICODE).strip()


def _chemical_identity(record: dict[str, str]) -> tuple[str, str]:
    identifier = _clean(record.get("chemical_identifier", ""))
    identifier_type = _normalize_header(record.get("identifier_type", ""))
    if identifier and re.fullmatch(r"\d{1,7}-\d{2}-\d", identifier):
        cas_rn = identifier.replace(" ", "")
        return f"CAS:{cas_rn}", cas_rn
    if identifier:
        return f"ID:{identifier_type or 'unknown'}:{_normalize_header(identifier)}", ""
    name = _normalized_company_name(_clean(record.get("chemical_name", "")))
    return (f"NAME:{name}", "") if name else ("", "")


def _derive_relation_roles(record: dict[str, str]) -> list[tuple[str, str]]:
    """Return only roles supported by a source activity or an explicit mapping."""
    mode = record.get("relation_mode", "").strip().casefold()
    activity = _clean(record.get("activity_type", ""))
    activity_key = _normalize_header(activity)
    roles: list[tuple[str, str]] = []

    def add(role: str, detail: str = "") -> None:
        item = (role, detail)
        if item not in roles:
            roles.append(item)

    if mode in {"cdr_manufacture_import", "cdr_industrial", "cdr_consumer"}:
        if "manufacture" in activity_key:
            add("manufacturer", activity)
        if "import" in activity_key:
            add("importer", activity)
        if activity_key == "both":
            add("manufacturer", activity)
            add("importer", activity)
        if activity_key == "cbi":
            add("manufacturer_importer_activity_withheld", "CDR activity marked CBI")
        if not activity:
            add("manufacturer_importer_unspecified", "CDR reporting activity not specified")

        if mode == "cdr_industrial":
            operation = _clean(record.get("industrial_operation", ""))
            operation_key = _normalize_header(operation)
            if "processing" in operation_key:
                add("downstream_processor", operation)
            elif operation_key.startswith("use_"):
                add("downstream_user", operation)
            elif operation and "not_known" in operation_key:
                add("downstream_use_unspecified", operation)
        category = _clean(record.get("consumer_category", ""))
        category_key = _normalize_header(category)
        if category and "not_known" in category_key:
            add("downstream_consumer_unspecified", category)
        elif category and category_key != "cbi":
            add("downstream_consumer", category)
    elif mode == "tri_reporter":
        add("tri_reporter", "TRI chemical reporting; downstream role not specified")
    elif mode == "naics":
        relationship = _relationship_from_industry_code(
            record.get("industry_code", ""),
            record.get("industry_description", ""),
        ).casefold()
        if "chemical manufacturing" in relationship:
            add("manufacturer", relationship)
        elif "wholesale" in relationship:
            add("distributor", relationship)
        elif "testing laboratory" in relationship:
            add("testing_lab", relationship)
        elif "scientific r&d" in relationship:
            add("research_and_development", relationship)
        elif "waste management" in relationship:
            add("chemical_waste_management", relationship)
    else:
        relationship = _clean(record.get("chemical_relationship", ""))
        relationship_key = _normalize_header(relationship)
        if "manufacturer" in relationship_key and "import" in relationship_key:
            add("manufacturer", relationship)
            add("importer", relationship)
        elif "manufactur" in relationship_key or "producer" in relationship_key:
            add("manufacturer", relationship)
        elif "import" in relationship_key:
            add("importer", relationship)
        elif "distribut" in relationship_key or "wholesale" in relationship_key:
            add("distributor", relationship)
        elif "testing_lab" in relationship_key or "laboratory" in relationship_key:
            add("testing_lab", relationship)
        elif "research" in relationship_key or "r_and_d" in relationship_key:
            add("research_and_development", relationship)
        elif "processor" in relationship_key or "processing" in relationship_key:
            add("downstream_processor", relationship)
        elif "consumer" in relationship_key:
            add("downstream_consumer", relationship)
        else:
            default_role = _clean(record.get("default_relation_type", ""))
            if default_role:
                add(default_role, relationship or default_role)
            elif relationship:
                add("other_chemical_activity", relationship)

    return roles


def _site_location(record: dict[str, str]) -> str:
    return ", ".join(
        value
        for value in (
            _clean(record.get("city", "")),
            _clean(record.get("region", "")),
            _clean(record.get("postal_code", "")),
            _clean(record.get("country", "")),
        )
        if value
    )


def _atomic_csv(frame: pd.DataFrame, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    frame.to_csv(temporary, index=False, encoding="utf-8")
    temporary.replace(destination)


def build_chemical_company_dataset(
    data_dir: str | Path,
    *,
    raw_dir: str | Path | None = None,
    mapping_file: str | Path | None = None,
    output_file: str | Path | None = None,
    source_records_file: str | Path | None = None,
    companies_file: str | Path | None = None,
    chemicals_file: str | Path | None = None,
    relations_file: str | Path | None = None,
) -> dict[str, Any]:
    """Merge extracted source CSVs into a company list and an evidence table.

    Input files are source-specific CSVs. Optional column_mappings.json maps
    unfamiliar source headers to the canonical field names used in this module.
    """
    data_path = Path(data_dir)
    input_path = Path(raw_dir) if raw_dir else data_path / "raw"
    mapping_path = Path(mapping_file) if mapping_file else data_path / "column_mappings.json"
    company_output = Path(output_file) if output_file else data_path / "chemical_companies.csv"
    records_output = (
        Path(source_records_file)
        if source_records_file
        else data_path / "company_source_records.csv"
    )
    companies_output = Path(companies_file) if companies_file else data_path / "companies.csv"
    chemicals_output = Path(chemicals_file) if chemicals_file else data_path / "chemicals.csv"
    relations_output = Path(relations_file) if relations_file else data_path / "company_chemical_relations.csv"
    output_paths = [
        company_output.resolve(),
        records_output.resolve(),
        companies_output.resolve(),
        chemicals_output.resolve(),
        relations_output.resolve(),
    ]
    if len(set(output_paths)) != len(output_paths):
        raise ValueError("All company dataset output paths must be different")

    csv_files = sorted(input_path.glob("*.csv")) if input_path.is_dir() else []
    if not csv_files:
        raise FileNotFoundError(
            f"No extracted CSV source files found in {input_path}. Download and extract "
            "source datasets into the raw folder first."
        )

    mappings: dict[str, Any] = {}
    if mapping_path.exists():
        with mapping_path.open("r", encoding="utf-8") as source:
            mappings = json.load(source)
        if not isinstance(mappings, dict):
            raise ValueError(f"Expected a JSON object in {mapping_path}")
    mappings_by_filename = {str(name).casefold(): value for name, value in mappings.items()}

    source_records: list[dict[str, str]] = []
    skipped_rows = 0
    skipped_files = 0
    processed_files = 0
    for csv_file in csv_files:
        file_mapping = mappings_by_filename.get(csv_file.name.casefold(), {})
        if not isinstance(file_mapping, dict):
            raise ValueError(f"Mapping for {csv_file.name} must be a JSON object")
        if file_mapping.get("skip") is True:
            skipped_files += 1
            print(f"Skipped configured non-company source file: {csv_file.name}")
            continue
        configured_encoding = _clean(file_mapping.get("encoding"))
        try:
            frame = pd.read_csv(
                csv_file,
                dtype=str,
                keep_default_na=False,
                encoding=configured_encoding or "utf-8-sig",
            )
        except UnicodeDecodeError:
            if configured_encoding:
                raise
            frame = pd.read_csv(
                csv_file,
                dtype=str,
                keep_default_na=False,
                encoding="cp1252",
            )
        processed_files += 1
        resolved = _resolve_columns(frame, file_mapping, csv_file)
        source_name = _clean(file_mapping.get("source_name")) or csv_file.stem
        default_relationship = _clean(file_mapping.get("default_relationship"))
        relation_mode = _clean(file_mapping.get("relation_mode"))
        default_relation_type = _clean(file_mapping.get("default_relation_type"))
        defaults = file_mapping.get("defaults", {})
        if not isinstance(defaults, dict):
            raise ValueError(f"defaults for {csv_file.name} must be a JSON object")

        for row_number, (_, row) in enumerate(frame.iterrows(), start=1):
            company_name_columns = [
                column
                for column in [resolved["company_name"], *resolved["_company_name_fallbacks"]]
                if column
            ]
            company_name = next(
                (_clean(row[column]) for column in company_name_columns if _clean(row[column])),
                "",
            )
            if not company_name:
                skipped_rows += 1
                continue
            industry_code = (
                _normalize_industry_codes(_clean(row[resolved["industry_code"]]))
                if resolved["industry_code"]
                else ""
            )
            industry_description = (
                _clean(row[resolved["industry_description"]])
                if resolved["industry_description"]
                else ""
            )
            relationship = (
                _clean(row[resolved["chemical_relationship"]])
                if resolved["chemical_relationship"]
                else ""
            )
            relationship_prefix = _clean(file_mapping.get("relationship_prefix"))
            if relationship and relationship_prefix:
                relationship = f"{relationship_prefix}: {relationship}"
            if not relationship:
                relationship = default_relationship or _relationship_from_industry_code(
                    industry_code,
                    industry_description,
                )
            if not relationship:
                skipped_rows += 1
                continue

            record = {
                field: _clean(row[column]) if column and not field.startswith("_") else ""
                for field, column in resolved.items()
            }
            for field, value in defaults.items():
                if field in record and not record[field]:
                    record[field] = _clean(value)
            record["company_name"] = company_name
            record["chemical_relationship"] = relationship
            record["industry_code"] = industry_code
            record["industry_description"] = industry_description
            record["source_name"] = source_name
            record["relation_mode"] = relation_mode
            record["default_relation_type"] = default_relation_type
            record["source_record_id"] = record["source_record_id"] or f"{csv_file.stem}:{row_number}"
            record["source_url"] = record["source_url"] or _clean(file_mapping.get("source_url"))
            source_records.append(record)

    if not source_records:
        raise ValueError("No source rows contained a usable company name")

    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for record in source_records:
        grouped[_company_key(record)].append(record)

    companies = []
    company_master = []
    aggregate_fields = {
        "company_ids": "company_id",
        "parent_companies": "parent_company",
        "chemical_names": "chemical_name",
        "chemical_identifiers": "chemical_identifier",
        "industry_codes": "industry_code",
        "industry_descriptions": "industry_description",
        "countries": "country",
        "regions": "region",
        "cities": "city",
        "postal_codes": "postal_code",
        "websites": "website",
        "sources": "source_name",
        "source_record_ids": "source_record_id",
        "source_urls": "source_url",
    }
    for company_key in sorted(grouped):
        records = grouped[company_key]
        company_names = Counter(record["company_name"] for record in records)
        company_name = sorted(company_names, key=lambda name: (-company_names[name], name.casefold()))[0]
        normalized_name = _normalized_company_name(company_name)
        company_id = _stable_company_id(company_key)
        company = {
            "company_name": company_name,
            "chemical_relationship": _unique_values(records, "chemical_relationship"),
            "company_id": company_id,
            "normalized_name": normalized_name,
            "source_record_count": str(len(records)),
        }
        for output_field, input_field in aggregate_fields.items():
            company[output_field] = _unique_values(records, input_field)
        companies.append(company)
        company_master.append({
            "company_id": company_id,
            "normalized_name": normalized_name,
            "company_name": company_name,
            "parent_company": _unique_values(records, "parent_company"),
            "site_countries": _unique_values(records, "country"),
            "industry_codes": _unique_values(records, "industry_code"),
            "company_ids": _unique_values(records, "company_id"),
            "sources": _unique_values(records, "source_name"),
            "source_record_count": str(len(records)),
        })

    chemical_groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    relation_rows = []
    for record in source_records:
        chemical_key, cas_rn = _chemical_identity(record)
        if not chemical_key:
            continue
        chemical_groups[chemical_key].append(record)
        company_id = _stable_company_id(_company_key(record))
        for relation_type, relation_detail in _derive_relation_roles(record):
            relation_rows.append({
                "company_id": company_id,
                "chemical_key": chemical_key,
                "cas_rn": cas_rn,
                "chemical_name": _clean(record.get("chemical_name", "")),
                "relation_type": relation_type,
                "relation_detail": relation_detail,
                "site_name": _clean(record.get("site_name", "")),
                "site_location": _site_location(record),
                "facility_id": _clean(record.get("facility_id", "")),
                "volume_or_capacity": _clean(record.get("volume_or_capacity", "")),
                "volume_unit": _clean(record.get("volume_unit", "")),
                "data_source": _clean(record.get("source_name", "")),
                "source_record_id": _clean(record.get("source_record_id", "")),
                "source_url": _clean(record.get("source_url", "")),
            })

    chemical_rows = []
    for chemical_key in sorted(chemical_groups):
        records = chemical_groups[chemical_key]
        names = Counter(
            _clean(record.get("chemical_name", ""))
            for record in records
            if _clean(record.get("chemical_name", ""))
        )
        chemical_name = sorted(names, key=lambda name: (-names[name], name.casefold()))[0] if names else ""
        cas_rn = next(
            (cas for key, cas in (_chemical_identity(record) for record in records) if key == chemical_key and cas),
            "",
        )
        chemical_rows.append({
            "chemical_key": chemical_key,
            "cas_rn": cas_rn,
            "chemical_name": chemical_name,
            "alternate_names": "; ".join(name for name in sorted(names, key=str.casefold) if name != chemical_name),
            "identifier_type": _unique_values(records, "identifier_type"),
            "other_identifiers": _unique_values(
                [record for record in records if _clean(record.get("chemical_identifier", "")) != cas_rn],
                "chemical_identifier",
            ),
            "inchikey": "",
            "category": _unique_values(records, "chemical_category"),
            "sources": _unique_values(records, "source_name"),
        })

    company_frame = pd.DataFrame(companies, columns=COMPANY_COLUMNS)
    company_frame = company_frame.sort_values("company_name", key=lambda column: column.str.casefold())
    company_master_frame = pd.DataFrame(company_master, columns=COMPANY_MASTER_COLUMNS)
    company_master_frame = company_master_frame.sort_values("company_name", key=lambda column: column.str.casefold())
    chemical_frame = pd.DataFrame(chemical_rows, columns=CHEMICAL_COLUMNS)
    if not chemical_frame.empty:
        chemical_frame = chemical_frame.sort_values("chemical_name", key=lambda column: column.str.casefold())
    relation_frame = pd.DataFrame(relation_rows, columns=COMPANY_CHEMICAL_RELATION_COLUMNS)
    source_frame = pd.DataFrame(source_records, columns=SOURCE_RECORD_COLUMNS)
    _atomic_csv(company_frame, company_output)
    _atomic_csv(source_frame, records_output)
    _atomic_csv(company_master_frame, companies_output)
    _atomic_csv(chemical_frame, chemicals_output)
    _atomic_csv(relation_frame, relations_output)

    summary = {
        "source_files": processed_files,
        "source_records": len(source_records),
        "companies": len(company_frame),
        "chemicals": len(chemical_frame),
        "relations": len(relation_frame),
        "skipped_rows": skipped_rows,
        "skipped_files": skipped_files,
        "company_file": company_output,
        "source_records_file": records_output,
        "companies_file": companies_output,
        "chemicals_file": chemicals_output,
        "relations_file": relations_output,
    }
    print(
        f"Built {summary['companies']} companies from {summary['source_records']} records "
        f"from {summary['chemicals']} chemicals and {summary['relations']} relations "
        f"in {summary['source_files']} source files; skipped {summary['skipped_rows']} rows "
        f"and {summary['skipped_files']} files."
    )
    print(f"Company list: {company_output}")
    print(f"Company master: {companies_output}")
    print(f"Chemical table: {chemicals_output}")
    print(f"Company-chemical relations: {relations_output}")
    print(f"Source records: {records_output}")
    return summary
