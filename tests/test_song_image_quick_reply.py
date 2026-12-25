from unittest.mock import patch

from gateways.cards.songs import generate_song_image_message


def test_song_images_keep_localized_actions():
    for mode, commands in [('info', ['search-record abc123']), ('record', ['search-song abc123'])]:
        with patch('gateways.cards.songs.select_text', return_value='Localized action'):
            message = generate_song_image_message(
                'abc123', 'https://example.com/full.png', 'https://example.com/preview.png', 'user', mode
            )
        payload = message
        assert payload['type'] == 'image'
        assert payload['originalContentUrl'] == 'https://example.com/full.png'
        assert payload['previewImageUrl'] == 'https://example.com/preview.png'
        actions = [item['action'] for item in payload['quickReply']['items']]
        assert [action['data'] for action in actions] == commands
        assert all(a['type'] == 'postback' and a['label'] == 'Localized action' for a in actions)


def test_quick_reply_image_stays_after_appended_notice():
    from gateways.cards.render import messages
    from modules.messages.results import song_image, text_message

    image = song_image("abc123", "https://example.com/full.png", mode="record")
    sent = messages(dict(language="en", messages=[image, text_message("Notice")]))
    assert [m["type"] for m in sent] == ["text", "image"]
    assert sent[-1]["quickReply"]["items"][0]["action"]["data"] == "search-song abc123"
