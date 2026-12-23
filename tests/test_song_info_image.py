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
            patch.object(handlers, "download_line_message_content", return_value=b"image")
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
        for text in ('info', 'INFO', '白ゆき info', '白ゆきってどんな曲'):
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

    def test_text_search_and_bare_command(self):
        self.assertEqual(handlers.cmd_song_info(self.context('白ゆき info', None)), 'song-result')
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
            event=SimpleNamespace(message=SimpleNamespace(quoted_message_id=quoted)),
        )
