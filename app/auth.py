from __future__ import annotations

import netrc
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class BitbucketCredentials:
    login: str
    token: str

    @classmethod
    def from_netrc(cls, path: Path, machine: str) -> BitbucketCredentials:
        resolved = path.expanduser()
        try:
            authenticators = netrc.netrc(resolved).authenticators(machine)
        except (OSError, netrc.NetrcParseError) as exc:
            raise ValueError(
                f"cannot read Bitbucket credentials from {resolved}: {exc}"
            ) from exc
        if authenticators is None:
            raise ValueError(f"{resolved} has no machine {machine} entry")
        login, _, password = authenticators
        if not login or not password:
            raise ValueError(
                f"{resolved} machine {machine} requires login and password"
            )
        return cls(login=login, token=password)
