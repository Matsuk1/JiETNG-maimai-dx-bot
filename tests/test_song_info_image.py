"""Exercise the real handler and route without starting the LINE server."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from modules.commands import handlers
from modules.commands.registry import CORE_COMMANDS


class SongInfoImageTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack

        stack = ExitStack()
        self.addCleanup(stack.close)
        self.download = stack.enter_context(
            patch.object(handlers, "download_attachment", return_value=b"image")
        )
        self.recognize = stack.enter_context(
            patch.object(
                handlers, "recognize_score_image_bytes", return_value={"parsed": {"title": "白ゆき"}}
            )
        )
        self.search = stack.enter_context(
            patch.object(handlers, "search_song", AsyncMock(return_value="song-result"))
        )

    def test_song_info_route_accepts_bare_command(self):
        route = next(cmd for cmd in CORE_COMMANDS if cmd.name == "song_info")
        for text in ('info', 'INFO', 'info 白ゆき'):
            self.assertIsNotNone(route.try_match(text), text)
        self.assertIsNone(route.try_match('userinfo'))

    def test_quoted_info_downloads_image_and_searches_recognized_title(self):
        for text in ('info', 'INFO', ' info '):
            with self.subTest(text=text):
                self.download.reset_mock()
                self.recognize.reset_mock()
                self.search.reset_mock()
                ctx = self.context(text, 'photo-id')
                self.assertEqual(handlers.cmd_song_info(ctx), 'song-result')
                self.download.assert_called_once_with('photo-id')
                self.recognize.assert_called_once_with(b'image', fields=('main_title',))
                self.search.assert_awaited_once_with('user', '白ゆき', 'jp')

    def test_unavailable_photo_is_not_a_song_lookup_failure(self):
        from modules.score_recognition.results import ScoreImageUnavailableError

        self.download.side_effect = ScoreImageUnavailableError()
        ctx = self.context("info", "photo-id")
        ctx.event.provider, ctx.event.conversation = "line", None
        with patch.object(handlers, "get_user_language", return_value="zh"):
            item = handlers.cmd_song_info(ctx)
        self.assertEqual(item["title"], "原图无法获取")
        self.assertIn("info", item["text"])
        self.recognize.assert_not_called()
        self.search.assert_not_awaited()

    def test_text_search_and_bare_command(self):
        self.assertEqual(handlers.cmd_song_info(self.context('info 白ゆき', None)), 'song-result')
        self.download.assert_not_called()
        self.search.assert_awaited_once_with('user', '白ゆき', 'jp')
        self.search.reset_mock()
        self.assertEqual(handlers.cmd_song_info(self.context('info', None)), 'song-result')
        self.search.assert_awaited_once_with('user', '', 'jp')

    @staticmethod
    def context(text, quoted):
        return SimpleNamespace(
            text=text,
            user_id='user',
            mai_ver='jp',
            event=SimpleNamespace(quoted_message_id=quoted),
        )
