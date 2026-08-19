from pathlib import Path

import pytest

from app.auth import BitbucketCredentials


def test_loads_credentials_from_selected_machine(tmp_path: Path) -> None:
    path = tmp_path / ".netrc"
    path.write_text(
        "machine api.bitbucket.org login me@example.com password secret\n",
        encoding="utf-8",
    )
    path.chmod(0o600)

    credentials = BitbucketCredentials.from_netrc(path, "api.bitbucket.org")

    assert credentials.login == "me@example.com"
    assert credentials.token == "secret"


def test_rejects_missing_machine_without_exposing_credentials(tmp_path: Path) -> None:
    path = tmp_path / ".netrc"
    path.write_text(
        "machine example.com login someone password do-not-print\n", encoding="utf-8"
    )
    path.chmod(0o600)

    with pytest.raises(
        ValueError, match="has no machine api.bitbucket.org entry"
    ) as error:
        BitbucketCredentials.from_netrc(path, "api.bitbucket.org")

    assert "do-not-print" not in str(error.value)
