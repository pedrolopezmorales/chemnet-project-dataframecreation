"""Utilities for applying reviewed funding-source classification updates."""

from __future__ import annotations

import json
import csv
import re
import shutil
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd


CANONICAL_CLASSIFICATIONS = {
    "government": "Government",
    "gov": "Government",
    "company": "Company",
    "corporate": "Company",
    "corp": "Company",
    "uni": "University",
    "foundation": "Foundation",
    "nonprofit": "Foundation",
    "non-profit": "Foundation",
    "charity": "Foundation",
    "unknown": "Unknown",
    "other": "Unknown",
    "not found": "Unknown",
}

JSON_STYLE_PAIR = re.compile(
    r"^[\'\"](?P<name>.+?)[\'\"]\s*:\s*[\'\"](?P<classification>.+?)[\'\"]$"
)
UNQUOTED_PAIR = re.compile(
    r"^(?P<name>[^:=\t|]+?)\s*(?::|=>|=|\t|\|)\s*(?P<classification>.+)$"
)


def classification_category(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("category", "Unknown")
    return value if isinstance(value, str) else "Unknown"


def _with_classification_category(value: Any, category: str) -> Any:
    return {**value, "category": category} if isinstance(value, dict) else category


def normalize_classification(raw: str) -> str:
    key = raw.strip().strip(",").strip().strip("\"'").lower()
    if key not in CANONICAL_CLASSIFICATIONS:
        raise ValueError(
            f"Invalid classification '{raw}'. Use Government, Company, University, Foundation, or Unknown."
        )
    return CANONICAL_CLASSIFICATIONS[key]


def parse_classification_updates(text: str) -> tuple[dict[str, str], list[str]]:
    updates: dict[str, str] = {}
    errors: list[str] = []
    stripped = text.strip()

    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            parsed_json = json.loads(stripped)
        except json.JSONDecodeError:
            parsed_json = None
        if isinstance(parsed_json, dict):
            for raw_name, raw_classification in parsed_json.items():
                if not isinstance(raw_name, str):
                    errors.append(f"JSON key is not a string: {raw_name}")
                    continue
                try:
                    updates[raw_name.strip()] = normalize_classification(str(raw_classification))
                except ValueError as exc:
                    errors.append(str(exc))
            return updates, errors

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith(("#", "//")) or line in {"{", "}"}:
            continue
        line = line.rstrip(",").strip()
        match = JSON_STYLE_PAIR.match(line) or UNQUOTED_PAIR.match(line)
        if not match:
            errors.append(f"line {line_number}: {raw_line}")
            continue
        name = match.group("name").strip().strip("\"'")
        try:
            if not name:
                raise ValueError("empty organization name")
            updates[name] = normalize_classification(match.group("classification"))
        except ValueError as exc:
            errors.append(f"line {line_number}: {exc}")
    return updates, errors


def write_classification_template(path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        '# Add one update per line. Supported formats:\n'
        '#   "Organization Name": "Government",\n'
        '#   Organization Name => Company\n'
        '#   Organization Name: University\n'
        '# Allowed classifications: Government, Company, University, Foundation, Unknown\n\n'
        '"OpenAI": "Company",\n'
        '"MIT": "University",\n'
        '"EPA": "Government",\n'
        '"Wellcome Trust": "Foundation",\n'
        '"Unclear Source": "Unknown"\n',
        encoding="utf-8",
    )
    return destination


def apply_classification_updates(
    updates_file: str | Path,
    classifications_json: str | Path,
    *,
    dry_run: bool = False,
    strict: bool = False,
    no_backup: bool = False,
) -> dict[str, Any]:
    updates_path = Path(updates_file)
    destination = Path(classifications_json)
    if not updates_path.exists():
        raise FileNotFoundError(f"Updates file not found: {updates_path}")
    if not destination.exists():
        raise FileNotFoundError(f"Classifications JSON not found: {destination}")

    updates, errors = parse_classification_updates(updates_path.read_text(encoding="utf-8"))
    if not updates:
        raise ValueError("No valid updates found in updates file.")
    if errors and strict:
        raise ValueError("Unparsable lines found in strict mode:\n" + "\n".join(errors[:10]))

    with destination.open("r", encoding="utf-8") as source:
        classifications = json.load(source)
    if not isinstance(classifications, dict):
        raise ValueError("Classifications JSON must be a single JSON object.")

    added = changed = unchanged = 0
    for name, new_classification in updates.items():
        old_classification = classifications.get(name)
        if old_classification is None:
            added += 1
        elif classification_category(old_classification) == new_classification:
            unchanged += 1
        else:
            changed += 1
        classifications[name] = _with_classification_category(old_classification, new_classification)

    summary = {
        "updates": len(updates),
        "errors": errors,
        "added": added,
        "changed": changed,
        "unchanged": unchanged,
        "path": destination,
    }
    if dry_run:
        return summary

    if not no_backup:
        shutil.copy2(destination, destination.with_suffix(".json.bak"))
    destination.write_text(
        json.dumps(classifications, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


_COMPANY_SUFFIXES = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "llc",
    "ltd", "limited", "plc", "gmbh", "ag", "sa", "bv", "nv", "lp", "kgaa",
}


def _company_name_key(name: str, *, strip_suffixes: bool = False) -> str:
    name = unicodedata.normalize("NFKC", name).casefold().replace("&", " and ")
    words = re.findall(r"[^\W_]+", name, flags=re.UNICODE)
    if strip_suffixes:
        while len(words) > 1 and words[-1] in _COMPANY_SUFFIXES:
            words.pop()
    return " ".join(words)


def update_classifications_from_companies(
    company_csv: str | Path,
    classifications_json: str | Path,
    *,
    dry_run: bool = False,
    no_backup: bool = False,
    report_file: str | Path | None = None,
) -> dict[str, Any]:
    """Classify existing unknown funding sources using conservative company-name matches."""
    destination = Path(classifications_json)
    backup_path = destination.with_suffix(".json.bak")
    if report_file is not None and Path(report_file).resolve() in {
        destination.resolve(), Path(company_csv).resolve(), backup_path.resolve()
    }:
        raise ValueError("Match report must not overwrite the input CSV, classifications JSON, or backup.")
    with destination.open(encoding="utf-8") as source:
        classifications = json.load(source)
    if not isinstance(classifications, dict) or not all(
        isinstance(name, str) and (isinstance(value, str) or (
            isinstance(value, dict) and isinstance(value.get("category"), str)
        ))
        for name, value in classifications.items()
    ):
        raise ValueError("Classifications JSON must contain string names and valid categories.")

    exact_names: dict[str, set[str]] = defaultdict(set)
    suffix_names: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    try:
        companies = pd.read_csv(company_csv, usecols=["company_name"], dtype=str, keep_default_na=False, encoding="utf-8-sig")
    except ValueError as exc:
        raise ValueError("Company CSV must contain a company_name column.") from exc
    for raw_name in companies["company_name"]:
        name = raw_name.strip()
        exact = _company_name_key(name)
        if not exact:
            continue
        exact_names[exact].add(name)
        suffix_names[_company_name_key(name, strip_suffixes=True)][exact].add(name)

    if not exact_names:
        raise ValueError("Company CSV contains no company names.")

    report: list[dict[str, str]] = []
    changed = ambiguous = review = 0
    for name, classification in classifications.items():
        if classification_category(classification).strip().casefold() != "unknown":
            continue
        exact = _company_name_key(name)
        if not exact:
            continue
        candidates = exact_names.get(exact)
        match_type = "exact"
        if not candidates:
            base = _company_name_key(name, strip_suffixes=True)
            grouped = suffix_names.get(base, {})
            if exact != base:
                grouped = {key: names for key, names in grouped.items() if key == base}
            if len(grouped) > 1:
                ambiguous += 1
                report.append({"funding_source": name, "status": "ambiguous", "match_type": "suffix", "company_names": " | ".join(sorted({item for names in grouped.values() for item in names}))})
                continue
            if not grouped:
                continue
            candidates = next(iter(grouped.values()))
            match_type = "suffix"
        case_match = any(name.strip().casefold() == candidate.casefold() for candidate in candidates)
        if not case_match and exact == _company_name_key(name, strip_suffixes=True) and all(
            _company_name_key(candidate) == _company_name_key(candidate, strip_suffixes=True)
            for candidate in candidates
        ):
            review += 1
            report.append({"funding_source": name, "status": "review", "match_type": match_type, "company_names": " | ".join(sorted(candidates))})
            continue
        classifications[name] = _with_classification_category(classification, "Company")
        changed += 1
        report.append({"funding_source": name, "status": "changed", "match_type": match_type, "company_names": " | ".join(sorted(candidates))})

    if not dry_run:
        if changed:
            if not no_backup:
                if backup_path.exists():
                    raise ValueError(f"Backup already exists: {backup_path}; move it or use --no-backup.")
                shutil.copy2(destination, backup_path)
            destination.write_text(json.dumps(classifications, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if report_file is not None:
            report_path = Path(report_file)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            with report_path.open("w", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=["funding_source", "status", "match_type", "company_names"])
                writer.writeheader()
                writer.writerows(report)
    return {"changed": changed, "ambiguous": ambiguous, "review": review, "matches": report, "path": destination}


def add_chemical_relationships_to_classifications(
    company_csv: str | Path,
    relations_csv: str | Path,
    classifications_json: str | Path,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Attach source-level role summaries to matching Company classifications."""
    destination = Path(classifications_json)
    with destination.open(encoding="utf-8") as source:
        classifications = json.load(source)
    if not isinstance(classifications, dict) or not all(
        isinstance(name, str) and (isinstance(value, str) or (
            isinstance(value, dict) and isinstance(value.get("category"), str)
        ))
        for name, value in classifications.items()
    ):
        raise ValueError("Classifications JSON must contain string names and valid categories.")

    companies = pd.read_csv(company_csv, usecols=["company_id", "company_name"], dtype=str, keep_default_na=False)
    relations = pd.read_csv(relations_csv, usecols=["company_id", "relation_type", "data_source"], dtype=str, keep_default_na=False)
    if companies.empty:
        raise ValueError("Company CSV contains no companies.")

    exact_names: dict[str, set[str]] = defaultdict(set)
    suffix_names: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for company_id, company_name in companies[["company_id", "company_name"]].itertuples(index=False, name=None):
        exact = _company_name_key(company_name)
        if exact and company_id:
            exact_names[exact].add(company_id)
            suffix_names[_company_name_key(company_name, strip_suffixes=True)][exact].add(company_id)

    relations = relations.loc[
        relations["company_id"].ne("") & relations["relation_type"].ne("")
    ]
    counts = relations.groupby(["company_id", "relation_type", "data_source"], sort=True).size()
    roles_by_company: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for (company_id, role, source), count in counts.items():
        roles_by_company[company_id].append({
            "relation_type": role,
            "company_id": company_id,
            "data_source": source,
            "record_count": int(count),
        })

    updated: list[str] = []
    ambiguous: list[str] = []
    for name, value in classifications.items():
        if classification_category(value).strip().casefold() != "company":
            continue
        exact = _company_name_key(name)
        if not exact:
            continue
        ids = exact_names.get(exact)
        if not ids:
            base = _company_name_key(name, strip_suffixes=True)
            grouped = suffix_names.get(base, {})
            if exact != base:
                grouped = {key: company_ids for key, company_ids in grouped.items() if key == base}
            if len(grouped) > 1:
                ambiguous.append(name)
                continue
            if not grouped:
                continue
            ids = next(iter(grouped.values()))

        relationships = [item for company_id in sorted(ids) for item in roles_by_company.get(company_id, [])]
        if not relationships:
            continue
        new_value = dict(value) if isinstance(value, dict) else {"category": value}
        new_value["chemical_relationships"] = relationships
        if new_value != value:
            classifications[name] = new_value
            updated.append(name)

    backup_path = destination.with_name(destination.stem + ".before_chemical_relationships.json")
    if not dry_run and updated:
        if backup_path.exists():
            raise ValueError(f"Backup already exists: {backup_path}; move it before updating.")
        shutil.copy2(destination, backup_path)
        destination.write_text(json.dumps(classifications, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"updated": updated, "ambiguous": ambiguous, "path": destination, "backup": backup_path}