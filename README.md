# ChemNet Data Pipeline

This project contains ChemNet's reusable funding-source classifier, affiliation classification, and dataframe refresh scripts. The Django app still serves the website; this package owns classification and data-building operations.

## Quick Start

Open PowerShell, activate the environment you use for ChemNet, then install this checkout in editable mode. Editable mode means code changes in this folder are used immediately.

```powershell
conda activate chemnet_env
Set-Location C:\Users\pelom\chemnet-project-dataframecreation
python -m pip install -e .
```

The commands below use project-local data folders. Change the Django checkout path if yours is somewhere else.

```powershell
$project = 'C:\Users\pelom\chemnet_project'
$repo = (Get-Location).Path
$studies = Join-Path $repo 'data\studies'
$funding = Join-Path $repo 'data\funding_sources'
$chemicalCompanies = Join-Path $repo 'data\chemical_companies'
```

To use commands that load ChemNet's data or Django helpers, install the backend requirements and then reinstall this local checkout editable:

```powershell
python -m pip install -r (Join-Path $project 'requirements.txt')
python -m pip install -e C:\Users\pelom\chemnet-project-dataframecreation
```

Run the CLI either through the installed command or Python's module runner. Both forms work:

```powershell
chemnet-data-pipeline --help
python -m chemnet_data_pipeline --help
```

Each command reads and writes its workflow files directly inside `--data-dir`. This checkout includes `data\studies` for yearly study CSVs and `data\funding_sources` for classification JSON and funding outputs. If `--data-dir` is omitted, the CLI uses `data` under the current working directory. Commands that load study data or Django helpers also need `--project-root`.

## Commands

### Build the main dataframe

Place yearly files named `esandt_papers_<year>_with_inchikeys_affil_fixed.csv` in `data\studies`, then run:

```powershell
python -m chemnet_data_pipeline main --data-dir $studies
```

Combines available yearly files from 2002 through 2024, normalizes text, and writes `esandt_papers_all.csv`. Missing years are reported and skipped; the command fails if none of the expected yearly files exist.

### Build the filtered dataframe

Uses the package's default source URL unless `--input` is supplied. The input must contain `DOI` and `Chemicals with InChIKey` columns.

```powershell
python -m chemnet_data_pipeline filtered --data-dir $studies
python -m chemnet_data_pipeline filtered --data-dir $studies --input 'C:\path\to\studies.csv'
```

Filters studies, removes placeholder chemical values, normalizes text, and writes `esandt_papers_filtered_all.csv`.

### Build classifications

These operations use the Django checkout's study data and helpers. They require its dependencies and both path arguments:

```powershell
python -m chemnet_data_pipeline affiliations --project-root $project --data-dir $funding
python -m chemnet_data_pipeline companies --project-root $project --data-dir $funding
```

`affiliations` adds missing affiliation classifications to `affiliation_classifications.json`. `companies` adds missing funding-source classifications to `company_classifications.json`. Existing entries are retained; only names not already in the JSON are classified by default.

To retry sources already marked `Unknown` (and sources present in the study data but missing from the JSON), run:

```powershell
python -m chemnet_data_pipeline reclassify-unknowns --project-root $project --data-dir $funding
```

This operation leaves the original `company_classifications.json` untouched. It writes a separate `company_classifications_reclassified.json` comparison file and a `company_classifications_reclassified_checked.json` sidecar. The sidecar records sources already checked, including ones that stayed unknown, so a resumed run does not repeatedly query the same unavailable or unrecognized entries. Resolved entries and checked unknowns are skipped on resume. It reports checked counts, `changed this run`, `changed total`, and `remaining unknown`. Results are saved atomically every 25 sources by default so an interrupted run can resume.

Try a small batch first if desired:

```powershell
python -m chemnet_data_pipeline reclassify-unknowns --project-root $project --data-dir $funding --limit 10
```

Use `--output-file` to choose another comparison path, `--checkpoint-interval` to change save frequency, or `--delay-seconds` to tune the pause between requests. To retry previously checked `Unknown` sources after changing credentials or network access, remove the generated `_checked.json` sidecar and rerun. Sources that no configured registry can identify remain `Unknown`; the command does not invent a category. API coverage depends on service availability and any configured credentials.

### Build company associations

```powershell
python -m chemnet_data_pipeline company-associations --project-root $project --data-dir $funding
```

Builds `comparing_fundingsources.csv` from the Django project's study, company, chemical, researcher, and affiliation data.

### Build funding tables

```powershell
python -m chemnet_data_pipeline funding-tables --project-root $project --data-dir $funding
```

Builds `funding_source_table_all.csv` and one table for each category: `government`, `university`, `foundation`, `company`, and `unknown`. The default is up to 50 sources per table.

### Build a chemical-company dataset

