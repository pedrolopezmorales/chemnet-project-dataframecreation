# Study Data

Place yearly source files here using the expected filename pattern:

```text
esandt_papers_<year>_with_inchikeys_affil_fixed.csv
```

Then, from the repository root, run:

```powershell
python -m chemnet_data_pipeline main --data-dir .\data\studies
```

The command writes `esandt_papers_all.csv` in this folder. The `filtered` operation also writes its result here; it can use the configured default URL or a local CSV supplied with `--input`.
