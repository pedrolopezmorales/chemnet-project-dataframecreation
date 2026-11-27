import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from chemnet_data_pipeline.classification import (
    categorize_funding_source,
    check_australia_gov_directory_api,
    check_ror_api,
    normalize_entity_name,
)
from chemnet_data_pipeline.classification_updates import (
    add_chemical_relationships_to_classifications,
    apply_classification_updates,
    parse_classification_updates,
    update_classifications_from_companies,
)
from chemnet_data_pipeline.pipeline import reclassify_unknown_funding_sources


class FundingSourceClassificationTests(unittest.TestCase):
    def test_company_roles_join_by_company_id_and_preserve_categories(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            companies = root / "companies.csv"
            companies.write_text("company_id,company_name\nc1,3M CO\nc2,ACME INC\nc3,ACME LLC\nc4,City Water\n", encoding="utf-8")
            relations = root / "relations.csv"
            relations.write_text(
                "company_id,relation_type,data_source\n"
                "c1,importer,CDR\nc1,importer,CDR\nc1,tri_reporter,TRI\n"
                "c2,manufacturer,CDR\nc3,importer,CDR\nc4,tri_reporter,TRI\n",
                encoding="utf-8",
            )
            destination = root / "classifications.json"
            original = {"3m": "Company", "acme": "Company", "city water": "Government", "other": "Unknown"}
            destination.write_text(json.dumps(original), encoding="utf-8")
            preview = add_chemical_relationships_to_classifications(companies, relations, destination, dry_run=True)
            self.assertEqual(preview["updated"], ["3m"])
            self.assertEqual(preview["ambiguous"], ["acme"])
            self.assertEqual(json.loads(destination.read_text(encoding="utf-8")), original)
            result = add_chemical_relationships_to_classifications(companies, relations, destination)
            data = json.loads(destination.read_text(encoding="utf-8"))
            self.assertEqual(data["3m"]["category"], "Company")
            self.assertEqual(data["3m"]["chemical_relationships"], [
                {"relation_type": "importer", "company_id": "c1", "data_source": "CDR", "record_count": 2},
                {"relation_type": "tri_reporter", "company_id": "c1", "data_source": "TRI", "record_count": 1},
            ])
            self.assertEqual(data["acme"], "Company")
            self.assertEqual(data["city water"], "Government")
            self.assertEqual(json.loads(result["backup"].read_text(encoding="utf-8")), original)
            self.assertEqual(add_chemical_relationships_to_classifications(companies, relations, destination)["updated"], [])

    def test_reviewed_updates_preserve_chemical_relationships(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            updates = root / "updates.txt"
            destination = root / "classifications.json"
            updates.write_text("Example => Government\n", encoding="utf-8")
            destination.write_text(json.dumps({"Example": {
                "category": "Company", "chemical_relationships": [{"relation_type": "importer"}]
            }}), encoding="utf-8")
            summary = apply_classification_updates(updates, destination)
            entry = json.loads(destination.read_text(encoding="utf-8"))["Example"]
            self.assertEqual(summary["changed"], 1)
            self.assertEqual(entry["category"], "Government")
            self.assertEqual(entry["chemical_relationships"][0]["relation_type"], "importer")

    def test_company_csv_updates_unknowns_with_suffix_and_skips_ambiguous_names(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            companies = root / "companies.csv"
            companies.write_text(
                "company_name,chemical_relationship\n3M CO,TRI reporter\n"
                "Acme Inc,manufacturer\nAcme LLC,importer\nFirmenich Inc,manufacturer\n"
                "Existing Co,manufacturer\nExample Ltd,manufacturer\nCity Water Services,TRI reporter\n"
                "Example-Agency,TRI reporter\n",
                encoding="utf-8",
            )
            destination = root / "classifications.json"
            original = {"3m": "Unknown", "acme": "Unknown", "firmenich sa": "Unknown", "existing": "Government", "example ltd": "unknown", "city water services": "Unknown", "example agency": "Unknown", "other": "Unknown"}
            destination.write_text(json.dumps(original), encoding="utf-8")
            report = root / "matches.csv"
            summary = update_classifications_from_companies(companies, destination, dry_run=True, report_file=report)
            self.assertEqual(summary["changed"], 3)
            self.assertEqual(summary["ambiguous"], 1)
            self.assertEqual(summary["review"], 1)
            self.assertEqual(json.loads(destination.read_text(encoding="utf-8")), original)
            self.assertFalse(report.exists())
            update_classifications_from_companies(companies, destination, report_file=report)
            updated = json.loads(destination.read_text(encoding="utf-8"))
            self.assertEqual(updated["3m"], "Company")
            self.assertEqual(updated["example ltd"], "Company")
            self.assertEqual(updated["acme"], "Unknown")
            self.assertEqual(updated["firmenich sa"], "Unknown")
            self.assertEqual(updated["city water services"], "Company")
            self.assertEqual(updated["example agency"], "Unknown")
            self.assertEqual(updated["existing"], "Government")
            self.assertEqual(json.loads(destination.with_suffix(".json.bak").read_text(encoding="utf-8")), original)
            self.assertIn("ambiguous", report.read_text(encoding="utf-8"))

    def test_local_aliases_and_heuristics_remain_available(self):
        self.assertEqual(categorize_funding_source("National Institutes of Health"), "Government")
        self.assertEqual(normalize_entity_name("Acme Inc."), "acme")

    def test_australian_directory_requires_exact_name_and_government_slug(self):
        records = [
            {
                "title": "Example Department",
                "name": "example-department-government",
                "description": "Public services",
            },
            {
                "title": "Mixed Publisher",
                "name": "mixed-publisher",
                "description": "Government support",
            },
        ]
        with patch(
            "chemnet_data_pipeline.classification._load_australia_gov_organizations",
            return_value=records,
        ):
            self.assertEqual(check_australia_gov_directory_api("Example Department"), "Government")
            self.assertEqual(check_australia_gov_directory_api("Mixed Publisher"), "Unknown")

    def test_ror_lookup_uses_supported_pagination_parameters(self):
        payload = {
            "items": [
                {
                    "names": [{"value": "Aarhus University"}],
                    "types": ["education"],
                }
            ]
        }
        with patch(
            "chemnet_data_pipeline.classification._registry_get",
            return_value=payload,
        ) as registry_get:
            self.assertEqual(check_ror_api("Aarhus University"), "University")
        self.assertEqual(
            registry_get.call_args.kwargs["params"],
            {"query": "Aarhus University", "page": 1},
        )

    def test_reviewed_updates_validate_and_apply_atomically_in_dry_run(self):
        updates, errors = parse_classification_updates(
            '"New Foundation": "Foundation",\nAgency => Government\nBad => Invalid\n'
        )
        self.assertEqual(
            updates,
            {"New Foundation": "Foundation", "Agency": "Government"},
        )
        self.assertEqual(len(errors), 1)

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            updates_file = root / "updates.txt"
            classifications_file = root / "classifications.json"
            updates_file.write_text("New Company => Company\n", encoding="utf-8")
            classifications_file.write_text(
                json.dumps({"Existing": "Unknown"}), encoding="utf-8"
            )

            summary = apply_classification_updates(
                updates_file, classifications_file, dry_run=True
            )
            self.assertEqual(summary["added"], 1)
            self.assertEqual(
                json.loads(classifications_file.read_text(encoding="utf-8")),
                {"Existing": "Unknown"},
            )

            apply_classification_updates(updates_file, classifications_file)
            self.assertTrue(classifications_file.with_suffix(".json.bak").exists())
            self.assertEqual(
                json.loads(classifications_file.read_text(encoding="utf-8")),
                {"Existing": "Unknown", "New Company": "Company"},
            )

    def test_reclassification_retries_only_unknown_and_unlisted_sources(self):
        with TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            classifications_file = data_dir / "company_classifications.json"
            classifications_file.write_text(
                json.dumps({
                    "Known Corp": {"category": "Company", "chemical_relationships": [{"relation_type": "importer"}]},
                    "Retry Org": {"category": "Unknown", "chemical_relationships": [{"relation_type": "tri_reporter"}]},
                    "Stays Unknown": "Unknown",
                }),
                encoding="utf-8",
            )
            calls = []

            def categorize(name):
                calls.append(name)
                return {
                    "Retry Org": "Foundation",
                    "Stays Unknown": "Unknown",
                    "New Org": "University",
                }[name]

            helpers = SimpleNamespace(
                no_dup_comp=["Known Corp", "Retry Org", "Stays Unknown", "New Org"],
                categorize_funding_source=categorize,
            )
            summary = reclassify_unknown_funding_sources(data_dir, helpers=helpers)
            output_file = data_dir / "company_classifications_reclassified.json"
            saved = json.loads(output_file.read_text(encoding="utf-8"))

            self.assertEqual(calls, ["New Org", "Retry Org", "Stays Unknown"])
            self.assertEqual(
                json.loads(classifications_file.read_text(encoding="utf-8")),
                {
                    "Known Corp": {"category": "Company", "chemical_relationships": [{"relation_type": "importer"}]},
                    "Retry Org": {"category": "Unknown", "chemical_relationships": [{"relation_type": "tri_reporter"}]},
                    "Stays Unknown": "Unknown",
                },
            )
            self.assertEqual(saved["Known Corp"]["category"], "Company")
            self.assertEqual(saved["Retry Org"]["category"], "Foundation")
            self.assertEqual(saved["Retry Org"]["chemical_relationships"][0]["relation_type"], "tri_reporter")
            self.assertEqual(saved["Stays Unknown"], "Unknown")
            self.assertEqual(saved["New Org"], "University")
            self.assertEqual(summary["checked"], 3)
            self.assertEqual(summary["resolved"], 2)
            self.assertEqual(summary["changed_this_run"], 2)
            self.assertEqual(summary["changed_total"], 2)
            self.assertEqual(summary["still_unknown"], 1)

            calls.clear()
            resumed = reclassify_unknown_funding_sources(data_dir, helpers=helpers)
            self.assertEqual(calls, [])
            self.assertEqual(resumed["checked_total"], 3)
            self.assertEqual(resumed["changed_this_run"], 0)
            self.assertEqual(resumed["changed_total"], 2)


if __name__ == "__main__":
    unittest.main()