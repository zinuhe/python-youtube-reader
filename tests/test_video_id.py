import pytest

from app.video_id import parse_video_id

ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={ID}",
        f"https://youtube.com/watch?v={ID}&t=42s&list=PL123",
        f"https://m.youtube.com/watch?feature=share&v={ID}",
        f"https://music.youtube.com/watch?v={ID}",
        f"https://youtu.be/{ID}",
        f"https://youtu.be/{ID}?si=abc",
        f"https://www.youtube.com/shorts/{ID}",
        f"https://www.youtube.com/embed/{ID}",
        f"https://www.youtube-nocookie.com/embed/{ID}",
        f"https://www.youtube.com/live/{ID}?feature=share",
        f"  http://www.YouTube.com/watch?v={ID}  ",
    ],
)
def test_finds_the_id(url: str) -> None:
    assert parse_video_id(url) == ID


@pytest.mark.parametrize(
    "url",
    [
        "",
        "dQw4w9WgXcQ",
        "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
        "https://example.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQextra",
        "https://www.youtube.com/@channel",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/shorts/../etc/passwd",
        "https://youtu.be/",
    ],
)
def test_rejects_what_is_not_a_video_link(url: str) -> None:
    with pytest.raises(ValueError):
        parse_video_id(url)


def test_messages_are_in_spanish() -> None:
    with pytest.raises(ValueError, match="http"):
        parse_video_id("youtube.com/watch?v=dQw4w9WgXcQ")
    with pytest.raises(ValueError, match="YouTube"):
        parse_video_id("https://example.com/x")
