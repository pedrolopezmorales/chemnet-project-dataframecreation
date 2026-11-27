# Funding Source Classification

The reusable classifier is `chemnet_data_pipeline.classification.categorize_funding_source()`. It combines local heuristics with organization-registry checks. Registry matches require near-exact names; unavailable services and non-matches fall back to the existing classifier. Coverage is supplementary and does not guarantee a category for every source.

## Integrated sources

| Category | Registries | Optional environment variables |
| --- | --- | --- |
| Foundation | ProPublica Nonprofit Explorer, GlobalGiving, ROR | `GLOBALGIVING_API_KEY` enables GlobalGiving's downloadable directory. |
| University | ROR, Hipo universities, College Scorecard | `COLLEGE_SCORECARD_API_KEY` enables College Scorecard. |
| Company | Companies House, SEC EDGAR, OpenCorporates | `COMPANIES_HOUSE_API_KEY` enables Companies House; `SEC_USER_AGENT` is required for SEC requests. |
| Government | GOV.UK, data.gov.au, Wikidata | No additional credentials. The Australian portal requires an exact name and a government-marked organization slug. |

GlobalGiving and data.gov.au organization lists are cached under `data/cache/` and refreshed after seven days. Set `CHEMNET_DATA_DIR` to select the data directory, or set `CHEMNET_PROJECT_ROOT` to select the project root when the data directory is not configured.

## Excluded sources

CharityBase requires credentials not currently configured. 360Giving/GrantNav and IATI provide grant or publisher records rather than a dependable organization-type classification in the endpoints checked. The EU data portal is a dataset catalog, and USA.gov exposes an agency directory page rather than a verified classification API. SAM.gov entity records are credentialed procurement/vendor records, not a reliable government-agency directory. These sources are not used for automatic classifications.

Registry APIs may change, rate-limit, or be unavailable. Failures are handled as unknown results before local heuristics continue.