import httpx
import pytest
import respx

from nibrs_tables.download import SIGNED_URL_API, download_zip

KEY = "nibrs/incident/2023/DE-2023.zip"
SIGNED = "https://files.example/DE-2023.zip?signature=abc"
ZIP_BYTES = b"PK\x05\x06" + bytes(18)  # smallest valid zip: an empty one


@respx.mock
def test_download_saves_zip_then_skips(tmp_path):
    api = respx.get(SIGNED_URL_API).mock(
        return_value=httpx.Response(200, json={KEY: SIGNED})
    )
    respx.get(SIGNED).mock(return_value=httpx.Response(200, content=ZIP_BYTES))

    path = download_zip("DE", 2023, tmp_path)
    assert path.read_bytes() == ZIP_BYTES
    assert not path.with_suffix(".part").exists()

    assert download_zip("DE", 2023, tmp_path) == path
    assert api.call_count == 1


@respx.mock
def test_unknown_state_year_raises_and_saves_nothing(tmp_path):
    respx.get(SIGNED_URL_API).mock(return_value=httpx.Response(200, json={}))

    with pytest.raises(ValueError, match="FBI has no NIBRS file for XX 2023"):
        download_zip("XX", 2023, tmp_path)
    assert list(tmp_path.iterdir()) == []


@respx.mock
def test_broken_cached_zip_is_downloaded_again(tmp_path):
    respx.get(SIGNED_URL_API).mock(return_value=httpx.Response(200, json={KEY: SIGNED}))
    respx.get(SIGNED).mock(return_value=httpx.Response(200, content=ZIP_BYTES))
    (tmp_path / "DE-2023.zip").write_bytes(b"cut off")

    assert download_zip("DE", 2023, tmp_path).read_bytes() == ZIP_BYTES


@respx.mock
def test_failed_download_leaves_no_part_file(tmp_path):
    respx.get(SIGNED_URL_API).mock(return_value=httpx.Response(200, json={KEY: SIGNED}))
    respx.get(SIGNED).mock(return_value=httpx.Response(500))

    with pytest.raises(httpx.HTTPStatusError):
        download_zip("DE", 2023, tmp_path)
    assert list(tmp_path.iterdir()) == []


@respx.mock
def test_api_timeout_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr("nibrs_tables.download.RETRY_WAIT_S", 0)
    respx.get(SIGNED_URL_API).mock(
        side_effect=[
            httpx.ConnectTimeout("slow"),
            httpx.Response(200, json={KEY: SIGNED}),
        ]
    )
    respx.get(SIGNED).mock(return_value=httpx.Response(200, content=ZIP_BYTES))

    assert download_zip("DE", 2023, tmp_path).read_bytes() == ZIP_BYTES


@pytest.mark.parametrize("status", [429, 503])
@respx.mock
def test_api_error_status_is_retried(tmp_path, monkeypatch, status):
    monkeypatch.setattr("nibrs_tables.download.RETRY_WAIT_S", 0)
    respx.get(SIGNED_URL_API).mock(
        side_effect=[httpx.Response(status), httpx.Response(200, json={KEY: SIGNED})]
    )
    respx.get(SIGNED).mock(return_value=httpx.Response(200, content=ZIP_BYTES))

    assert download_zip("DE", 2023, tmp_path).read_bytes() == ZIP_BYTES


@respx.mock
def test_api_503_on_every_try_raises(tmp_path, monkeypatch):
    monkeypatch.setattr("nibrs_tables.download.RETRY_WAIT_S", 0)
    api = respx.get(SIGNED_URL_API).mock(return_value=httpx.Response(503))

    with pytest.raises(httpx.HTTPStatusError, match="503"):
        download_zip("DE", 2023, tmp_path)
    assert api.call_count == 4
