import sys

import grpc
import pytest

from ray.util.client.worker import Worker


class Credentials(grpc.ChannelCredentials):
    def __init__(self, name):
        self.name = name


def test_grpc_client_credentials_are_passed_to_channel(monkeypatch):
    class Stop(Exception):
        def __init__(self, credentials):
            self.credentials = credentials

    class MockChannel:
        def __init__(self, conn_str, credentials, options, compression):
            self.credentials = credentials

        def subscribe(self, f):
            raise Stop(self.credentials)

    def mock_secure_channel(conn_str, credentials, options=None, compression=None):
        return MockChannel(conn_str, credentials, options, compression)

    monkeypatch.setattr(grpc, "secure_channel", mock_secure_channel)

    # Credentials should be respected whether secure is set or not.

    with pytest.raises(Stop) as stop:
        Worker(secure=False, _credentials=Credentials("test"))
    assert stop.value.credentials.name == "test"

    with pytest.raises(Stop) as stop:
        Worker(secure=True, _credentials=Credentials("test"))
    assert stop.value.credentials.name == "test"


def _patch_ssl_channel_credentials_capture(monkeypatch):
    """Patch grpc.ssl_channel_credentials so callers can capture root_certificates.

    The patched function records the value passed for ``root_certificates`` and
    raises ``_CredentialsCapture`` to short-circuit the rest of channel construction (matching
    the style used elsewhere in this file).
    """

    class _CredentialsCapture(Exception):
        def __init__(self, root_certificates):
            self.root_certificates = root_certificates

    def mock_gen_credentials(root_certificates=None, *args, **kwargs):
        raise _CredentialsCapture(root_certificates)

    monkeypatch.setattr(grpc, "ssl_channel_credentials", mock_gen_credentials)
    return _CredentialsCapture


def test_grpc_client_secure_uses_certifi_by_default(monkeypatch):
    """When secure=True and no override env vars are set, root_certificates
    should be the bytes of certifi's CA bundle."""
    import certifi
    from pathlib import Path

    monkeypatch.delenv("RAY_USE_TLS", raising=False)
    monkeypatch.delenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", raising=False)

    CredentialsCapture = _patch_ssl_channel_credentials_capture(monkeypatch)

    expected = Path(certifi.where()).read_bytes()
    with pytest.raises(CredentialsCapture) as stop:
        Worker(secure=True)
    assert stop.value.root_certificates == expected


def test_grpc_client_secure_honors_grpc_default_ssl_roots_file_path(monkeypatch):
    """When GRPC_DEFAULT_SSL_ROOTS_FILE_PATH is set, root_certificates should
    be None so gRPC reads the file path itself."""
    monkeypatch.delenv("RAY_USE_TLS", raising=False)
    monkeypatch.setenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", "/some/path")

    CredentialsCapture = _patch_ssl_channel_credentials_capture(monkeypatch)

    with pytest.raises(CredentialsCapture) as stop:
        Worker(secure=True)
    assert stop.value.root_certificates is None


if __name__ == "__main__":
    sys.exit(pytest.main(["-sv", __file__]))
