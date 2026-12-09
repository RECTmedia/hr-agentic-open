from urllib.parse import parse_qs, urlsplit

from app import calcom


def test_booking_link_adds_prefill_and_metadata():
    url = calcom.booking_link("https://cal.com/ceo+hr", "app-1", "Ani Putri", "ani@example.com")
    q = parse_qs(urlsplit(url).query)
    assert url.startswith("https://cal.com/ceo+hr?")
    assert q == {
        "name": ["Ani Putri"],
        "email": ["ani@example.com"],
        "metadata[application_id]": ["app-1"],
        "metadata[kind]": ["interview"],
    }


def test_booking_link_keeps_existing_query_and_skips_missing_name():
    for name in (None, "  "):
        url = calcom.booking_link("https://cal.com/ceo+hr?duration=30", "app-1", name, "ani@example.com")
        q = parse_qs(urlsplit(url).query)
        assert q["duration"] == ["30"]
        assert "name" not in q
        assert q["email"] == ["ani@example.com"]


def test_booking_link_replaces_prefill_and_metadata_in_the_base():
    url = calcom.booking_link(
        "https://cal.com/ceo+hr?metadata[application_id]=old&name=X&email=x@example.com&metadata[kind]=y&duration=30",
        "app-1", "Ani Putri", "ani@example.com",
    )
    assert parse_qs(urlsplit(url).query) == {
        "duration": ["30"],
        "name": ["Ani Putri"],
        "email": ["ani@example.com"],
        "metadata[application_id]": ["app-1"],
        "metadata[kind]": ["interview"],
    }
