"""Package level tests"""

import logging

from rmmtxauthz import __version__
from rmmtxauthz.config import RMMTXSettings
from rmmtxauthz.web.application import redact_access_query


def test_version() -> None:
    """Make sure version matches expected"""
    assert __version__ == "1.10.0+261222"


def test_config() -> None:
    """Test some config features"""
    cnf = RMMTXSettings.singleton()
    protocols = cnf.protocols
    for key in ("hls", "webrtc", "rtsps", "rtmps", "srt"):
        assert key in protocols
    assert protocols["hls"].proto == "https"
    assert protocols["hls"].port == 9888
    assert protocols["rtsps"].proto == "rtsps"
    assert protocols["rtsps"].port == 8322


def test_access_log_omits_query() -> None:
    """Keep the original request line and status without URL parameters."""
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("client", "GET", "/streams?pass=one&token=two", "1.1", 200),
        None,
    )
    assert redact_access_query(record)
    assert record.getMessage() == 'client - "GET /streams HTTP/1.1" 200'
