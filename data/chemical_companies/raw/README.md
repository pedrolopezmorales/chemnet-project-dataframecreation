# Raw Source Downloads

Extract downloaded source CSV files directly into this folder. The builder scans top-level `*.csv` files here; it does not unpack ZIP files, scrape sites, or download source data automatically.

Keep the 2.7 GB EPA `NATIONAL_SINGLE.CSV` in a nested folder such as `frs_unprocessed/`; the current example mapping skips that file, and the importer does not yet stream/filter it in chunks.

Use `column_mappings.example.json` as a starting point if the downloaded file headers are not recognized automatically. Copy it to the parent folder as `column_mappings.json` and replace the example filename and headers with the exact values from your source CSV.