Download and extract public source CSVs into `data\chemical_companies\raw`. Recommended starting sources and current coverage notes are in [the chemical-company data guide](data/chemical_companies/README.md). CDR and TRI are U.S.-focused; the FRS file is a broad U.S. facility registry, so the builder only includes rows with explicit chemical activity, a mapped default relationship, or supported chemical-industry NAICS evidence. There is no single public global dataset covering most chemical-related businesses.

The builder does not scrape websites or download data. If a source has different column names, copy `column_mappings.example.json` to `column_mappings.json` in the chemical-company data folder and edit the mapping to match the CSV headers. Then run:

```powershell
python -m chemnet_data_pipeline build-chemical-companies --data-dir $chemicalCompanies
```

This writes `chemical_companies.csv`, `companies.csv`, `chemicals.csv`, `company_chemical_relations.csv`, and `company_source_records.csv`. The first is a one-row-per-company summary with `chemical_relationship` as column two; the normalized master/catalog/junction tables are intended for further matching. This builds a separate research dataset and does not read or modify funding-source classifications. The very large FRS national CSV is currently excluded pending chunked filtering support.

To find reviewable official-website candidates, use Wikidata's CC0 structured data (`P856`). This does not merge candidates or claim they are confirmed:

```powershell
python -m chemnet_data_pipeline find-company-website-candidates `
  --website-input $chemicalCompanies\companies.csv `
  --website-candidates-output $chemicalCompanies\company_website_candidates.csv `
  --limit 100
```

Candidate names are normalized with a fallback search for numeric prefixes and legal suffixes, and each result includes the Wikidata item and match status. Candidates remain `pending` until human review.

To check reviewed homepage metadata, provide a CSV containing company IDs/names and a `website` column, plus an allowlist of domains you are authorized to check:

```powershell
python -m chemnet_data_pipeline check-company-websites `
	--website-input $chemicalCompanies\company_website_targets.csv `
	--authorized-domains-file $chemicalCompanies\authorized_domains.txt `
	--data-dir $chemicalCompanies
```

This opt-in command respects `robots.txt`, checks only supplied URLs (no discovery or link crawling), limits each page to 2 MB, and writes separate results to `company_website_checks.csv`. Directory domains with restricted or unresolved reuse terms are excluded. See [the detailed website-check notes](data/chemical_companies/README.md#opt-in-website-checks).

### Review or change classifications

Create a starter updates file in the data folder:

```powershell
python -m chemnet_data_pipeline update-classifications --data-dir $funding --create-template
```

Edit `company_classification_updates.txt`. Each line maps a source name to one of `Government`, `Company`, `University`, `Foundation`, or `Unknown`. For example:

```text
"Example Research Foundation": "Foundation",
Example Pharma => Company
Agency Name: Government
```

Preview changes first, then apply them:

```powershell
python -m chemnet_data_pipeline update-classifications --data-dir $funding --dry-run
python -m chemnet_data_pipeline update-classifications --data-dir $funding
```

The update command defaults to `company_classification_updates.txt` and `company_classifications.json` under `--data-dir`. It creates a `.json.bak` backup before writing. Add `--strict` to reject the entire update if any line is invalid; add `--no-backup` only when a backup is not wanted. Paths can be overridden with `--updates-file` and `--classifications-json`.

The Django equivalent remains available:

```powershell
Set-Location $project
python manage.py update_company_classifications --create-template
python manage.py update_company_classifications --dry-run
python manage.py update_company_classifications
```

### Call the classifier from Python

```python
from chemnet_data_pipeline.classification import categorize_funding_source

category = categorize_funding_source("National Institutes of Health")
print(category)
```

Possible results are `Government`, `University`, `Foundation`, `Company`, and `Unknown`. The classifier checks local aliases and name patterns, then suitable registries. Registry matches require near-exact names. API errors or misses fall back to local rules and may produce `Unknown`.

## Registry Configuration

These variables are optional except where noted. Set them in PowerShell before running the command; do not put API keys in source control.

```powershell
$env:GLOBALGIVING_API_KEY = '<your-key>'
$env:COLLEGE_SCORECARD_API_KEY = '<your-key>'
$env:COMPANIES_HOUSE_API_KEY = '<your-key>'
$env:SEC_USER_AGENT = 'YourAppName contact@example.org'
```

Without a key, that registry is skipped. GlobalGiving and data.gov.au organization directories are cached under `data\cache` and refreshed after seven days. `--data-dir` selects the command's data directory; the `CHEMNET_DATA_DIR` environment variable can set a default. `CHEMNET_PROJECT_ROOT` can set the Django project root when not using `--project-root`.

For the integrated registries and sources intentionally excluded from automatic classification, see [FUNDING_SOURCE_CLASSIFICATION.md](FUNDING_SOURCE_CLASSIFICATION.md).
