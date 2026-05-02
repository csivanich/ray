# Use `certifi` as the default gRPC root CA bundle

## Goal

When Ray opens a TLS gRPC channel and the caller has not supplied root
certificates through any existing mechanism, default the root CA bundle to
[`certifi`](https://pypi.org/project/certifi/)'s Mozilla bundle instead of
gRPC's bundled `roots.pem`. The bundled file in the gRPC wheel is updated only
on gRPC releases and is frequently months-to-years stale, which can cause
verification failures when connecting through TLS-terminating proxies that
present certs from newer public CAs.

The change must not alter Ray's public interface or any existing TLS
configuration path. All existing override mechanisms continue to work; this
only changes the fallback used when none of them apply.

## Non-goals

- **Process-wide override.** We will not set `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH`
  ourselves at `import ray` time. Doing so would change the default for every
  gRPC channel in the process — including ones Ray didn't create — and is out
  of scope.
- **Server-side `ssl_server_credentials`.** The server side of Ray's mTLS reads
  `RAY_TLS_CA_CERT`, which is mandatory whenever `RAY_USE_TLS=1`. certifi has
  no role in client-cert validation against a Ray-internal CA.
- **HTTP / dashboard SDK paths.** Those use `requests`, which already defaults
  to certifi.

## Scope

The only Ray code path that today falls through to gRPC's bundled `roots.pem`
is in `python/ray/util/client/worker.py` (the Ray Client `_connect_channel`):

```python
elif os.environ.get("RAY_USE_TLS", "0").lower() in ("1", "true"):
    credentials = None  # init_grpc_channel handles via load_certs_from_env()
else:
    credentials = grpc.ssl_channel_credentials()  # ← stale gRPC default today
```

Confirmed via `grep ssl_channel_credentials` across `python/`: this is the
only `grpc.ssl_channel_credentials()` call site without explicit
`root_certificates`. The other call site, in
`python/ray/_private/grpc_utils.py:70`, only runs under `RAY_USE_TLS=1`, where
`RAY_TLS_CA_CERT` is mandatory and supplies the roots.

## Design

### Override precedence (highest to lowest)

1. `_credentials` argument passed programmatically to the Ray Client builder.
2. `RAY_USE_TLS=1` + `RAY_TLS_SERVER_CERT` + `RAY_TLS_SERVER_KEY` +
   `RAY_TLS_CA_CERT` — existing env-var path, unchanged.
3. `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` — gRPC's standard override env var. When
   set, we hand `root_certificates=None` to `ssl_channel_credentials` so that
   gRPC reads the file path itself. (Today's behavior preserved.)
4. **certifi (new default)** — when none of the above apply.

There is no longer a path that reaches gRPC's bundled `roots.pem` when
`_secure=True`.

### New helper

Add to `python/ray/_common/tls_utils.py`:

```python
def get_default_grpc_root_certificates() -> Optional[bytes]:
    """Default root CA bundle for gRPC client credentials when none is set.

    Returns None if GRPC_DEFAULT_SSL_ROOTS_FILE_PATH is set, so gRPC's own
    override mechanism is honored. Otherwise returns the bytes of certifi's
    Mozilla CA bundle.
    """
```

Behavior:

- If `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` is in the environment: return `None`.
- Else: `import certifi`, read `certifi.where()` as bytes, return them.
- If `import certifi` fails: raise `ImportError` with an install-hint, matching
  the existing `generate_self_signed_tls_certs` pattern in the same file. With
  certifi in `install_requires` this is a defense-in-depth check.

### Call-site change

In `python/ray/util/client/worker.py`, the trailing `else:` branch of
`_connect_channel` becomes:

```python
else:
    credentials = grpc.ssl_channel_credentials(
        root_certificates=get_default_grpc_root_certificates()
    )
```

When the helper returns `None`, this is byte-for-byte equivalent to today's
`grpc.ssl_channel_credentials()` call: gRPC will read
`GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` itself if set, otherwise fall back to its
bundled roots.

### Dependency

Add `certifi` to `setup.py` `install_requires` (currently around line 404),
unbounded — matching the convention of other entries in that list. The lower
bound is already constrained by `python/requirements/security-requirements.txt`
(`certifi>=2025.1.31`), and certifi has been a transitive dep for years via
`requests`. The compiled lockfiles
(`python/requirements_compiled*.txt`) already pin certifi; no change needed
there until the next normal lockfile refresh.

The comment at `setup.py:400` instructs the author of any new unbounded dep to
update `install-core-prerelease-dependencies.sh`. Inspect that script and
update it if it enumerates packages individually.

## Testing

Extend `python/ray/tests/test_grpc_client_credentials.py` (the existing test
already monkey-patches `grpc.ssl_channel_credentials` to capture call args):

1. `test_default_uses_certifi` — Ray Client `--tls`, no env vars, no
   `_credentials`. Assert `ssl_channel_credentials` was called with
   `root_certificates=` equal to `Path(certifi.where()).read_bytes()`.
2. `test_grpc_default_ssl_roots_file_path_is_honored` — Same, but with
   `monkeypatch.setenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", "/some/path")`.
   Assert `ssl_channel_credentials` was called with `root_certificates=None`.

Add unit tests for `get_default_grpc_root_certificates` (location: alongside
the helper, e.g. `python/ray/_common/tests/test_tls_utils.py` if it exists, or
in a new file under that directory):

- Returns `certifi.where()` bytes when the env var is unset.
- Returns `None` when `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` is set (any value;
  we do not validate the path).

## Risk and migration notes

- **Behavioral change for existing Ray Client users on `--tls`.** Today they
  silently use gRPC's bundled `roots.pem`. After this change they use
  certifi's bundle. In practice both are derived from the Mozilla program;
  certifi is newer and broader, so this is strictly an improvement for
  publicly-issued certs. Users who depended on a private CA via the gRPC
  bundle (vanishingly unlikely) can set `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` or
  pass `_credentials`.
- **No change for Ray-internal mTLS users** (`RAY_USE_TLS=1`): their
  `RAY_TLS_CA_CERT` continues to take precedence.
- **No change for callers that pass `_credentials` explicitly.**
