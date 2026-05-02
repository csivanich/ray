import sys

import pytest

from ray._common.tls_utils import (
    generate_self_signed_tls_certs,
    get_default_grpc_root_certificates,
)


def test_generate_self_signed_tls_certs_returns_tuple():
    cert_contents, key_contents = generate_self_signed_tls_certs()
    assert isinstance(cert_contents, str)
    assert isinstance(key_contents, str)


def test_generate_self_signed_tls_certs_pem_format():
    cert_contents, key_contents = generate_self_signed_tls_certs()
    assert cert_contents.strip().startswith("-----BEGIN CERTIFICATE-----")
    assert cert_contents.strip().endswith("-----END CERTIFICATE-----")
    assert key_contents.strip().startswith("-----BEGIN")
    assert "PRIVATE KEY" in key_contents


def test_generate_self_signed_tls_certs_usable_for_ssl():
    import ssl
    import tempfile

    cert_contents, key_contents = generate_self_signed_tls_certs()
    with (
        tempfile.NamedTemporaryFile(mode="w", suffix=".crt") as cf,
        tempfile.NamedTemporaryFile(mode="w", suffix=".key") as kf,
    ):
        cf.write(cert_contents)
        cf.flush()
        kf.write(key_contents)
        kf.flush()

        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cf.name, kf.name)


def test_get_default_grpc_root_certificates_returns_certifi_bytes(monkeypatch):
    import certifi
    from pathlib import Path
    from ray._common.tls_utils import get_default_grpc_root_certificates

    monkeypatch.delenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", raising=False)

    expected = Path(certifi.where()).read_bytes()
    assert get_default_grpc_root_certificates() == expected


def test_get_default_grpc_root_certificates_honors_grpc_env(monkeypatch):
    from ray._common.tls_utils import get_default_grpc_root_certificates

    monkeypatch.setenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", "/some/path")
    assert get_default_grpc_root_certificates() is None


if __name__ == "__main__":
    sys.exit(pytest.main(["-v", __file__]))
