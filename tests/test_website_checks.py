import socket
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import pandas as pd
import requests

from chemnet_data_pipeline.website_checks import check_company_websites


def _response(status: int, body: bytes, headers: dict[str, str] | None = None) -> Mock:
    result = Mock()
    result.status_code = status
    result.headers = headers or {}
    result.encoding = "utf-8"
    result.iter_content.return_value = iter([body])
    return result


class CompanyWebsiteCheckTests(unittest.TestCase):
    def _write_inputs(self, root: Path, url: str) -> tuple[Path, Path, Path]:
        input_file = root / "targets.csv"
        pd.DataFrame(
            [{"company_id": "c1", "company_name": "Example Chemicals", "website": url}]
        ).to_csv(input_file, index=False)
        domains_file = root / "authorized_domains.txt"
        domains_file.write_text("example.com\n", encoding="utf-8")
        return input_file, domains_file, root / "checks.csv"

    @patch("chemnet_data_pipeline.website_checks.time.sleep")
    @patch("chemnet_data_pipeline.website_checks.socket.getaddrinfo")
    @patch("chemnet_data_pipeline.website_checks.requests.Session")
    def test_checks_robots_and_extracts_bounded_homepage_metadata(
        self, session_factory: Mock, getaddrinfo: Mock, _sleep: Mock
    ) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_file, domains_file, output_file = self._write_inputs(root, "https://example.com/")
            getaddrinfo.return_value = [
                (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))
            ]
            session = session_factory.return_value
            session.get.side_effect = [
                _response(200, b"User-agent: *\nAllow: /\n", {"Content-Type": "text/plain"}),
                _response(
                    200,
                    b"<html><head><title>Example</title><meta name='description' content='Chemicals'></head>"
                    b"<body><p>Supplier information</p><script>hidden()</script></body></html>",
                    {"Content-Type": "text/html; charset=utf-8"},
                ),
            ]

            summary = check_company_websites(input_file, output_file, domains_file)

            rows = pd.read_csv(output_file, keep_default_na=False)
            self.assertEqual(summary["pages_fetched"], 1)
            self.assertTrue(rows.loc[0, "robots_allowed"])
            self.assertEqual(rows.loc[0, "page_title"], "Example")
            self.assertEqual(rows.loc[0, "meta_description"], "Chemicals")
            self.assertEqual(rows.loc[0, "page_text"], "Supplier information")
            self.assertEqual(session.get.call_count, 2)

    @patch("chemnet_data_pipeline.website_checks.time.sleep")
    @patch("chemnet_data_pipeline.website_checks.socket.getaddrinfo")
    @patch("chemnet_data_pipeline.website_checks.requests.Session")
    def test_does_not_fetch_page_disallowed_by_robots(
        self, session_factory: Mock, getaddrinfo: Mock, _sleep: Mock
    ) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_file, domains_file, output_file = self._write_inputs(root, "https://example.com/private")
            getaddrinfo.return_value = [
                (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))
            ]
            session = session_factory.return_value
            session.get.return_value = _response(
                200,
                b"User-agent: *\nDisallow: /private\n",
                {"Content-Type": "text/plain"},
            )

            summary = check_company_websites(input_file, output_file, domains_file)

            rows = pd.read_csv(output_file, keep_default_na=False)
            self.assertEqual(summary["robots_blocked"], 1)
            self.assertFalse(rows.loc[0, "robots_allowed"])
            self.assertEqual(session.get.call_count, 1)

    @patch("chemnet_data_pipeline.website_checks.time.sleep")
    @patch("chemnet_data_pipeline.website_checks.socket.getaddrinfo")
    @patch("chemnet_data_pipeline.website_checks.requests.Session")
    def test_checks_robots_before_following_redirect_target(
        self, session_factory: Mock, getaddrinfo: Mock, _sleep: Mock
    ) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_file, domains_file, output_file = self._write_inputs(root, "https://example.com/")
            getaddrinfo.return_value = [
                (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))
            ]
            session = session_factory.return_value
            session.get.side_effect = [
                _response(
                    200,
                    b"User-agent: *\nDisallow: /private\n",
                    {"Content-Type": "text/plain"},
                ),
                _response(302, b"", {"Location": "/private"}),
            ]

            summary = check_company_websites(input_file, output_file, domains_file)

            row = pd.read_csv(output_file, keep_default_na=False).iloc[0]
            self.assertEqual(summary["robots_blocked"], 1)
            self.assertIn("robots.txt disallows", row["error"])
            self.assertEqual(session.get.call_count, 2)
            self.assertTrue(session.get.call_args_list[1].args[0].endswith("/"))

    @patch("chemnet_data_pipeline.website_checks.requests.Session")
    def test_rejects_non_allowlisted_and_restricted_directory_domains(self, session_factory: Mock) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_file, domains_file, output_file = self._write_inputs(root, "https://thomasnet.com/")

            check_company_websites(input_file, output_file, domains_file)

            row = pd.read_csv(output_file, keep_default_na=False).iloc[0]
            self.assertIn("excluded", row["error"])
            session_factory.return_value.get.assert_not_called()

    @patch("chemnet_data_pipeline.website_checks.socket.getaddrinfo")
    @patch("chemnet_data_pipeline.website_checks.requests.Session")
    def test_rejects_hostname_resolving_to_private_ip(
        self, session_factory: Mock, getaddrinfo: Mock
    ) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_file, domains_file, output_file = self._write_inputs(root, "https://example.com/")
            getaddrinfo.return_value = [
                (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443))
            ]

            check_company_websites(input_file, output_file, domains_file)

            row = pd.read_csv(output_file, keep_default_na=False).iloc[0]
            self.assertIn("non-public IP", row["error"])
            session_factory.return_value.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()