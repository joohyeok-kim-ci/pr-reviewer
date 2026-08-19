from app.main import verify_signature


def test_bitbucket_documented_signature_vector() -> None:
    assert verify_signature(
        b"Hello World!",
        "sha256=a4771c39fbe90f317c7824e83ddef3caae9cb3d976c214ace1f2937e133263c9",
        "It's a Secret to Everybody",
    )


def test_signature_rejects_unknown_algorithm() -> None:
    assert verify_signature(b"body", "md5=anything", "secret") is False
