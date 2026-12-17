"""Seam 3: QrRelay, fed the passport responses the sign-in dialog fetches (tests/fixtures/passport_responses.json).

It turns them into QR code PNGs at fixed paths and the JSON events `login --qr` announces on stderr.

All but check_confirmed were recorded from douyin.com, the 2046 and the face check's ticket during a real Login.
The face-check code itself is in no response: the page draws it, so these tests hand the relay a PNG.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import fixture, load_douyin

douyin = load_douyin()
PASSPORT = "/passport/web/"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def responses() -> dict:
    return fixture("passport_responses.json")


@pytest.fixture
def events() -> list[dict]:
    return []


@pytest.fixture
def relay(tmp_path: Path, events: list[dict]):
    return douyin.QrRelay(tmp_path, announce=lambda event, url: events.append(event))


def test_a_new_login_code_is_written_as_a_png_and_announced(relay, responses, events, tmp_path: Path) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])

    png = tmp_path / "qr.png"
    assert png.read_bytes().startswith(PNG_MAGIC)
    assert events == [{"event": "qr", "path": str(png), "expires_at": "2026-12-17T01:10:40+00:00"}]
    assert relay.phase == "scan"


def test_polling_while_nobody_has_scanned_announces_nothing(relay, responses, events) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    events.clear()

    relay.handle(PASSPORT + "check_qrconnect/", responses["check_new"])

    assert events == []
    assert relay.phase == "scan"


def test_an_expired_code_is_replaced_by_the_fresh_one_the_page_fetched(relay, responses, events, tmp_path: Path) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    first = (tmp_path / "qr.png").read_bytes()

    relay.handle(PASSPORT + "check_qrconnect/", responses["check_expired"])

    assert (tmp_path / "qr.png").read_bytes() != first
    assert events[-1] == {"event": "qr", "path": str(tmp_path / "qr.png"), "expires_at": "2026-12-17T01:11:40+00:00"}
    assert relay.phase == "scan"


def test_after_the_scan_douyin_asks_for_identity_verification(relay, responses, events) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    events.clear()

    relay.handle(PASSPORT + "check_qrconnect/", responses["check_2046"])

    assert relay.phase == "verify"
    assert events == []


def test_the_face_check_code_is_due_once_douyin_issues_its_ticket(relay, responses) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    relay.handle(PASSPORT + "check_qrconnect/", responses["check_2046"])
    assert not relay.face_code_due

    relay.handle("/passport/safe/get_auth_ticket/v1/", responses["get_auth_ticket"])

    assert relay.face_code_due


def test_the_face_check_code_from_the_page_is_written_and_announced(relay, responses, events, tmp_path: Path) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    relay.handle(PASSPORT + "check_qrconnect/", responses["check_2046"])
    relay.handle("/passport/safe/get_auth_ticket/v1/", responses["get_auth_ticket"])

    relay.show_face_code(PNG_MAGIC + b"face check")

    png = tmp_path / "verify-qr.png"
    assert png.read_bytes() == PNG_MAGIC + b"face check"
    assert events[-1] == {"event": "verify_qr", "kind": "face", "path": str(png), "expires_at": None}
    assert not relay.face_code_due
    assert relay.phase == "verify"


def test_polling_during_the_face_check_announces_nothing(relay, responses, events) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    relay.handle(PASSPORT + "check_qrconnect/", responses["check_2046"])
    relay.handle("/passport/safe/get_auth_ticket/v1/", responses["get_auth_ticket"])
    relay.show_face_code(PNG_MAGIC)
    events.clear()

    relay.handle("/passport/safe/verify_auth_ticket/", responses["verify_auth_ticket_pending"])

    assert events == []
    assert not relay.face_code_due


def test_a_confirmed_scan_ends_the_relay(relay, responses, events) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    relay.handle(PASSPORT + "check_qrconnect/", responses["check_2046"])
    relay.handle("/passport/safe/get_auth_ticket/v1/", responses["get_auth_ticket"])
    relay.show_face_code(PNG_MAGIC)
    events.clear()

    relay.handle(PASSPORT + "check_qrconnect/", responses["check_confirmed"])

    assert relay.phase == "confirmed"
    assert events == []


def test_a_code_the_page_never_replaced_goes_stale_shortly_after_it_expires(relay, responses) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    expire_time = responses["get_qrcode"]["data"]["expire_time"]

    assert not relay.stale(now=expire_time - 30)
    assert not relay.stale(now=expire_time + 1)  # the page fetches the next code itself, give it a moment
    assert relay.stale(now=expire_time + 60)


def test_once_confirmed_nothing_is_stale(relay, responses) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    relay.handle(PASSPORT + "check_qrconnect/", responses["check_confirmed"])

    assert not relay.stale(now=responses["get_qrcode"]["data"]["expire_time"] + 600)


def test_a_scanned_code_does_not_go_stale_while_verification_is_pending(relay, responses) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    relay.handle(PASSPORT + "check_qrconnect/", responses["check_2046"])

    assert not relay.stale(now=responses["get_qrcode"]["data"]["expire_time"] + 60)


def test_douyin_repeating_its_verification_answer_keeps_the_face_check_code(relay, responses) -> None:
    relay.handle(PASSPORT + "get_qrcode/", responses["get_qrcode"])
    relay.handle(PASSPORT + "check_qrconnect/", responses["check_2046"])
    relay.handle("/passport/safe/get_auth_ticket/v1/", responses["get_auth_ticket"])
    relay.show_face_code(PNG_MAGIC)

    relay.handle(PASSPORT + "check_qrconnect/", responses["check_2046"])  # the page may keep polling during the face check

    assert relay.showing == "verify_qr"
    assert relay.phase == "verify"
