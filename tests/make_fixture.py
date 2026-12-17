"""Generate a synthetic Bookmarks response shaped like X's GraphQL output."""
import json
import sys


def tweet(i, handle, name, text, media=None, wrapped=False):
    t = {
        "__typename": "Tweet",
        "rest_id": str(1000 + i),
        "core": {"user_results": {"result": {"legacy": {
            "screen_name": handle, "name": name}}}},
        "legacy": {
            "full_text": text,
            "created_at": "Tue Nov 18 14:02:11 +0000 2026",
            "id_str": str(1000 + i),
            "extended_entities": {"media": media or []},
        },
    }
    if wrapped:
        t = {"__typename": "TweetWithVisibilityResults", "tweet": t}
    return {"entryId": f"tweet-{1000 + i}", "content": {"itemContent": {
        "tweet_results": {"result": t}}}}


def photo(n):
    return {"type": "photo",
            "media_url_https": f"https://pbs.twimg.com/media/fixture{n}.jpg"}


def video(n):
    return {"type": "video", "media_url_https": f"https://pbs.twimg.com/p{n}.jpg",
            "video_info": {"variants": [
                {"content_type": "application/x-mpegURL", "url": "x.m3u8"},
                {"content_type": "video/mp4", "bitrate": 256000,
                 "url": f"https://video.twimg.com/lo{n}.mp4"},
                {"content_type": "video/mp4", "bitrate": 2176000,
                 "url": f"https://video.twimg.com/hi{n}.mp4"}]}}


def build():
    entries = [
        tweet(1, "zachlieberman", "Zach Lieberman", "Hand tracking sketch", [photo(1)]),
        tweet(2, "mazboota_dc", "Mazboota", "Cairo underground set tonight",
              [photo(2), photo(3)]),
        tweet(3, "jakubkrehel", "Jakub", "Shader tip: smoothstep", [video(1)], True),
        tweet(4, "someone", "Some One", "Plain text, no media"),
        tweet(5, "realmadrid", "Real Madrid", "Match day", [photo(4)]),
    ]
    entries.append({"entryId": "cursor-bottom-1", "content": {
        "cursorType": "Bottom", "value": "DAABCgABG_next"}})
    return {"data": {"bookmark_timeline_v2": {"timeline": {"instructions": [
        {"type": "TimelineAddEntries", "entries": entries}]}}}}


if __name__ == "__main__":
    json.dump(build(), sys.stdout, indent=1)
