"""Тесты конвейера заполнения медиа у черновиков."""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from app.bot.keyboards.post_1c_keyboard import get_1c_saved_next_keyboard
from app.bot.keyboards.schedule_keyboard import get_scheduled_post_actions_keyboard
from app.bot.utils.media_fill import (
    clear_media_fill,
    get_media_fill_remaining,
    mark_media_fill_done,
    media_fill_progress,
    set_media_fill_remaining,
)
from app.bot.utils.post_success_ui import (
    build_media_fill_done_keyboard,
    build_media_fill_prompt_keyboard,
    build_post_queued_keyboard,
    build_post_ready_keyboard,
)


class MediaFillUserDataTest(unittest.TestCase):
    def setUp(self):
        self.bot = MagicMock()
        self.bot.user_data = {}

    def test_remaining_queue_and_progress(self):
        set_media_fill_remaining(self.bot, 1, ["a", "b", "c"], total=3)
        self.assertEqual(get_media_fill_remaining(self.bot, 1), ["a", "b", "c"])
        self.assertEqual(media_fill_progress(self.bot, 1), (1, 3))

        left = mark_media_fill_done(self.bot, 1, "a")
        self.assertEqual(left, ["b", "c"])
        self.assertEqual(media_fill_progress(self.bot, 1), (2, 3))

        clear_media_fill(self.bot, 1)
        self.assertEqual(get_media_fill_remaining(self.bot, 1), [])

    def test_fifo_order_preserved_from_pending_list(self):
        """Конвейер и очередь должны идти от старых черновиков к новым."""
        from app.utils.price_tag_1c_parser import split_drafts_by_media

        drafts = [
            {"id": "old-11", "photos": [], "videos": []},
            {"id": "mid-13", "photos": ["p"], "videos": []},
            {"id": "new-16", "photos": [], "videos": []},
        ]
        ready, awaiting = split_drafts_by_media(drafts)
        self.assertEqual([d["id"] for d in awaiting], ["old-11", "new-16"])
        self.assertEqual([d["id"] for d in ready], ["mid-13"])


class MediaFillKeyboardsTest(unittest.TestCase):
    def test_done_keyboard_has_schedule_and_queue(self):
        kb = build_media_fill_done_keyboard("pid-1", remaining=2)
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertIn("schedule_post_pid-1", cbs)
        self.assertIn("add_to_queue_pid-1", cbs)
        self.assertIn("media_fill_next", cbs)

    def test_done_keyboard_without_remaining(self):
        kb = build_media_fill_done_keyboard("pid-1", remaining=0)
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertNotIn("media_fill_next", cbs)
        self.assertIn("schedule_post_pid-1", cbs)

    def test_prompt_keyboard(self):
        kb = build_media_fill_prompt_keyboard()
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertIn("media_fill_skip", cbs)
        self.assertIn("media_fill_stop", cbs)

    def test_post_ready_with_media_fill_remaining(self):
        kb = build_post_ready_keyboard("x", media_fill_remaining=3)
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertIn("media_fill_next", cbs)

    def test_queued_keyboard_resume(self):
        kb = build_post_queued_keyboard("x", media_fill_remaining=4)
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertIn("media_fill_resume", cbs)

    def test_scheduled_actions_resume(self):
        kb = get_scheduled_post_actions_keyboard("x", media_fill_remaining=1)
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertIn("media_fill_resume", cbs)

    def test_1c_saved_keyboard_has_fill(self):
        kb = get_1c_saved_next_keyboard()
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertIn("media_fill_start", cbs)


if __name__ == "__main__":
    unittest.main()
