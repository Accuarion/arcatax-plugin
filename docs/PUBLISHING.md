# Publishing to PyPI (maintainers)

ArcaTax is not on PyPI yet. After the first upload, the install commands in `README.md` and `docs/INSTALL.md` can go back
to `pip install arcatax`.

```bash
python -m pip install -e ".[dev]"
python -m pytest
python -m build                 # writes dist/arcatax-<version>.tar.gz and .whl
python -m twine check dist/*
python -m twine upload --repository testpypi dist/*     # dry run on TestPyPI first
python -m twine upload dist/*                            # the real thing
```

Checklist before each release:

1. Bump `version` in `pyproject.toml` (and `__version__` in `src/arcatax/__init__.py`).
2. Re-verify every `[UNV]` item in `rules/2026/federal_1040.yaml` against the IRS publications.
3. Confirm `rules/` and `skills/` appear inside the wheel (`python -m zipfile -l dist/*.whl | grep _bundled`).
4. Install the wheel in a clean virtualenv and run `arcatax-setup --dry-run`.
5. Run `python scripts/build_plugin.py` and `claude plugin validate ./plugin`. If dependencies changed, also update
   `plugin/pyproject.toml` and run `uv lock --project plugin`.
6. Use a PyPI API token (never a password) and keep it out of the repo.

The distribution name is `arcatax`; check it is still free on PyPI before the first upload.
