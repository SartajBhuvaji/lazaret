# LaTeX sources

`main.tex` is the technical report, `sections/` its sections, `references.bib` the
bibliography, and `main.pdf` the compiled report. The ICML 2025 style files are included so it
builds without a TeX Live install that has them.

```bash
make paper
```

That runs latexmk if it is installed and tectonic otherwise. `main.pdf` is committed so it can
be read without building. Rebuild it before committing a change to the report.

Every number in the report comes from a committed file in `docs/results/`:
`corpus.json` and `clean.json` from `lazaret bench`, and `families.json` from
`scripts/families_summary.py` over the run folders of the four-family runs.
