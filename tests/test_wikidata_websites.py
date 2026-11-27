import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import pandas as pd

from chemnet_data_pipeline.wikidata_websites import (
    _company_search_queries,
    find_company_website_candidates,
)


class WikidataWebsiteCandidateTests(unittest.TestCase):
    def test_normalizes_numeric_prefix_and_legal_suffix_for_fallback_search(self) -> None:
        self.assertEqual(
            _company_search_queries("3A COMPOSITES USA INC."),
            ["3A COMPOSITES USA INC.", "3A COMPOSITES"],
        )
        self.assertEqual(
            _company_search_queries("1986 HOLDINGS INC"),
            ["1986 HOLDINGS INC", "HOLDINGS"],
        )

    @patch("chemnet_data_pipeline.wikidata_websites.time.sleep")
    @patch("chemnet_data_pipeline.wikidata_websites.requests.Session")
    def test_exports_official_website_with_wikidata_provenance(
        self, session_factory: Mock, _sleep: Mock
    ) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_file = root / "companies.csv"
            pd.DataFrame([{
                "company_id": "c1",
                "company_name": "3A Composites",
                "site_countries": "United States",
            }]).to_csv(input_file, index=False)
            output_file = root / "candidates.csv"

            search_response = Mock()
            search_response.status_code = 200
            search_response.headers = {}
            search_response.raise_for_status.return_value = None
            search_response.json.return_value = {
                "search": [{
                    "id": "Q229303",
                    "label": "3A Composites",
                    "description": "Swiss industrial company",
                }]
            }
            entities_response = Mock()
            entities_response.status_code = 200
            entities_response.headers = {}
            entities_response.raise_for_status.return_value = None
            entities_response.json.return_value = {
                "entities": {"Q229303": {"claims": {"P856": [{
                    "mainsnak": {
                        "snaktype": "value",
                        "datavalue": {"value": "https://www.3acomposites.com/"},
                    }
                }]}}}
            }
            session = session_factory.return_value
            session.get.side_effect = [search_response, entities_response]

            summary = find_company_website_candidates(input_file, output_file, limit=1)

            rows = pd.read_csv(output_file, keep_default_na=False)
            self.assertEqual(summary["candidate_companies"], 1)
            self.assertEqual(rows.iloc[0]["wikidata_id"], "Q229303")
            self.assertEqual(rows.iloc[0]["website"], "https://www.3acomposites.com/")
            self.assertEqual(rows.iloc[0]["candidate_source"], "Wikidata (CC0), official website property P856")
            self.assertEqual(rows.iloc[0]["review_status"], "pending")

    @patch("chemnet_data_pipeline.wikidata_websites.time.sleep")
    @patch("chemnet_data_pipeline.wikidata_websites.requests.Session")
    def test_exports_no_match_as_explicit_status(self, session_factory: Mock, _sleep: Mock) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_file = root / "companies.csv"
            pd.DataFrame([{"company_id": "c1", "company_name": "No Such Chemical Company"}]).to_csv(input_file, index=False)
            output_file = root / "candidates.csv"

            response = Mock()
            response.status_code = 200
            response.headers = {}
            response.raise_for_status.return_value = None
            response.json.return_value = {"search": []}
            session_factory.return_value.get.return_value = response

            summary = find_company_website_candidates(input_file, output_file, limit=1)

            row = pd.read_csv(output_file, keep_default_na=False).iloc[0]
            self.assertEqual(summary["no_match"], 1)
            self.assertEqual(row["lookup_status"], "no_match")
            self.assertEqual(row["website"], "")


if __name__ == "__main__":
    unittest.main()
