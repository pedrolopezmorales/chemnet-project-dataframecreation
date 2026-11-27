# Funding Source Data

Place the canonical `company_classifications.json` here before running funding-source classification or unknown-source reclassification. Reviewed update files and generated comparison/checkpoint JSON files also live here.

From the repository root, use this folder as `--data-dir`:

```powershell
python -m chemnet_data_pipeline reclassify-unknowns --project-root $project --data-dir .\data\funding_sources
```

`--project-root` must point to the ChemNet Django checkout because the operation gets the funding-source names from its study data. The reclassification command writes a separate comparison JSON and checked-list sidecar; it does not overwrite the canonical classification JSON. Funding-table and classification-update commands can use this same folder for their inputs and outputs.
