"""Friend views use only the snapshot or the Best 50 shared with this viewer."""

from types import SimpleNamespace

import pytest
from lxml import html

from modules.application import create_app
from modules.catalog import noteshub
from modules.platform import locale, review, service, store
from modules.platform.game_friends import GameFriends


def rows():
    return [dict(name=f"Song {i}", type="dx", difficulty="master", ra=200 if i < 40 else 300,
                 new_song=i >= 40, score="99.0000%", dx_score="234/450", internalLevelValue=14)
            for i in range(60)]


@pytest.fixture
def friends(monkeypatch):
    viewer = SimpleNamespace(uid="viewer", id="v", region="jp", label="Viewer")
    other = SimpleNamespace(uid="other", id="f", region="intl", label="Friend")
    state = SimpleNamespace(data={}, accepted=True, scores=rows())

    def records(p, kind):
        assert p == other and kind == "b50" and state.accepted
        assert state.data.get("allow_mention_score_query", True)
        return rows()[:35] + rows()[40:55]

    def context(self, member):
        if not member:
            return dict(game_tab=True, favorites=[dict(key=str(i), name=f"Player {i}", rating=11500, rating_image="gold_1.png")
                                                   for i in range(30)])
        return dict(game_tab=True, game_key=member, friend="Player", title="Player",
                    game_profile=dict(name="Player", rating=11500, rating_image="gold_1.png"), game_scores=state.scores)

    monkeypatch.setenv("JIETNG_SITE_ENABLED", "1")
    monkeypatch.setattr(service, "require_session", lambda: "viewer")
    monkeypatch.setattr(review, "developer", lambda aid: None)
    monkeypatch.setattr(store, "profile", lambda aid, fid=None: other if fid == "f" else viewer)
    monkeypatch.setattr(store, "one", lambda *_: ("other",) if state.accepted else None)
    monkeypatch.setattr(store, "rows", lambda *_: [("f", state.accepted, True, "other")])
    monkeypatch.setattr(locale, "get_user_field", lambda uid, key, default: default)
    monkeypatch.setattr(service, "get_user", lambda uid: state.data if uid == "other" else {})
    monkeypatch.setattr(service, "summary", lambda p: dict(id=p.id, syncable=True, bound=True, region=p.region))
    monkeypatch.setattr(service, "records", records)
    monkeypatch.setattr(GameFriends, "__init__", lambda self, p: None)
    monkeypatch.setattr(GameFriends, "context", context)
    monkeypatch.setattr(noteshub, "link_records", lambda *_: None)
    app = create_app()
    app.testing = True
    return app.test_client(), state


@pytest.mark.parametrize("query", ["tab=game&member=key", "friend=f"])
def test_friend_score_tabs(friends, query):
    client, _ = friends
    for lang in locale.HTML:
        headers = {"Accept-Language": lang, "X-JiETNG-Fragment": "page"}
        listing = html.fromstring(client.get("/player/friends?" + query, headers=headers).text)
        tabs = listing.xpath("//*[@data-friend-scores]//a")
        assert [t.text for t in tabs] == [locale.translate(k, lang) for k in ("成绩列表", "分数构成")]
        assert tabs[0].get("aria-current") == "page"
        view = html.fromstring(client.get(tabs[1].get("href"), headers=headers).text)
        assert view.xpath("//*[@data-friend-scores]//a[2]/@aria-current") == ["page"]
        assert view.xpath("//section[contains(@class,'breakdown')]/div/b/text()") == ["11500"]
        assert view.xpath("//summary/span/text()") == ["BEST 15", "BEST 35"]
        links = view.xpath("//a[@data-score-sheet]/@href")
        assert len(links) == 50 and all(query.split("&")[-1] in link for link in links)
        assert "Song 59" not in view.text_content()


def test_game_breakdown_ignores_filters_but_keeps_list_state(friends):
    client, state = friends
    url = "/player/friends?tab=game&member=key&section=rating&n=2&q=Song&diff=expert&diff=basic&next=1"
    view = html.fromstring(client.get(url).text)
    assert "11500" in view.text_content() and len(view.xpath("//a[@data-score-sheet]")) == 50
    back = view.xpath("//*[@data-friend-scores]//a[1]/@href")[0]
    assert all(k in back for k in ("n=2", "q=Song", "diff=expert", "diff=basic")) and "next=" not in back
    assert "section=rating" in view.xpath("//form[@class='load-favorites']/@action")[0]
    state.scores = []
    assert "暂无成绩" in client.get(url).text
    state.scores = None
    assert "正在读取好友成绩" in client.get(url).text


def test_sharing_is_checked_for_every_web_view(friends):
    client, state = friends
    for accepted, data in ((False, {}), (True, {"allow_mention_score_query": False}), (True, None)):
        state.accepted, state.data = accepted, data
        for query in ("friend=f", "friend=f&section=rating"):
            result = client.get("/player/friends?" + query).text
            assert "data-friend-scores" not in result and "Song 0" not in result
            if accepted:
                assert "成绩未公开" in result
        assert client.get("/player/score?friend=f&title=Song+0&type=dx&diff=master").status_code == 404
