"""807: фото без видео, без пяти ретраев, один video ID для стены и товара."""
from __future__ import annotations

import inspect
import unittest
from unittest.mock import MagicMock, patch

from app.scheduler.platform_worker import PlatformWorker
from app.utils.vk_video_limit import is_vk_video_upload_limit_error
from app.workers.vk.product_publisher import VKProductPublisher
from app.workers.vk.publisher import VKPublisher


class VkVideoLimitDetectTest(unittest.TestCase):
    def test_detects_api_code_807(self):
        exc = MagicMock()
        exc.code = 807
        self.assertTrue(is_vk_video_upload_limit_error(exc))

    def test_detects_message_807(self):
        self.assertTrue(
            is_vk_video_upload_limit_error("[807] Video upload is not available")
        )

    def test_ignores_other_errors(self):
        exc = MagicMock()
        exc.code = 9
        self.assertFalse(is_vk_video_upload_limit_error(exc))
        self.assertFalse(is_vk_video_upload_limit_error("flood control"))


class VkPhotoOnlyOnLimitTest(unittest.TestCase):
    def test_wall_strict_allows_807_without_aborting_photos(self):
        src = inspect.getsource(VKPublisher.publish_post)
        self.assertIn("video_limit_hit", src)
        self.assertIn("failed_video_ids and not video_limit_hit", src)
        self.assertIn("defer_video=video_limit_hit", src)
        self.assertIn("video_id=shared_video_id", src)

    def test_market_reuses_wall_video_id(self):
        src = inspect.getsource(VKProductPublisher.publish_product_to_vk)
        self.assertIn("Reusing wall video", src)
        self.assertIn("video deferred (807)", src)
        self.assertIn("enqueue_vk_video_backfill", src)


class VkQueueRetryOnLimitTest(unittest.TestCase):
    def test_vk_807_does_not_requeue_five_times(self):
        qm = MagicMock()
        worker = PlatformWorker("vk", qm)
        with patch(
            "app.workers.vk.publisher.last_vk_publish_error",
            return_value="[807] video upload unavailable",
        ):
            worker._handle_publish_failure(21, "post-vk", "Failed to publish")
        qm.requeue_for_retry.assert_not_called()
        qm.mark_as_failed.assert_called_once()

    def test_vk_other_failure_still_requeues(self):
        qm = MagicMock()
        qm.requeue_for_retry.return_value = True
        worker = PlatformWorker("vk", qm)
        with patch(
            "app.workers.vk.publisher.last_vk_publish_error",
            return_value="photo upload failed",
        ), patch.object(worker, "_platform_interval_seconds", return_value=180):
            worker._handle_publish_failure(22, "post-vk", "Failed to publish")
        qm.requeue_for_retry.assert_called_once()
        qm.mark_as_failed.assert_not_called()


class VkBackfillWorkerWiringTest(unittest.TestCase):
    def test_orchestrator_starts_backfill_worker(self):
        from app.scheduler.orchestrator import PublicationOrchestrator

        src = inspect.getsource(PublicationOrchestrator.start_workers)
        self.assertIn("vk_video_backfill", src)
        stop_src = inspect.getsource(PublicationOrchestrator.stop)
        self.assertIn("vk_video_backfill_worker.stop", stop_src)
