"""Posting through Buffer. The network is faked; nothing here can publish."""
import json

import httpx
import pytest

import poster


class Buffer:
    """Stands in for Buffer's two servers."""

    def __init__(self):
        self.uploads, self.created, self.channels = [], [], [
            {"id": "tt", "service": "tiktok", "name": "me", "isDisconnected": False, "isLocked": False},
            {"id": "ig", "service": "instagram", "name": "me", "isDisconnected": False, "isLocked": False}]
        self.refuse, self.lose, self.status = {}, set(), {}

    def __call__(self, request):
        if request.url.host == "uploads.buffer.com":
            self.uploads.append((request.headers["upload-metadata"], request.content))
            return httpx.Response(201, json={"id": "asset1", "status": "ready"})
        body = json.loads(request.content)
        query, variables = body["query"], body.get("variables") or {}
        if "organizations" in query:
            return httpx.Response(200, json={"data": {"account": {"organizations": [{"id": "org"}]}}})
        if "channels(" in query:
            return httpx.Response(200, json={"data": {"channels": self.channels}})
        if "createPost" in query:
            post = variables["input"]
            channel = post["channelId"]
            if channel in self.lose:
                raise httpx.ReadTimeout("lost", request=request)
            self.created.append(post)
            if channel in self.refuse:
                return httpx.Response(200, json={"data": {"createPost": {"message": self.refuse[channel]}}})
            return httpx.Response(200, json={"data": {"createPost": {"post": {"id": f"post-{channel}"}}}})
        channel = variables["input"]["id"].removeprefix("post-")
        state = self.status.get(channel, "sent")
        return httpx.Response(200, json={"data": {"post": {
            "status": state, "externalLink": f"https://example.com/{channel}" if state == "sent" else None,
            "error": {"message": "the network said no"} if state == "error" else None}}})


@pytest.fixture
def buffer():
    return Buffer()


@pytest.fixture
def final(tmp_path):
    job = tmp_path / "jobs" / "job1"
    job.mkdir(parents=True)
    (job / "final_1080p.mp4").write_bytes(b"the video")
    return job / "final_1080p.mp4"


@pytest.fixture
def keyed(settings, tmp_path):
    settings.buffer_api_key = "key"
    settings.post_caption_file = tmp_path / "caption.txt"
    settings.post_caption_file.write_text("Line one\n\n#gym\n", "utf-8")
    return settings


def send(settings, final, buffer):
    return poster.publish(settings, final, progress=lambda _: None,
                          transport=httpx.MockTransport(buffer), sleep=lambda _: None)


def test_one_upload_two_posts_shared_now_with_the_caption(keyed, final, buffer):
    results = send(keyed, final, buffer)
    assert [content for _, content in buffer.uploads] == [b"the video"]
    tiktok, instagram = buffer.created
    for post in buffer.created:
        assert post["text"] == "Line one\n\n#gym"
        assert (post["mode"], post["schedulingType"]) == ("shareNow", "automatic")
        assert post["assets"] == [{"video": {"id": "asset1"}}]
    assert tiktok["metadata"] == {"tiktok": {"isAiGenerated": True}}
    assert instagram["metadata"] == {"instagram": {"type": "reel", "shouldShareToFeed": True,
                                                   "isAiGenerated": True}}
    assert {name: r["status"] for name, r in results.items()} == {"tiktok": "sent", "instagram": "sent"}
    assert results["tiktok"]["link"] == "https://example.com/tt"


def test_the_ai_label_can_be_turned_off(keyed, final, buffer):
    keyed.post_ai_label = False
    send(keyed, final, buffer)
    assert buffer.created[0]["metadata"] == {"tiktok": {"isAiGenerated": False}}


def test_a_video_already_posted_is_never_posted_again(keyed, final, buffer):
    send(keyed, final, buffer)
    results = send(keyed, final, buffer)
    assert len(buffer.created) == 2 and len(buffer.uploads) == 1
    assert {r["status"] for r in results.values()} == {"sent"}


def test_only_the_network_that_failed_is_retried(keyed, final, buffer):
    buffer.refuse["ig"] = "Instagram needs a creator account"
    first = send(keyed, final, buffer)
    assert first["instagram"] == {"status": "error", "error": "Instagram needs a creator account"}
    assert first["tiktok"]["status"] == "sent"
    buffer.refuse.clear()
    second = send(keyed, final, buffer)
    assert second["instagram"]["status"] == "sent"
    assert [p["channelId"] for p in buffer.created] == ["tt", "ig", "ig"]


def test_a_post_that_fails_at_the_network_can_be_retried(keyed, final, buffer):
    buffer.status["tt"] = "error"
    assert send(keyed, final, buffer)["tiktok"] == {"status": "error", "error": "the network said no"}
    buffer.status.clear()
    assert send(keyed, final, buffer)["tiktok"]["status"] == "sent"


def test_a_lost_answer_is_never_retried_blind(keyed, final, buffer):
    buffer.lose.add("tt")
    assert send(keyed, final, buffer)["tiktok"]["status"] == "unknown"
    buffer.lose.clear()
    assert send(keyed, final, buffer)["tiktok"]["status"] == "unknown"
    assert [p["channelId"] for p in buffer.created] == ["ig"]


def test_a_slow_post_is_checked_again_not_sent_again(keyed, final, buffer):
    buffer.status["tt"] = "sending"
    assert send(keyed, final, buffer)["tiktok"]["status"] == "sending"
    buffer.status.clear()
    assert send(keyed, final, buffer)["tiktok"]["status"] == "sent"
    assert [p["channelId"] for p in buffer.created] == ["tt", "ig"]


@pytest.mark.parametrize("broken", [None, {"isDisconnected": True}, {"isLocked": True}])
def test_a_network_that_is_not_connected_says_so_and_the_other_still_posts(keyed, final, buffer, broken):
    if broken is None:
        buffer.channels.pop(0)
    else:
        buffer.channels[0].update(broken)
    results = send(keyed, final, buffer)
    assert results["tiktok"]["status"] == "error" and "Buffer" in results["tiktok"]["error"]
    assert results["instagram"]["status"] == "sent"


def test_without_a_key_or_a_caption_nothing_is_sent(keyed, final, buffer):
    keyed.buffer_api_key = ""
    with pytest.raises(poster.PostError, match="BUFFER_API_KEY"):
        send(keyed, final, buffer)
    keyed.buffer_api_key, keyed.post_caption_file = "key", final.parent / "missing.txt"
    with pytest.raises(poster.PostError, match="caption"):
        send(keyed, final, buffer)
    assert buffer.uploads == [] and buffer.created == []


def test_a_refused_key_is_reported_without_the_key(keyed, final):
    keyed.buffer_api_key = "secret-key"
    with pytest.raises(poster.PostError) as caught:
        send(keyed, final, lambda request: httpx.Response(401, json={"errors": [{"message": "Unauthorized"}]}))
    assert "Unauthorized" in str(caught.value) and "secret-key" not in str(caught.value)


def test_connected_lists_the_channels_without_posting(keyed, buffer):
    found = poster.connected(keyed, transport=httpx.MockTransport(buffer))
    assert found == {"tiktok": "me", "instagram": "me"} and buffer.created == []
