# Certifi as Default gRPC Root CA Bundle — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `certifi` as a direct dependency of Ray and use its Mozilla root CA bundle as the default `root_certificates` for the Ray Client gRPC TLS path, while preserving every existing override (programmatic credentials, `RAY_USE_TLS` + `RAY_TLS_CA_CERT`, and `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH`).

**Architecture:** Introduce a single helper `get_default_grpc_root_certificates()` in `python/ray/_common/tls_utils.py` that returns `None` when `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` is set (so gRPC's own override mechanism is honored) or the bytes of `certifi.where()` otherwise. Wire this helper into the lone `grpc.ssl_channel_credentials()` no-roots call site in `python/ray/util/client/worker.py`. Add `certifi` to `setup.py` `install_requires` and to the prerelease DEPS list.

**Tech Stack:** Python, gRPC (`grpcio`), `certifi`, pytest, monkeypatch.

**Spec:** [`docs/superpowers/specs/2026-05-01-certifi-grpc-tls-design.md`](../specs/2026-05-01-certifi-grpc-tls-design.md)

---

## File Structure

- **Create:** none
- **Modify:**
  - `python/ray/_common/tls_utils.py` — add `get_default_grpc_root_certificates()`
  - `python/ray/util/client/worker.py` — pass helper's output to `ssl_channel_credentials(root_certificates=...)`
  - `python/setup.py` — add `certifi` to `install_requires`
  - `ci/env/install-core-prerelease-dependencies.sh` — add `certifi` to `DEPS`
- **Test (modify):**
  - `python/ray/_common/tests/test_tls_utils.py` — add helper tests (file is already registered in `python/ray/_common/tests/BUILD.bazel`, no BUILD change needed)
  - `python/ray/tests/test_grpc_client_credentials.py` — add Ray Client behavior tests

---

## Task 1: Add `certifi` to dependencies

This task is a dependency-declaration change only. There is no behavior to test in this step on its own; behavior tests follow in later tasks. Commit this first so the dep is present when later tasks `import certifi`.

**Files:**
- Modify: `python/setup.py:404-413`
- Modify: `ci/env/install-core-prerelease-dependencies.sh:7`

- [ ] **Step 1: Add `certifi` to `install_requires`**

In `python/setup.py`, the `install_requires` block currently reads:

```python
if setup_spec.type == SetupType.RAY:
    setup_spec.install_requires = [
        "click>=7.0",
        "filelock",
        "jsonschema",
        "msgpack >= 1.0.0, < 2.0.0",
        "packaging>=24.2",
        "protobuf>=3.20.3",
        "pyyaml",
        "requests",
    ]
```

Insert `"certifi",` in alphabetical order after `"click>=7.0",`:

```python
if setup_spec.type == SetupType.RAY:
    setup_spec.install_requires = [
        "certifi",
        "click>=7.0",
        "filelock",
        "jsonschema",
        "msgpack >= 1.0.0, < 2.0.0",
        "packaging>=24.2",
        "protobuf>=3.20.3",
        "pyyaml",
        "requests",
    ]
```

The version is unbounded, matching `filelock`/`pyyaml`/`requests`. The lower bound is constrained for compiled lockfiles by `python/requirements/security-requirements.txt` (`certifi>=2025.1.31`); we do not need to repeat it here.

- [ ] **Step 2: Add `certifi` to prerelease DEPS**

The comment at `python/setup.py:400-402` mandates updating the prerelease deps script for any new unbounded dependency. In `ci/env/install-core-prerelease-dependencies.sh`, the current `DEPS` line:

```bash
DEPS=(requests protobuf pytest-httpserver==1.1.3 jsonschema==4.23.0)
```

becomes:

```bash
DEPS=(certifi requests protobuf pytest-httpserver==1.1.3 jsonschema==4.23.0)
```

- [ ] **Step 3: Verify certifi is importable in the dev environment**

Run: `python -c "import certifi; print(certifi.where())"`
Expected: prints an absolute path to a `cacert.pem` file inside the certifi package install. (If this fails, install certifi: `pip install certifi`.)

- [ ] **Step 4: Commit**

```bash
git add python/setup.py ci/env/install-core-prerelease-dependencies.sh
git commit -m "build: add certifi as a direct dependency"
```

---

## Task 2: Failing test for `get_default_grpc_root_certificates` — certifi branch

**Files:**
- Test: `python/ray/_common/tests/test_tls_utils.py` (modify; append new tests)

- [ ] **Step 1: Add the failing test**

Append to `python/ray/_common/tests/test_tls_utils.py`, just above the `if __name__ == "__main__":` guard:

```python
def test_get_default_grpc_root_certificates_returns_certifi_bytes(monkeypatch):
    import certifi
    from pathlib import Path
    from ray._common.tls_utils import get_default_grpc_root_certificates

    monkeypatch.delenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", raising=False)

    expected = Path(certifi.where()).read_bytes()
    assert get_default_grpc_root_certificates() == expected
```

Add the import at the top of the file alongside the existing `from ray._common.tls_utils import generate_self_signed_tls_certs`:

```python
from ray._common.tls_utils import (
    generate_self_signed_tls_certs,
    get_default_grpc_root_certificates,
)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest python/ray/_common/tests/test_tls_utils.py::test_get_default_grpc_root_certificates_returns_certifi_bytes -v`
Expected: FAIL with `ImportError: cannot import name 'get_default_grpc_root_certificates' from 'ray._common.tls_utils'`.

---

## Task 3: Failing test — `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` honored

**Files:**
- Test: `python/ray/_common/tests/test_tls_utils.py` (modify)

- [ ] **Step 1: Add the failing test**

Append below the test from Task 2:

```python
def test_get_default_grpc_root_certificates_honors_grpc_env(monkeypatch):
    from ray._common.tls_utils import get_default_grpc_root_certificates

    monkeypatch.setenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", "/some/path")
    assert get_default_grpc_root_certificates() is None
```

The test uses an arbitrary path; the helper does not validate paths — that is gRPC's job once it reads the env var itself.

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest python/ray/_common/tests/test_tls_utils.py::test_get_default_grpc_root_certificates_honors_grpc_env -v`
Expected: FAIL with the same `ImportError` as Task 2 (helper still doesn't exist).

---

## Task 4: Implement `get_default_grpc_root_certificates`

**Files:**
- Modify: `python/ray/_common/tls_utils.py` (add helper; add `os` is already imported, add `Optional` to typing)

- [ ] **Step 1: Update imports and add the helper**

`python/ray/_common/tls_utils.py` currently imports `from typing import Tuple`. Replace that with:

```python
from typing import Optional, Tuple
```

Append the helper to the end of `python/ray/_common/tls_utils.py`:

```python
def get_default_grpc_root_certificates() -> Optional[bytes]:
    """Default root CA bundle for gRPC client credentials when none is set.

    Returns ``None`` if ``GRPC_DEFAULT_SSL_ROOTS_FILE_PATH`` is set in the
    environment, so gRPC's own root-store override mechanism is honored.
    Otherwise returns the bytes of ``certifi``'s Mozilla CA bundle.
    """
    if "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH" in os.environ:
        return None
    try:
        import certifi
    except ImportError as e:
        raise ImportError(
            "Loading the default gRPC root CA bundle requires `certifi`. "
            "Install it with: pip install certifi"
        ) from e

    with open(certifi.where(), "rb") as f:
        return f.read()
```

- [ ] **Step 2: Run both helper tests to verify they pass**

Run: `pytest python/ray/_common/tests/test_tls_utils.py -v -k get_default_grpc_root_certificates`
Expected: 2 passed.

- [ ] **Step 3: Run the full `test_tls_utils.py` to verify no regressions**

Run: `pytest python/ray/_common/tests/test_tls_utils.py -v`
Expected: all tests pass (existing 3 + new 2 = 5 passed).

- [ ] **Step 4: Commit**

```bash
git add python/ray/_common/tls_utils.py python/ray/_common/tests/test_tls_utils.py
git commit -m "tls: add get_default_grpc_root_certificates helper"
```

---

## Task 5: Failing test — Ray Client uses certifi when no overrides set

**Files:**
- Test: `python/ray/tests/test_grpc_client_credentials.py` (modify)

The existing `test_grpc_client_credentials_are_generated` monkey-patches `grpc.ssl_channel_credentials` with a function that takes no arguments. We need a richer mock that captures the `root_certificates` keyword to assert against.

- [ ] **Step 1: Replace the existing thin generation test with two richer tests**

Edit `python/ray/tests/test_grpc_client_credentials.py`. Replace the function `test_grpc_client_credentials_are_generated` (lines 42-56) with the two tests below. Leave `test_grpc_client_credentials_are_passed_to_channel` untouched.

```python
def _patch_ssl_channel_credentials_capture(monkeypatch):
    """Patch grpc.ssl_channel_credentials so callers can capture root_certificates.

    The patched function records the value passed for ``root_certificates`` and
    raises ``Stop`` to short-circuit the rest of channel construction (matching
    the style used elsewhere in this file).
    """

    class Stop(Exception):
        def __init__(self, root_certificates):
            self.root_certificates = root_certificates

    def mock_gen_credentials(root_certificates=None, *args, **kwargs):
        raise Stop(root_certificates)

    monkeypatch.setattr(grpc, "ssl_channel_credentials", mock_gen_credentials)
    return Stop


def test_grpc_client_secure_uses_certifi_by_default(monkeypatch):
    """When secure=True and no override env vars are set, root_certificates
    should be the bytes of certifi's CA bundle."""
    import certifi
    from pathlib import Path

    monkeypatch.delenv("RAY_USE_TLS", raising=False)
    monkeypatch.delenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", raising=False)

    Stop = _patch_ssl_channel_credentials_capture(monkeypatch)

    expected = Path(certifi.where()).read_bytes()
    with pytest.raises(Stop) as stop:
        Worker(secure=True)
    assert stop.value.root_certificates == expected


def test_grpc_client_secure_honors_grpc_default_ssl_roots_file_path(monkeypatch):
    """When GRPC_DEFAULT_SSL_ROOTS_FILE_PATH is set, root_certificates should
    be None so gRPC reads the file path itself."""
    monkeypatch.delenv("RAY_USE_TLS", raising=False)
    monkeypatch.setenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", "/some/path")

    Stop = _patch_ssl_channel_credentials_capture(monkeypatch)

    with pytest.raises(Stop) as stop:
        Worker(secure=True)
    assert stop.value.root_certificates is None
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `pytest python/ray/tests/test_grpc_client_credentials.py -v -k "secure_uses_certifi or honors_grpc_default"`
Expected: both FAIL. The certifi test fails because `worker.py` still calls `ssl_channel_credentials()` with no `root_certificates`, so the captured value is `None` instead of the certifi bytes. The honors-env test will currently *pass* (since it expects `None`), but only by accident — it does not yet exercise the helper. To confirm the test really exercises the new path, leave it failing-or-passing for now; Task 6 will make both meaningful.

If the second test already passes here, that's fine — it will continue passing after Task 6 and is testing the contract end-to-end.

---

## Task 6: Wire helper into Ray Client `_connect_channel`

**Files:**
- Modify: `python/ray/util/client/worker.py:243-275`

- [ ] **Step 1: Update the call site**

In `python/ray/util/client/worker.py`, the current `else` branch in `_connect_channel` (around line 263-265) is:

```python
            else:
                # Default SSL credentials (no specific certs)
                credentials = grpc.ssl_channel_credentials()
```

Change it to:

```python
            else:
                # Default to certifi's Mozilla CA bundle so we get a maintained
                # set of public roots instead of grpc's bundled (often stale)
                # roots.pem. If GRPC_DEFAULT_SSL_ROOTS_FILE_PATH is set the
                # helper returns None and grpc honors the env var itself.
                from ray._common.tls_utils import get_default_grpc_root_certificates

                credentials = grpc.ssl_channel_credentials(
                    root_certificates=get_default_grpc_root_certificates()
                )
```

The import is local to the branch to avoid pulling `tls_utils` into the import graph for non-secure clients.

- [ ] **Step 2: Run both new tests to verify they pass**

Run: `pytest python/ray/tests/test_grpc_client_credentials.py -v`
Expected: 3 passed (the original `test_grpc_client_credentials_are_passed_to_channel` plus the two new ones).

- [ ] **Step 3: Run the helper unit tests again to verify no regressions**

Run: `pytest python/ray/_common/tests/test_tls_utils.py -v`
Expected: 5 passed.

- [ ] **Step 4: Commit**

```bash
git add python/ray/util/client/worker.py python/ray/tests/test_grpc_client_credentials.py
git commit -m "ray-client: default to certifi for gRPC root CAs"
```

---

## Task 7: End-to-end sanity checks

These are quick manual verifications that the whole change reads correctly.

- [ ] **Step 1: `git diff` review against the spec**

Run: `git diff master...HEAD -- python/ ci/`
Verify:
- `setup.py` has `"certifi",` in `install_requires`.
- `ci/env/install-core-prerelease-dependencies.sh` has `certifi` in `DEPS`.
- `tls_utils.py` has the new helper and `Optional` is imported.
- `worker.py:_connect_channel` calls the helper.
- Tests cover both branches in both files.

- [ ] **Step 2: Run all touched test files together**

Run:
```bash
pytest \
  python/ray/_common/tests/test_tls_utils.py \
  python/ray/tests/test_grpc_client_credentials.py \
  -v
```
Expected: 5 + 3 = 8 passed.

- [ ] **Step 3: Quick repl smoke test**

Run:
```bash
python -c "
from ray._common.tls_utils import get_default_grpc_root_certificates
import os, certifi
os.environ.pop('GRPC_DEFAULT_SSL_ROOTS_FILE_PATH', None)
b = get_default_grpc_root_certificates()
assert isinstance(b, bytes) and b.startswith(b'#') or b'BEGIN CERTIFICATE' in b
print('certifi bytes:', len(b))
os.environ['GRPC_DEFAULT_SSL_ROOTS_FILE_PATH'] = '/tmp/x'
assert get_default_grpc_root_certificates() is None
print('env override honored')
"
```
Expected: prints a positive byte count and `env override honored`.

- [ ] **Step 4: No commit** (this task is verification only).

---

## Self-Review Checklist (already run)

- **Spec coverage:** every section maps to a task. The dependency change is Task 1; the helper is Tasks 2-4; the call-site change is Tasks 5-6; verification is Task 7. Override precedence is exercised by the two Ray-Client tests in Task 5/6 and the two helper tests in Tasks 2/3. The non-goals (process-wide override, server-side, HTTP) introduce no tasks because the design explicitly excludes them.
- **Placeholder scan:** none.
- **Type/name consistency:** `get_default_grpc_root_certificates` is referenced identically in tls_utils.py, the helper tests, the Ray Client tests, and the worker.py call site. The exception class name `Stop` is reused locally in the new tests, matching the style already in the file.
- **Test layout note:** `python/ray/_common/tests/BUILD.bazel` already lists `test_tls_utils.py`, so adding tests to it does not require BUILD changes. `python/ray/tests/test_grpc_client_credentials.py` is similarly registered (verify if tests need to be runnable under bazel in CI).
