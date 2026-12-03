import jwt
import pytest

from app.utils.logger import RedactingFilter, redact, sanitize_error
from app.utils.security import (create_token, decode_token, decrypt_secret, encrypt_secret, hash_password,
                                mask_source, validate_source, verify_password)
from conftest import make_settings

import logging


def test_password_hash_is_salted_and_verifiable():
    a, b = hash_password("correct horse", 1000), hash_password("correct horse", 1000)
    assert a != b and "correct horse" not in a
    assert verify_password("correct horse", a) and not verify_password("wrong", a)
    assert not verify_password("x", "garbage")


def test_camera_source_is_encrypted_at_rest(tmp_path):
    s = make_settings(tmp_path)
    url = "rtsp://admin:S3cret!@192.168.1.10:554/h264"
    token = encrypt_secret(s, url)
    assert "S3cret" not in token and "192.168" not in token
    assert decrypt_secret(s, token) == url
    other = make_settings(tmp_path, secret_key="another-secret-key-0123456789-0123456789")
    with pytest.raises(ValueError):
        decrypt_secret(other, token)


def test_mask_source_never_contains_credentials_or_path():
    m = mask_source("rtsp", "rtsp://admin:S3cret!@192.168.1.10:554/Streaming/Channels/101?token=abc")
    assert m == "rtsp://192.168.1.10:554/***"
    assert "admin" not in m and "S3cret" not in m and "token" not in m
    assert mask_source("webcam", "0") == "webcam:0"


@pytest.mark.parametrize("stype,src,ok", [
    ("rtsp", "rtsp://h/x", True), ("rtsps", "x", False), ("rtsp", "http://h/x", False), ("rtsp", "rtsp://", False),
    ("webcam", "0", True), ("webcam", "/dev/video2", True), ("webcam", "../../etc/passwd", False),
    ("webcam", "", False), ("file", "/etc/passwd", False)])
def test_source_validation(stype, src, ok):
    if ok:
        assert validate_source(stype, src) == src
    else:
        with pytest.raises(ValueError):
            validate_source(stype, src)


def test_log_filter_redacts_credentials():
    assert redact("open rtsp://admin:pw@10.0.0.1/x failed") == "open rtsp://***:***@10.0.0.1/x failed"
    assert "pw" not in sanitize_error("Cannot open rtsp://admin:pw@10.0.0.1:554/live?a=1 (timeout)")
    rec = logging.LogRecord("t", logging.INFO, "f", 1, "connecting to %s", ("rtsp://u:p@h/x",), None)
    RedactingFilter().filter(rec)
    assert "u:p" not in rec.getMessage()


def test_jwt_kinds_are_not_interchangeable(tmp_path):
    s = make_settings(tmp_path)
    access = create_token(s, "alice", "admin")
    stream = create_token(s, "alice", "admin", kind="stream", minutes=1)
    assert decode_token(s, access)["sub"] == "alice"
    with pytest.raises(jwt.PyJWTError):
        decode_token(s, stream)                    # a stream token is not an API token
    with pytest.raises(jwt.PyJWTError):
        decode_token(s, access, kind="stream")
    expired = create_token(s, "alice", "admin", minutes=-1)
    with pytest.raises(jwt.PyJWTError):
        decode_token(s, expired)
