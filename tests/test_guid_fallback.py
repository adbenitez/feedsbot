"""Tests for GUID hash fallback when RSS/Atom feeds omit pubDate."""

import importlib.util
import sys
import types
from pathlib import Path

import feedparser


def _load_util():
    try:
        from feedsbot import util

        return util
    except ModuleNotFoundError:
        pass

    root = Path(__file__).resolve().parent.parent
    pkg_dir = root / "feedsbot"

    if "deltachat2" not in sys.modules:
        fake_dc = types.ModuleType("deltachat2")
        fake_dc.Bot = object
        fake_dc.JsonRpcError = Exception
        fake_dc.MsgData = object
        sys.modules["deltachat2"] = fake_dc

    if "feedsbot" not in sys.modules:
        fake_pkg = types.ModuleType("feedsbot")
        fake_pkg.__path__ = [str(pkg_dir)]
        sys.modules["feedsbot"] = fake_pkg

    if "feedsbot.orm" not in sys.modules:
        orm_spec = importlib.util.spec_from_file_location(
            "feedsbot.orm", pkg_dir / "orm.py"
        )
        orm_mod = importlib.util.module_from_spec(orm_spec)
        sys.modules["feedsbot.orm"] = orm_mod
        orm_spec.loader.exec_module(orm_mod)

    util_spec = importlib.util.spec_from_file_location(
        "feedsbot.util", pkg_dir / "util.py"
    )
    util_mod = importlib.util.module_from_spec(util_spec)
    sys.modules["feedsbot.util"] = util_mod
    util_spec.loader.exec_module(util_mod)
    return util_mod


def _rss_without_dates(items):
    body = "\n".join(items)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>No Dates Feed</title>
    <link>https://example.com/</link>
    <description>Feed without pubDate fields</description>
    {body}
  </channel>
</rss>"""


def test_rss_without_pubdate_uses_guid_hash():
    util = _load_util()
    initial = feedparser.parse(
        _rss_without_dates(
            [
                "<item><title>Post 2</title><guid>p2</guid><link>https://example.com/2</link></item>",
                "<item><title>Post 1</title><guid>p1</guid><link>https://example.com/1</link></item>",
            ]
        )
    )

    latest = util.get_latest_entry(initial.entries)
    assert latest is not None
    assert latest.startswith(util.GUID_PREFIX)

    # Same feed produces no new entries
    assert util.get_new_entries(initial.entries, latest) == []

    # Old entries start from the last seen guid onward
    old = util.get_old_entries(initial.entries, latest)
    assert [e["title"] for e in old] == ["Post 2", "Post 1"]

    # Two prepended new items return only those two items
    updated = feedparser.parse(
        _rss_without_dates(
            [
                "<item><title>Post 4</title><guid>p4</guid><link>https://example.com/4</link></item>",
                "<item><title>Post 3</title><guid>p3</guid><link>https://example.com/3</link></item>",
                "<item><title>Post 2</title><guid>p2</guid><link>https://example.com/2</link></item>",
                "<item><title>Post 1</title><guid>p1</guid><link>https://example.com/1</link></item>",
            ]
        )
    )
    new_entries = util.get_new_entries(updated.entries, latest)
    assert [e["title"] for e in new_entries] == ["Post 4", "Post 3"]

    new_latest = util.get_latest_entry(new_entries)
    assert new_latest != latest
    assert util.get_new_entries(updated.entries, new_latest) == []


def test_guid_missing_in_feed_returns_all_entries():
    util = _load_util()
    old_feed = feedparser.parse(
        _rss_without_dates(["<item><title>Old</title><guid>old</guid></item>"])
    )
    latest = util.get_latest_entry(old_feed.entries)
    assert latest is not None

    rotated = feedparser.parse(
        _rss_without_dates(
            [
                "<item><title>New A</title><guid>a</guid></item>",
                "<item><title>New B</title><guid>b</guid></item>",
            ]
        )
    )
    assert [e["title"] for e in util.get_new_entries(rotated.entries, latest)] == [
        "New A",
        "New B",
    ]
    assert [e["title"] for e in util.get_old_entries(rotated.entries, latest)] == [
        "New A",
        "New B",
    ]


def test_guid_fallback_to_link_and_title():
    util = _load_util()
    feed = feedparser.parse(
        _rss_without_dates(
            [
                "<item><title>Only Link</title><link>https://example.com/x</link></item>",
                "<item><title>Only Title</title></item>",
            ]
        )
    )
    latest = util.get_latest_entry(feed.entries)
    assert latest is not None and latest.startswith(util.GUID_PREFIX)
    assert util.get_new_entries(feed.entries, latest) == []


def test_rss_with_pubdate_preserves_date_behavior():
    util = _load_util()
    feed = feedparser.parse("""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Dated Feed</title>
    <item>
      <title>Newer</title>
      <guid>n2</guid>
      <pubDate>Tue, 20 May 2025 12:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Older</title>
      <guid>n1</guid>
      <pubDate>Mon, 19 May 2025 12:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>""")
    latest = util.get_latest_entry(feed.entries)
    assert latest == util.get_latest_date(feed.entries)
    assert latest is not None and not latest.startswith(util.GUID_PREFIX)

    older_tuple = feed.entries[1]["published_parsed"]
    assert [e["title"] for e in util.get_new_entries(feed.entries, older_tuple)] == [
        "Newer"
    ]
    assert [
        e["title"]
        for e in util.get_new_entries(feed.entries, " ".join(map(str, older_tuple)))
    ] == ["Newer"]
    assert [e["title"] for e in util.get_old_entries(feed.entries, older_tuple)] == [
        "Older"
    ]
