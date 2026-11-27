"""Command-line entry point for ChemNet dataframe refreshes."""

import argparse
import os
from pathlib import Path

from .chemical_companies import build_chemical_company_dataset
from .pipeline import (
    DEFAULT_FILTERED_INPUT,
    create_affiliation_classifications,
    create_company_assoc_dataframe,
    create_company_classifications,
    create_filtered_main_dataframe,
    create_funding_source_category_dataframes,
    create_main_dataframe,
    reclassify_unknown_funding_sources,
)
from .classification_updates import (
    add_chemical_relationships_to_classifications,
    apply_classification_updates,
    update_classifications_from_companies,
    write_classification_template,
)
from .website_checks import check_company_websites
from .wikidata_websites import find_company_website_candidates


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and clean ChemNet dataframes.")
    parser.add_argument(
        "operation",
        choices=[
            "main",
            "filtered",
            "affiliations",
            "companies",
            "company-associations",
            "funding-tables",
            "reclassify-unknowns",
            "update-classifications",
            "update-classifications-from-companies",
            "add-chemical-relationships",
            "build-chemical-companies",
            "check-company-websites",
            "find-company-website-candidates",
        ],
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ.get("CHEMNET_DATA_DIR", Path.cwd() / "data")),
    )
    parser.add_argument("--input", help="CSV path or URL for the filtered operation")
    parser.add_argument("--updates-file", type=Path)
    parser.add_argument("--classifications-json", type=Path)
    parser.add_argument(
        "--limit",
        type=int,
        help="Maximum number of sources for reclassify-unknowns or website targets",
    )
    parser.add_argument("--output-file", type=Path, help="Comparison JSON output for reclassify-unknowns")
    parser.add_argument("--raw-dir", type=Path, help="Folder of extracted CSVs for build-chemical-companies")
    parser.add_argument("--mapping-file", type=Path, help="Per-file source column mappings for build-chemical-companies")
    parser.add_argument("--company-output", type=Path, help="Company-list CSV output for build-chemical-companies")
    parser.add_argument("--match-report", type=Path, help="Company classification match report CSV")
    parser.add_argument("--source-records-output", type=Path, help="Source-evidence CSV output for build-chemical-companies")
    parser.add_argument("--companies-file", type=Path, help="Normalized company master CSV output")
    parser.add_argument("--chemicals-file", type=Path, help="Chemical catalog CSV output")
    parser.add_argument("--relations-file", type=Path, help="Company-chemical relation CSV output")
    parser.add_argument("--website-input", type=Path, help="CSV containing company_id, company_name, and website(s)")
    parser.add_argument("--authorized-domains-file", type=Path, help="One authorized public hostname per line")
    parser.add_argument("--website-check-output", type=Path, help="Website metadata check CSV output")
    parser.add_argument("--website-delay-seconds", type=float, default=2.0)
    parser.add_argument("--website-candidates-output", type=Path, help="Wikidata candidate URL CSV output")
    parser.add_argument("--candidate-limit", type=int, default=5, help="Wikidata entity candidates per company")
    parser.add_argument("--checkpoint-interval", type=int, default=25)
    parser.add_argument("--delay-seconds", type=float, default=0.25)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--no-backup", action="store_true")
    parser.add_argument("--create-template", action="store_true")
    parser.add_argument(
        "--project-root",
        type=Path,
        help="ChemNet Django checkout, required by classification and association operations",
    )
    args = parser.parse_args()

    os.environ.setdefault("CHEMNET_DATA_DIR", str(args.data_dir.resolve()))
    if args.project_root:
        os.environ["CHEMNET_PROJECT_ROOT"] = str(args.project_root.resolve())

    if args.operation == "main":
        create_main_dataframe(data_dir=args.data_dir)
    elif args.operation == "filtered":
        create_filtered_main_dataframe(
            all_studies_csv_url=args.input or DEFAULT_FILTERED_INPUT,
            data_dir=args.data_dir,
        )
    elif args.operation == "affiliations":
        create_affiliation_classifications(data_dir=args.data_dir)
    elif args.operation == "companies":
        create_company_classifications(data_dir=args.data_dir)
    elif args.operation == "company-associations":
        create_company_assoc_dataframe(data_dir=args.data_dir)
    elif args.operation == "reclassify-unknowns":
        summary = reclassify_unknown_funding_sources(
            data_dir=args.data_dir,
            output_file=args.output_file,
            limit=args.limit,
            checkpoint_interval=args.checkpoint_interval,
            delay_seconds=args.delay_seconds,
        )
        print(
            f"Checked this run {summary['checked']} (total checked {summary['checked_total']}); "
            f"changed this run {summary['changed_this_run']}; "
            f"changed total {summary['changed_total']}; "
            f"remaining unknown {summary['remaining_unknown']}; "
            f"comparison file: {summary['path']}; checked list: {summary['checked_path']}"
        )
    elif args.operation == "update-classifications":
        updates_file = args.updates_file or args.data_dir / "company_classification_updates.txt"
        classifications_json = args.classifications_json or args.data_dir / "company_classifications.json"
        if args.create_template:
            print(f"Template created: {write_classification_template(updates_file)}")
            return
        try:
            summary = apply_classification_updates(
                updates_file,
                classifications_json,
                dry_run=args.dry_run,
                strict=args.strict,
                no_backup=args.no_backup,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))
        print(
            f"Parsed updates: {summary['updates']} valid, {len(summary['errors'])} skipped, "
            f"{summary['added']} added, {summary['changed']} changed, "
            f"{summary['unchanged']} unchanged."
        )
        for error in summary["errors"][:20]:
            print(f"Skipped: {error}")
        print("Dry run complete. No files written." if args.dry_run else f"Updated classifications: {summary['path']}")
    elif args.operation == "add-chemical-relationships":
        if not args.companies_file or not args.relations_file:
            parser.error("add-chemical-relationships requires --companies-file and --relations-file")
        try:
            summary = add_chemical_relationships_to_classifications(
                args.companies_file,
                args.relations_file,
                args.classifications_json or args.data_dir / "company_classifications.json",
                dry_run=args.dry_run,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))
        print(f"Company entries with updated roles: {len(summary['updated'])}; ambiguous skipped: {len(summary['ambiguous'])}.")
        for name in summary["updated"][:20]:
            print(f"Updated: {name}")
        for name in summary["ambiguous"][:20]:
            print(f"Ambiguous: {name}")
        print("Dry run complete. No files written." if args.dry_run else f"Classifications: {summary['path']}; backup if changed: {summary['backup']}")
    elif args.operation == "update-classifications-from-companies":
        if not args.company_output:
            parser.error("update-classifications-from-companies requires --company-output")
        try:
            summary = update_classifications_from_companies(
                args.company_output,
                args.classifications_json or args.data_dir / "company_classifications.json",
                dry_run=args.dry_run,
                no_backup=args.no_backup,
                report_file=args.match_report,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))
        print(f"Company matches: {summary['changed']}; ambiguous skipped: {summary['ambiguous']}; review needed: {summary['review']}.")
        for match in summary["matches"][:20]:
            print(f"{match['status']}: {match['funding_source']} -> {match['company_names']} ({match['match_type']})")
        print("Dry run complete. No files written." if args.dry_run else f"Updated classifications: {summary['path']}")
    elif args.operation == "build-chemical-companies":
        build_chemical_company_dataset(
            data_dir=args.data_dir,
            raw_dir=args.raw_dir,
            mapping_file=args.mapping_file,
            output_file=args.company_output,
            source_records_file=args.source_records_output,
            companies_file=args.companies_file,
            chemicals_file=args.chemicals_file,
            relations_file=args.relations_file,
        )
    elif args.operation == "check-company-websites":
        if not args.website_input or not args.authorized_domains_file:
            parser.error(
                "check-company-websites requires --website-input and --authorized-domains-file"
            )
        try:
            summary = check_company_websites(
                input_file=args.website_input,
                output_file=args.website_check_output or args.data_dir / "company_website_checks.csv",
                authorized_domains_file=args.authorized_domains_file,
                delay_seconds=args.website_delay_seconds,
                limit=args.limit if args.limit is not None else 500,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))
        print(
            f"Checked {summary['checked']} targets; fetched {summary['pages_fetched']} pages; "
            f"robots blocked {summary['robots_blocked']}; errors {summary['errors']}; "
            f"output: {summary['path']}"
        )
    elif args.operation == "find-company-website-candidates":
        if not args.website_input:
            parser.error("find-company-website-candidates requires --website-input")
        try:
            summary = find_company_website_candidates(
                input_file=args.website_input,
                output_file=args.website_candidates_output or args.data_dir / "company_website_candidates.csv",
                delay_seconds=args.website_delay_seconds,
                limit=args.limit if args.limit is not None else 100,
                candidate_limit=args.candidate_limit,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))
        print(
            f"Checked {summary['checked']} companies; candidate matches {summary['candidate_companies']}; "
            f"no match or no website {summary['no_match']}; errors {summary['errors']}; "
            f"output: {summary['path']}"
        )
    else:
        create_funding_source_category_dataframes(data_dir=args.data_dir)
