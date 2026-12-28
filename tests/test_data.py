"""Downloading nflverse's files: which missing files to wait for."""
import urllib.error

import pytest

from playscore import data


@pytest.fixture
def upstream(tmp_path, monkeypatch):
    """Answers each download with the next of `answers`: an error code, or 200 for the file."""
    answers, waits = [], []

    def urlretrieve(url, path):
        code = answers.pop(0)
        if code != 200:
            raise urllib.error.HTTPError(url, code, "error", None, None)
        path.write_text("new")

    monkeypatch.setattr(data, "DATA_DIR", tmp_path)
    monkeypatch.setattr(data.urllib.request, "urlretrieve", urlretrieve)
    monkeypatch.setattr(data.time, "sleep", waits.append)
    return answers, waits, tmp_path / "games.parquet"


def test_waits_for_a_required_file_being_replaced(upstream):
    answers, waits, path = upstream
    answers += [404, 502, 200]
    assert data._fetch("https://x/games.parquet", path, 12, False, required=True) == path
    assert path.read_text() == "new"
    assert waits == data.RETRY_WAITS[:2]


def test_a_required_file_that_stays_missing_is_an_error(upstream):
    answers, waits, path = upstream
    path.write_text("old")
    answers += [404] * (len(data.RETRY_WAITS) + 1)
    with pytest.raises(urllib.error.HTTPError):
        data._fetch("https://x/games.parquet", path, 12, False, required=True)
    assert waits == data.RETRY_WAITS and not answers


def test_does_not_wait_for_an_optional_file(upstream):
    answers, waits, path = upstream
    answers += [404]
    assert data._fetch("https://x/ftn.parquet", path, 12, False) is None
    assert not waits
