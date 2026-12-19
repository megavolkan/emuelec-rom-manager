from types import SimpleNamespace

import pytest

from src.core import scraper as sc


@pytest.mark.parametrize("filename,expected", [
    ("Super Mario World (USA) (Rev 1).sfc", "Super Mario World"),
    ("Legend of Zelda, The - A Link to the Past (USA).sfc", "The Legend of Zelda - A Link to the Past"),
    ("Super_Mario_Bros_3.nes", "Super Mario Bros 3"),
    ("Sonic [!].md", "Sonic"),
])
def test_clean_rom_name(filename, expected):
    assert sc._clean_rom_name(filename) == expected


def test_query_escapes_quotes_and_backslashes():
    q = sc._build_search_query('Say "Hi" \\o/', 19)
    assert 'search "Say \\"Hi\\" \\\\o/";' in q
    assert "where platforms = (19);" in q


def test_pick_best_match_prefers_closest_name():
    games = [{"name": "Super Mario World 2: Yoshi's Island"}, {"name": "Super Mario World"}]
    assert sc._pick_best_match(games, "Super Mario World")["name"] == "Super Mario World"


class FakeResp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.ok = 200 <= status < 300
        self.text = ""

    def json(self):
        return self._payload

    def raise_for_status(self):
        if not self.ok:
            raise sc.requests.HTTPError(str(self.status_code))


class FakeSession:
    def __init__(self, api_responses):
        self.api_responses = list(api_responses)
        self.calls = []
        self.token_calls = 0

    def post(self, url, **kw):
        assert "timeout" in kw, "her istekte timeout olmalı"
        if url == sc.TWITCH_TOKEN_URL:
            self.token_calls += 1
            return FakeResp(200, {"access_token": f"t{self.token_calls}"})
        self.calls.append(kw)
        return self.api_responses.pop(0)


@pytest.fixture
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(sc.time, "sleep", lambda s: slept.append(s))
    return slept


def _scraper(responses):
    s = sc.IGDBScraper("id", "secret")
    s._session = FakeSession(responses)
    return s


def test_retries_on_429_then_succeeds(no_sleep):
    s = _scraper([FakeResp(429, headers={"Retry-After": "1"}), FakeResp(200, [{"name": "X"}])])
    assert s._query("games", "q") == [{"name": "X"}]
    assert 1.0 in no_sleep


def test_gives_up_after_max_retries(no_sleep):
    s = _scraper([FakeResp(429)] * (sc.MAX_RETRIES + 1))
    with pytest.raises(sc.ScraperError):
        s._query("games", "q")


def test_refreshes_token_once_on_401(no_sleep):
    s = _scraper([FakeResp(401), FakeResp(200, [])])
    assert s._query("games", "q") == []
    assert s._session.token_calls == 2


def test_falls_back_to_search_without_platform(no_sleep):
    s = _scraper([FakeResp(200, []), FakeResp(200, [{"name": "Mario"}])])
    res = s.scrape_rom("/sd/snes/Mario (USA).sfc", "snes")
    assert res.name == "Mario"
    assert b"where platforms" in s._session.calls[0]["data"]
    assert b"where platforms" not in s._session.calls[1]["data"]


def test_not_found_raises(no_sleep):
    s = _scraper([FakeResp(200, []), FakeResp(200, [])])
    with pytest.raises(sc.ScraperError, match="bulunamadı"):
        s.scrape_rom("/sd/snes/Yok.sfc", "snes")
