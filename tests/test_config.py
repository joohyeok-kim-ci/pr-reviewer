from pathlib import Path

from app.config import Settings


def test_netrc_is_the_only_bitbucket_credential_setting() -> None:
    settings = Settings.from_env(
        {
            "BITBUCKET_MY_ACCOUNT_ID": "my-account",
            "BITBUCKET_WEBHOOK_SECRET": "webhook-secret",
            "ALLOWED_WORKSPACES": "team",
        }
    )

    assert settings.bitbucket_netrc_path == Path("~/.netrc")
    assert settings.bitbucket_netrc_machine == "api.bitbucket.org"
