"""The protocol client against the fake backend: what goes on the wire."""

from __future__ import annotations

import base64
import os
from collections.abc import AsyncIterator

import httpx
import pytest
from fake_ilink import OWNER, TOKEN, FakeILink, aes_decrypt

from lovia_weixin import __version__, ilink


@pytest.fixture
async def link(fake: FakeILink) -> AsyncIterator[ilink.ILink]:
    async with httpx.AsyncClient(transport=fake.transport()) as http:
        yield ilink.ILink(http, base_url="https://bot.example.test", token=TOKEN)


def test_the_version_is_the_protocols_with_ours_behind() -> None:
    assert ilink.CHANNEL_VERSION == f"3.0.0/lovia-weixin-{__version__}"
    assert ilink.BOT_AGENT == f"lovia-weixin/{__version__}"
    # 0x00MMNNPP
    assert ilink.client_version("3.0.0") == 0x030000
    assert ilink.client_version("1.0.11") == 65547
    assert ilink.client_version("3.0.1-beta-1") == 0x030001


async def test_a_bot_request_carries_the_headers_and_base_info(
    fake: FakeILink, link: ilink.ILink
) -> None:
    await link.send_text(OWNER, "你好", context_token="ctx-9")
    request = fake.calls("/sendmessage")[0]
    headers = request["headers"]
    assert request["host"] == "bot.example.test"
    assert headers["authorization"] == f"Bearer {TOKEN}"
    assert headers["authorizationtype"] == "ilink_bot_token"
    assert headers["ilink-app-id"] == "bot"
    assert headers["ilink-app-clientversion"] == str(0x030000)
    assert base64.b64decode(headers["x-wechat-uin"]).decode().isdigit()
    assert request["json"]["base_info"] == {
        "channel_version": ilink.CHANNEL_VERSION,
        "bot_agent": ilink.BOT_AGENT,
    }
    message = request["json"]["msg"]
    assert message["client_id"].startswith("lovia-weixin:")
    del message["client_id"]
    assert message == {
        "from_user_id": "",
        "to_user_id": OWNER,
        "message_type": 2,
        "message_state": 2,
        "context_token": "ctx-9",
        "item_list": [{"type": 1, "text_item": {"text": "你好"}}],
    }


async def test_the_qr_requests_carry_no_token(fake: FakeILink, link: ilink.ILink) -> None:
    found = await link.get_bot_qrcode(["old-token"])
    assert found["qrcode"] == "qr-1"
    request = fake.calls("/get_bot_qrcode")[0]
    # Always the fixed host, whatever the account's own is.
    assert request["host"] == "ilinkai.weixin.qq.com"
    assert request["query"] == {"bot_type": "3"}
    assert request["json"] == {"local_token_list": ["old-token"]}
    assert "authorization" not in request["headers"]
    assert request["headers"]["authorizationtype"] == "ilink_bot_token"

    status = await link.get_qrcode_status("qr-1", base_url=ilink.API_BASE_URL)
    assert status == {"status": "wait"}
    poll = fake.calls("/get_qrcode_status")[0]
    assert poll["method"] == "GET"
    assert poll["query"] == {"qrcode": "qr-1"}
    assert poll["headers"]["ilink-app-id"] == "bot"
    for absent in ("authorization", "authorizationtype", "x-wechat-uin"):
        assert absent not in poll["headers"]


async def test_a_failed_status_poll_reads_as_wait(link: ilink.ILink) -> None:
    # "qr-x" makes the fake raise: a 500.
    assert await link.get_qrcode_status("qr-x", base_url=ilink.API_BASE_URL) == {"status": "wait"}


async def test_send_message_raises_on_a_refusal(fake: FakeILink) -> None:
    async with httpx.AsyncClient(transport=fake.transport()) as http:
        wrong = ilink.ILink(http, token="not-the-token")
        with pytest.raises(ilink.ILinkError, match="ret=-1"):
            await wrong.send_text(OWNER, "hi", context_token=None)


async def test_media_goes_up_encrypted_and_comes_back(fake: FakeILink, link: ilink.ILink) -> None:
    plain = os.urandom(1000) + b"tail"
    up = await link.upload(plain, to=OWNER, media_type=ilink.MEDIA_FILE)

    (asked,) = fake.uploads.values()
    assert asked["media_type"] == 3
    assert asked["to_user_id"] == OWNER
    assert asked["rawsize"] == 1004
    assert asked["filesize"] == 1008 == up.cipher_size
    assert asked["no_need_thumb"] is True
    assert asked["aeskey"] == up.aes_key_hex
    put = fake.calls("/c2c/upload")[0]
    assert put["host"] == "novac2c.cdn.weixin.qq.com"
    # What reached the CDN is the ciphertext, and the fake's own AES opens it.
    cipher = fake.cdn[up.download_param]
    assert cipher != plain
    assert aes_decrypt(cipher, bytes.fromhex(up.aes_key_hex)) == plain

    # A message refers to it with base64 of the key's hex text.
    media = up.media()
    assert base64.b64decode(media["aes_key"]).decode() == up.aes_key_hex
    assert await link.download(media, key=ilink.parse_aes_key(media["aes_key"])) == plain


async def test_inbound_media_in_both_key_forms(fake: FakeILink, link: ilink.ILink) -> None:
    param, key = fake.put_media(b"a picture")
    raw = {"encrypt_query_param": param, "aes_key": base64.b64encode(key).decode()}
    hexed = {
        "encrypt_query_param": param,
        "aes_key": base64.b64encode(key.hex().encode()).decode(),
    }
    for media in (raw, hexed):
        found, parsed = ilink.media_key({"file_item": {"media": media}}, "file")
        assert parsed == key
        assert await link.download(found, key=parsed) == b"a picture"
    # An image's own hex key wins; with no key at all it was sent plain.
    image = {"image_item": {"aeskey": key.hex(), "media": {"encrypt_query_param": param}}}
    assert ilink.media_key(image, "image")[1] == key
    plain = {"image_item": {"media": {"encrypt_query_param": param}}}
    assert ilink.media_key(plain, "image")[1] is None
    with pytest.raises(ilink.ILinkError):
        ilink.media_key({"video_item": {"media": {"encrypt_query_param": param}}}, "video")


def test_padding_always_adds() -> None:
    assert [ilink.padded_size(n) for n in (0, 15, 16, 17)] == [16, 16, 32, 32]
    key = os.urandom(16)
    for size in (0, 15, 16, 17):
        assert len(ilink.encrypt(b"x" * size, key)) == ilink.padded_size(size)
