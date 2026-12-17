import logging
import pickle

import pytest

from proving_ground.redact import ScrubFilter, Secret, scrub

from .conftest import CANARY


def test_secret_never_prints():
    s = Secret(CANARY)
    for text in (str(s), repr(s), f"{s}", f"{s!r}", "%s" % (s,), str([s]), str({"k": s})):
        assert CANARY not in text
    assert s.reveal() == CANARY


def test_secret_refuses_pickling():
    with pytest.raises(TypeError):
        pickle.dumps(Secret(CANARY))


def test_scrub_removes_registered_values():
    Secret(CANARY)
    assert CANARY not in scrub(f"header was xi-api-key: {CANARY} oops")


def test_log_filter_scrubs_messages_args_and_tracebacks(caplog):
    Secret(CANARY)
    logger = logging.getLogger("pg-test")
    logger.addFilter(ScrubFilter())
    with caplog.at_level(logging.INFO, logger="pg-test"):
        logger.info("value %s", CANARY)
        try:
            raise RuntimeError(f"bad key {CANARY}")
        except RuntimeError:
            logger.exception("failed")
    assert CANARY not in caplog.text
    assert "[redacted]" in caplog.text
