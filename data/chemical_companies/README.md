# Chemical Company Dataset

The company dataset builder reads source CSVs that you download and extract yourself. It does not discover company domains. A separate, opt-in checker can fetch limited homepage metadata from URLs you provide and domains you are authorized to check.

## Recommended Sources

Start with these official datasets:

1. [EPA Chemical Data Reporting (CDR) data](https://www.epa.gov/chemical-data-reporting/access-cdr-data): download the 2024 Public Database CSV version. It covers U.S. manufacturers and importers reporting under TSCA for reporting years 2020-2023 and includes chemical/site information. The download is a ZIP containing CSV files; extract the relevant files directly into `raw/`.
2. [EPA TRI Basic Data Files](https://www.epa.gov/toxics-release-inventory-tri-program/tri-basic-data-files): download the latest U.S. CSV. TRI identifies facilities that report listed chemical activities/releases; it is not a full directory of chemical businesses.
3. [EPA FRS national single-file CSV](https://www.epa.gov/frs/epa-frs-facilities-state-single-file-csv-download): it contains millions of regulated facilities, locations, and industry classifications. `NATIONAL_SINGLE.CSV` is currently skipped by the mapping because it is too large for the importer's whole-file reader and needs a chunked NAICS-filtering pass. Keep it nested under `raw/` (for example `raw/frs_unprocessed/`) until that support is added; do not treat every FRS facility as a chemical company.
4. [ECHA registered substances](https://echa.europa.eu/information-on-chemicals/registered-substances): a useful European substance reference. The `reach_registrations.xlsx` currently in this folder only lists substance names, EC/CAS numbers, and overview URLs; it has no company/registrant field, so it is not an input to this company builder.
5. [GLEIF Global LEI data](https://www.gleif.org/en/lei-data/gleif-concatenated-file/download-the-concatenated-file): optional global legal-entity and parent-relationship reference. It does not identify chemical-sector companies by itself, and its concatenated files are not CSV inputs for this builder without conversion.

No single public dataset covers all global chemical-related companies. EPA sources are U.S.-focused; ECHA is Europe-focused. Coverage depends on the sources you add and their reporting thresholds, definitions, and licenses. Check each dataset's terms before reuse.

## Input And Output

Place extracted CSV files directly in `raw/` (not nested folders). The checked-in `column_mappings.example.json` is configured for the three CDR detail CSVs and the 2024 TRI CSV currently in `raw/`. Copy it to `column_mappings.json` to use these mappings by default. It skips the CDR nationally aggregated production-volumes file because it has chemical totals but no company records. The PDF dictionary and ECHA workbook are references, not importer inputs. Add or adjust mapping entries when source filenames or headers differ.

A mapping can set `default_relationship` when the source itself establishes what the company does, `relationship_prefix` to identify a source-specific activity column, `company_name_fallbacks` for alternate name fields, and `defaults` for constant metadata such as country. Set `skip` to `true` for non-company reference files. The very large FRS national single-file CSV is excluded pending chunked filtering support.

The importer reads UTF-8/UTF-8-BOM CSVs and falls back to Windows-1252 for legacy-encoded files such as these CDR downloads. Run from the repository root after copying the mapping example:

```powershell
$companies = Join-Path (Get-Location).Path 'data\chemical_companies'
Copy-Item (Join-Path $companies 'column_mappings.example.json') (Join-Path $companies 'column_mappings.json')
python -m chemnet_data_pipeline build-chemical-companies --data-dir $companies
```

The builder creates five related CSVs:

- `chemical_companies.csv`: convenient company summary; one row per deduplicated company, with `company_name` first and `chemical_relationship` second.
- `companies.csv`: normalized company master; `company_id` is an internal join key, `normalized_name` supports future matching, and countries are observed source/site countries, not verified headquarters countries.
- `chemicals.csv`: chemical catalog keyed by CAS RN where available, otherwise by source identifier or normalized name. `inchikey` is blank unless supplied by an input source; the builder does not call PubChem yet.
- `company_chemical_relations.csv`: junction table linking company and chemical keys to `relation_type`, relation detail, site, volume/volume unit, data source, record ID, and source URL.
- `company_source_records.csv`: normalized source-level evidence used to create the tables.

Company matching is exact after normalization, using `company_id` when mapped and otherwise normalized company name plus country. It does not fuzzy-merge similarly named organizations. Keep facility identifiers in `facility_id`; only map a stable legal-entity identifier to `company_id`. Relationship, chemical, and industry-description fields from multiple records are joined with semicolons in the company-level CSV, so the second column can contain multiple observed relationships for one company. CDR source modes derive manufacturer/importer, downstream processing, and consumer-use roles; TRI is marked `tri_reporter`, not assumed to be a manufacturer or processor. CDR volume fields may be reported as numeric values or ranges, and processing/use percentages are labeled as percentages rather than pounds.

The builder does not modify funding classifications. To update an existing classifications dictionary from the company summary, first preview the matches:

```powershell
python -m chemnet_data_pipeline update-classifications-from-companies `
	--company-output $companies\chemical_companies.csv `
	--classifications-json C:\path\to\company_classifications.json `
	--dry-run
```

Remove `--dry-run` to update matching `Unknown` entries to `Company` and create a `.json.bak` backup. An existing backup is never overwritten. Existing non-unknown classifications are not changed and new company names are not added. Names matching exactly apart from capitalization are updated automatically. Names can also match with punctuation normalized or trailing legal suffixes such as `Co`, `Inc`, and `LLC` removed, so `3m` matches `3M CO`. Ambiguous suffix matches and differing legal suffixes are skipped. Other matches without a recognized company-form suffix on either name are left for review. Use `--match-report C:\path\to\company_matches.csv` when applying to save matches for review. Matches are based on names alone and can identify the wrong entity; TRI reporters can include public entities, so even exact matches are not proof of company status. Inspect the report.

To add chemical relationship subcategories to matching existing `Company` entries, preview and then run:

```powershell
python -m chemnet_data_pipeline add-chemical-relationships `
	--companies-file $companies\companies.csv `
	--relations-file $companies\company_chemical_relations.csv `
	--classifications-json C:\path\to\company_classifications.json `
	--dry-run
```

Remove `--dry-run` to write the changes. A separate `.before_chemical_relationships.json` backup is created and will not be overwritten. Matched entries become objects containing their existing `category` and a `chemical_relationships` list; unmatched entries remain strings. Each list item includes `relation_type`, source dataset, source company ID and the number of relation rows. Ambiguous suffix matches and non-company classifications are skipped. The ID links to the detailed chemical, site, and source records in `company_chemical_relations.csv`. These are reported relationships, not proof the company itself performs every downstream use, and TRI reporters are not necessarily manufacturers. Django and the pipeline read both formats.

## Opt-In Website Checks

The current CDR and TRI inputs do not supply company homepages, so website URLs must be provided in a CSV with a `website` column (or `websites`); `company_id` and `company_name` are included in output when present. The checker does not search for domains and does not crawl supplier directories. BuyersGuideChem, ChemicalRegister, Thomasnet, and ChemNet directory domains are explicitly excluded because reuse permission was restricted or unresolved.

Create an authorized-domain allowlist with one hostname per line, for example `example.com`. Include only domains you own or have permission to check. The checker allows listed domains and their subdomains, rejects non-public IP destinations and cross-host redirects, checks each path against `robots.txt` (including redirect paths), and fails closed if robots rules cannot be read. A missing `robots.txt` (HTTP 404) permits the check. It fetches no linked pages, reads at most 2 MB of HTML per page, records the title, meta description, and up to 1,000 characters of visible body text, uses a minimum one-second delay per host (default two seconds), and checks at most 500 rows by default. Results are written to a separate CSV and are not merged into the company dataset.

```powershell
python -m chemnet_data_pipeline check-company-websites `
	--website-input $companies\company_website_targets.csv `
	--authorized-domains-file $companies\authorized_domains.txt `
	--data-dir $companies
```

Use `--website-check-output` to change the result path, `--website-delay-seconds` to increase the delay, and `--limit` to lower the row cap. Review the target URLs and applicable website terms before running.

## Wikidata Website Candidates

A separate lookup can search a company CSV for Wikidata entities and official-website claims (`P856`). Wikidata structured data is CC0, but name matches can be ambiguous. The lookup writes a review table with the candidate company name, Wikidata item ID, description, URL, and `pending` review status; it does not add URLs to `companies.csv` automatically.

```powershell
python -m chemnet_data_pipeline find-company-website-candidates `
  --website-input $companies\companies.csv `
  --website-candidates-output $companies\company_website_candidates.csv `
  --limit 100
```

Use `--candidate-limit` to change the number of entity candidates per name (default 5). Results include `candidate`, `matched_no_website`, `no_match`, and `error` statuses. The lookup requires at least a one-second request delay and stops on an HTTP 429 response with `Retry-After` guidance. Human review is required before candidate URLs are authorized for homepage checks.
