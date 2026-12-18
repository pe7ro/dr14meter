## From sources

See: [https://packaging.python.org/en/latest/tutorials/installing-packages/#installing-requirements]()

```bash
# create virtual environment (reusing installed packages)
python3 -m venv --system-site-packages venv
# or create clean environment:
python3 -m venv venv

# install 
venv/bin/python3 -m pip install -e .
# or
pipx install --system-site-packages .
```

# Debian
Use `pipx`.

# pipx / pip

```bash
pipx install dr14meter
# or 
pipx install --system-site-packages dr14meter
```

Installing from a wheel file:
```bash
pipx install dist/dr14meter-1.1.0a0-py3-none-any.whl
```

Uninstall:
```bash
pipx uninstall dr14meter
```

# Tests

```bash
venv/bin/python3 -m pip install -e . pytest
venv/bin/python3 -m pytest
```

Tests that decode FLAC need `ffmpeg` and `ffprobe` in PATH; the plotting tests need
`matplotlib` (and `scipy` for `--compress`). Missing tools skip those tests.

GitHub Actions runs them on every push and pull request, on Linux with Python 3.9 to 3.15
and on Windows with 3.15 (`.github/workflows/tests.yml`), with the newest numpy and once with
numpy 1.19.5, the oldest that `pyproject.toml` allows (without the plotting packages, which need
a newer one).

Coverage, counting the command-line tests, which run dr14meter in a subprocess (the settings are
in `pyproject.toml`; coverage 7.10 or later):

```bash
venv/bin/python3 -m pip install pytest-cov
COVERAGE_FILE="$PWD/.coverage" venv/bin/python3 -m pytest --cov --cov-report=term
```

Lint: `ruff check src tests` checks for syntax errors and undefined or unused names (the rules
are in `pyproject.toml`). CI runs both.

# Releasing on PyPI

Needs a PyPI API token for the `dr14meter` project and the GitHub SSH key. PyPI never accepts
a version twice, not even after deleting it: a broken upload needs a new version number.

1. Run the tests, set the version in `pyproject.toml` and the release date in the
   `CHANGELOG.md` heading, and commit them as `Version X.Y.Z`.
2. Push and tag (plain tags, like the earlier ones):

   ```bash
   git push origin master
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```

3. Build from a clean export of the tag, so untracked files in the working tree can't get into
   the package, and check that PyPI will accept it and render the README:

   ```bash
   venv/bin/python3 -m pip install --upgrade build twine
   rm -rf tmp/release && mkdir -p tmp/release/src
   git archive vX.Y.Z | tar -x -C tmp/release/src
   venv/bin/python3 -m build --outdir tmp/release/dist tmp/release/src
   venv/bin/python3 -m twine check --strict tmp/release/dist/*
   ```

4. Upload. twine asks for the token; don't pass it with `-p`, which leaves it in the shell
   history. To try the upload first, TestPyPI needs its own account and token:
   `twine upload --repository testpypi ...`.

   ```bash
   venv/bin/python3 -m twine upload tmp/release/dist/* -u __token__
   ```

5. Create the GitHub release from the tag, with the version's `CHANGELOG.md` section as notes.
