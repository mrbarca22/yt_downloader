# Contributing

Thanks for helping improve YT Downloader.

## Development setup

```bash
git clone https://github.com/mrbarca22/yt_downloader.git
cd yt_downloader
python -m pip install -r requirements-dev.txt
python yt_gui.py
```

## Before opening a pull request

Run the test suite and linter:

```bash
python -m pytest
python -m ruff check .
```

Keep changes focused, add tests for behavior changes, and update `README.md` and
`CHANGELOG.md` when a change is user-visible. Please do not commit cookies,
tokens, downloaded media, or other personal data.
