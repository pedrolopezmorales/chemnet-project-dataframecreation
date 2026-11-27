# Project Data Folders

Use the workflow folders below as `--data-dir` values when running commands from the repository root. Each command reads its inputs and writes its outputs directly in the selected folder, so keep the input files for a workflow there.

- `studies/`: yearly study CSV inputs and generated dataframe CSVs.
- `funding_sources/`: classification JSON inputs, reviewed updates, comparison/checkpoint files, and generated funding tables.
- `chemical_companies/`: downloaded industry CSVs, per-source column mappings, and the generated company/evidence tables.

Files placed in these folders are ignored by Git; the README files keep the folder structure in a fresh checkout. Do not put credentials here. Registry credentials belong in environment variables as described in the project README.
