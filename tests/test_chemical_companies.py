import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from chemnet_data_pipeline.chemical_companies import build_chemical_company_dataset


class ChemicalCompanyDatasetTests(unittest.TestCase):
    def test_builds_company_rows_with_relationship_as_second_column(self):
        with TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            raw_dir = data_dir / "raw"
            raw_dir.mkdir()
            pd.DataFrame(
                {
                    "Company Name": ["Acme Chemicals", "Acme Chemicals", "Lab One", "Unrelated Factory"],
                    "Company ID": ["lei-1", "lei-1", "", ""],
                    "Relationship": ["Chemical manufacturer", "Chemical manufacturer", "", ""],
                    "Chemical Name": ["Acetone", "Toluene", "", ""],
                    "CAS Number": ["67-64-1", "108-88-3", "", ""],
                    "NAICS Code": ["325", "325", "541380", "311"],
                    "Industry Description": [
                        "",
                        "",
                        "Environmental Chemical Testing Laboratories",
                        "Food Manufacturing",
                    ],
                    "Country": ["US", "US", "US", "US"],
                }
            ).to_csv(raw_dir / "sample.csv", index=False)

            summary = build_chemical_company_dataset(data_dir)
            companies = pd.read_csv(summary["company_file"], keep_default_na=False)
            records = pd.read_csv(summary["source_records_file"], keep_default_na=False)

            self.assertEqual(list(companies.columns[:2]), ["company_name", "chemical_relationship"])
            self.assertEqual(len(companies), 2)
            acme = companies.loc[companies["company_name"] == "Acme Chemicals"].iloc[0]
            lab = companies.loc[companies["company_name"] == "Lab One"].iloc[0]
            self.assertEqual(acme["chemical_names"], "Acetone; Toluene")
            self.assertEqual(acme["chemical_identifiers"], "108-88-3; 67-64-1")
            self.assertEqual(lab["chemical_relationship"], "Testing laboratory (NAICS 541380)")
            self.assertEqual(len(records), 3)
            self.assertEqual(summary["companies"], 2)
            self.assertEqual(summary["skipped_rows"], 1)

    def test_column_mapping_and_default_relationship(self):
        with TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            raw_dir = data_dir / "raw"
            raw_dir.mkdir()
            pd.DataFrame({"Legal Entity": ["Global Chem"], "CASRN": ["64-17-5"]}).to_csv(
                raw_dir / "global.csv", index=False
            )
            (data_dir / "column_mappings.json").write_text(
                json.dumps({
                    "global.csv": {
                        "source_name": "Example global registry",
                        "default_relationship": "Chemical manufacturer/importer",
                        "columns": {
                            "company_name": "Legal Entity",
                            "chemical_identifier": "CASRN",
                        },
                    }
                }),
                encoding="utf-8",
            )

            summary = build_chemical_company_dataset(data_dir)
            companies = pd.read_csv(summary["company_file"], keep_default_na=False)
            self.assertEqual(companies.iloc[0]["chemical_relationship"], "Chemical manufacturer/importer")
            self.assertEqual(companies.iloc[0]["sources"], "Example global registry")
            self.assertEqual(companies.iloc[0]["chemical_identifiers"], "64-17-5")

    def test_requires_extracted_csv_sources(self):
        with TemporaryDirectory() as temp_dir:
            with self.assertRaises(FileNotFoundError):
                build_chemical_company_dataset(temp_dir)

    def test_supports_legacy_encoding_name_fallbacks_defaults_and_skipped_files(self):
        with TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            raw_dir = data_dir / "raw"
            raw_dir.mkdir()
            pd.DataFrame(
                {
                    "Company Name": ["", "Réactifs Étoile"],
                    "Fallback Name": ["Laboratoire Étoile", ""],
                    "Relationship": ["Chemical testing laboratory", "Chemical importer"],
                }
            ).to_csv(raw_dir / "legacy.csv", index=False, encoding="cp1252")
            pd.DataFrame({"Chemical Name": ["No company field"]}).to_csv(
                raw_dir / "reference.csv", index=False
            )
            (data_dir / "column_mappings.json").write_text(
                json.dumps({
                    "legacy.csv": {
                        "encoding": "cp1252",
                        "company_name_fallbacks": ["Fallback Name"],
                        "defaults": {"country": "France"},
                        "columns": {
                            "company_name": "Company Name",
                            "chemical_relationship": "Relationship",
                        },
                    },
                    "reference.csv": {"skip": True},
                }),
                encoding="utf-8",
            )

            summary = build_chemical_company_dataset(data_dir)
            companies = pd.read_csv(summary["company_file"], keep_default_na=False)

            self.assertEqual(len(companies), 2)
            self.assertEqual(summary["skipped_files"], 1)
            self.assertEqual(summary["skipped_rows"], 0)
            self.assertEqual(set(companies["countries"].tolist()), {"France"})
            self.assertIn("Laboratoire Étoile", companies["company_name"].tolist())
            self.assertIn("Réactifs Étoile", companies["company_name"].tolist())

    def test_builds_relational_company_chemical_role_tables(self):
        with TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            raw_dir = data_dir / "raw"
            raw_dir.mkdir()
            pd.DataFrame(
                {
                    "Parent": ["Acme Chem", "Acme Chem", "Acme Chem"],
                    "DUNS": ["123-456-789"] * 3,
                    "Activity": ["Manufacture", "Import", "Both"],
                    "Operation": ["", "Processing as a reactant", ""],
                    "Consumer Category": ["", "", "Solvent-based paint"],
                    "NAICS": ["325998 Chemical Manufacturing"] * 3,
                    "Chemical": ["Acetone", "Toluene", "Acetone"],
                    "CAS": ["67-64-1", "108-88-3", "67-64-1"],
                    "ID Type": ["CASRN"] * 3,
                    "Site": ["Plant A", "Plant B", "Plant C"],
                    "Country": ["United States"] * 3,
                    "State": ["TX", "LA", "TX"],
                    "City": ["Houston", "Baton Rouge", "Houston"],
                    "Reported Volume": ["1000-5000", "<1000", "1000-5000"],
                    "Volume Unit": ["pounds"] * 3,
                    "Record ID": ["r1", "r2", "r3"],
                }
            ).to_csv(raw_dir / "cdr.csv", index=False)
            (data_dir / "column_mappings.json").write_text(
                json.dumps({
                    "cdr.csv": {
                        "source_name": "Test CDR",
                        "relation_mode": "cdr_industrial",
                        "columns": {
                            "company_name": "Parent",
                            "company_id": "DUNS",
                            "activity_type": "Activity",
                            "industrial_operation": "Operation",
                            "consumer_category": "Consumer Category",
                            "industry_code": "NAICS",
                            "chemical_name": "Chemical",
                            "chemical_identifier": "CAS",
                            "identifier_type": "ID Type",
                            "site_name": "Site",
                            "country": "Country",
                            "region": "State",
                            "city": "City",
                            "volume_or_capacity": "Reported Volume",
                            "volume_unit": "Volume Unit",
                            "source_record_id": "Record ID",
                        },
                    }
                }),
                encoding="utf-8",
            )

            summary = build_chemical_company_dataset(data_dir)
            companies = pd.read_csv(summary["companies_file"], keep_default_na=False)
            chemicals = pd.read_csv(summary["chemicals_file"], keep_default_na=False)
            relations = pd.read_csv(summary["relations_file"], keep_default_na=False)

            self.assertEqual(len(companies), 1)
            self.assertEqual(companies.iloc[0]["normalized_name"], "acme chem")
            self.assertEqual(str(companies.iloc[0]["industry_codes"]), "325998")
            self.assertEqual(set(chemicals["cas_rn"]), {"67-64-1", "108-88-3"})
            roles = set(relations["relation_type"])
            self.assertTrue({"manufacturer", "importer", "downstream_processor", "downstream_consumer"}.issubset(roles))
            self.assertEqual(set(relations["site_location"]), {"Houston, TX, United States", "Baton Rouge, LA, United States"})
            self.assertEqual(summary["companies"], 1)
            self.assertEqual(summary["chemicals"], 2)


if __name__ == "__main__":
    unittest.main()
