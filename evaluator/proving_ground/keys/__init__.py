"""Provider keys: stored in the OS keychain or referenced in a secrets manager.

Nothing in this package returns a key value to a caller outside the evaluator
process. Status calls return only ``set``, ``missing`` and scope-test results.
"""

from .store import KeyStatus, KeyStore, KeyStoreError, looks_like_key

__all__ = ["KeyStatus", "KeyStore", "KeyStoreError", "looks_like_key"]
