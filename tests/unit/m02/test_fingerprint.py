"""T02-04: failure fingerprints are stable across runs (AC-M02-04)."""

import hashlib

from factory.sandbox.fingerprint import fingerprint, normalise


def test_ac_m02_04_same_failure_different_temp_paths_and_timestamps():
    a = ("OSError: /tmp/pytest-of-u/pytest-3/test_x0/db.sqlite locked at "
         "2026-12-11T10:00:00.123Z (object at 0x7f3a2c1d9e80)")
    b = ("OSError: /tmp/pytest-of-u/pytest-17/test_x0/db.sqlite locked at "
         "2026-12-12T08:30:59.999Z (object at 0x7f00deadbeef)")
    assert fingerprint("tests.t::test_x", a) == fingerprint("tests.t::test_x", b)


def test_ac_m02_04_windows_temp_paths():
    a = r"cannot open C:\Users\ann\AppData\Local\Temp\pytest-1\x.db"
    b = r"cannot open C:\Users\bob\AppData\Local\Temp\pytest-9\x.db"
    assert fingerprint("t", a) == fingerprint("t", b)


def test_ac_m02_04_macos_temp_paths_and_uuids():
    a = "/var/folders/ab/xyz/T/run 1b4e28ba-2fa1-11d2-883f-0016d3cca427 failed"
    b = "/var/folders/cd/uvw/T/run 6fa459ea-ee8a-3ca4-894e-db77e160355e failed"
    assert fingerprint("t", a) == fingerprint("t", b)


def test_different_tests_or_messages_differ():
    assert fingerprint("t1", "boom") != fingerprint("t2", "boom")
    assert fingerprint("t", "KeyError: 'a'") != fingerprint("t", "ValueError: 'a'")


def test_fingerprint_is_sha1_of_id_and_normalised_message():
    expected = hashlib.sha1(b"t\nassert N == N").hexdigest()
    assert fingerprint("t", "assert 400 == 409") == expected


def test_normalise_collapses_whitespace_and_times():
    assert normalise("took  12:30:01.5   ms\n") == "took <time> ms"
