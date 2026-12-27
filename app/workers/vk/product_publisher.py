import vk_api
import logging
import aiohttp
import asyncio
import requests
import time
import re
import json
import os
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from typing import List, Optional, Dict, Tuple, Any

from vk_api.exceptions import ApiError

from app.config.settings import (
    VK_MARKET_ACCESS_TOKEN,
    API_HOST,
    API_PORT,
    VK_MARKET_ENABLED,
    VK_MARKET_AUTO_CATEGORY,
    VK_MARKET_AUTO_COLLECTION,
)
from app.db.database import SessionLocal
from app.db.post_queries import fetch_post, fetch_product_row_by_post_id
from app.utils.product_parser import parse_product_data
from app.utils.vk_client import (
    get_market_vk_session,
    resolved_vk_group_id_int,
)
from app.utils.vk_api_guard import after_vk_error, before_vk_call
from app.utils.vk_flood_gate import note_exception as note_vk_flood
from app.utils.vk_flood_gate import raise_if_blocked as raise_if_vk_flood_blocked

from app.workers.vk.upload_retry import (
    VK_API_CALL_TIMEOUT,
    VK_MARKET_POST_TIMEOUT,
    VK_MARKET_UPLOAD_ATTEMPTS,
    vk_upload_backoff_seconds,
)

logger = logging.getLogger(__name__)

# #region agent log
_DEBUG_LOG_PATH = "/app/.cursor/debug-de3599.log"


def _agent_dbg(hypothesis_id: str, location: str, message: str, data: Optional[Dict] = None) -> None:
    try:
        import time as _t

        payload = {
            "sessionId": "de3599",
            "runId": "pre-fix",
            "hypothesisId": hypothesis_id,
            "location": location,
            "message": message,
            "data": data or {},
            "timestamp": int(_t.time() * 1000),
        }
        with open(_DEBUG_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


# #endregion


def _vk_upload_strict_mode() -> bool:
    try:
        from app.services.settings_service import get_settings_service

        return get_settings_service().is_vk_upload_strict_mode()
    except Exception:
        from app.config.settings import VK_UPLOAD_STRICT_MODE

        return bool(VK_UPLOAD_STRICT_MODE)


class VKProductPublisher:
    """Class for publishing products to VK Market."""

    def __init__(self):
        """Initialize VK API session."""
        self.group_id = resolved_vk_group_id_int()
        self.owner_id = -self.group_id
        self.vk_session = get_market_vk_session(api_version="5.199")
        self.vk = self.vk_session.get_api()
        self.upload = vk_api.VkUpload(self.vk_session)
        self._categories_cache = None
        self._albums_cache = None
        self._last_api_call = 0
        self._min_api_interval = 3  # Минимальный интервал между запросами к API (секунды)
        self._last_video_upload_error = None

    async def _wait_for_api_interval(self):
        """Ожидание минимального интервала между запросами к API."""
        elapsed = time.time() - self._last_api_call
        if elapsed < self._min_api_interval:
            wait_time = self._min_api_interval - elapsed
            await asyncio.sleep(wait_time)
        self._last_api_call = time.time()

    async def _await_vk_step(self, step: str, coro, timeout: float):
        """Синхронный шаг VK API с жёстким лимитом времени."""
        try:
            return await asyncio.wait_for(coro, timeout=timeout)
        except Exception as exc:
            logger.warning(
                "VK Market step %s failed: %s: %s",
                step,
                type(exc).__name__,
                str(exc)[:200],
            )
            raise

    def _coerce_saved_market_photo_list(self, raw: object, _depth: int = 0) -> List[Dict]:
        """Ответ saveMarketPhoto / saveProductPhoto → список {id, owner_id} для market.add."""
        if _depth > 8:
            return []
        if isinstance(raw, list):
            out: List[Dict] = []
            for el in raw:
                if isinstance(el, dict) and "id" in el and "owner_id" in el:
                    out.append(el)
                elif isinstance(el, dict):
                    out.extend(self._coerce_saved_market_photo_list(el, _depth + 1))
            return out

        if not isinstance(raw, dict):
            return []

        def _as_photo_row(d: dict) -> Optional[Dict]:
            if "photo_id" in d and "owner_id" in d:
                return {"id": d["photo_id"], "owner_id": d["owner_id"]}
            if "id" in d:
                oid = d.get("owner_id")
                if oid is None:
                    oid = self.owner_id
                return {"id": d["id"], "owner_id": oid}
            return None

        row = _as_photo_row(raw)
        if row:
            return [row]

        for nk in ("response", "photo", "photos", "picture", "result", "data", "image", "item"):
            v = raw.get(nk)
            if v is None:
                continue
            sub = self._coerce_saved_market_photo_list(v, _depth + 1)
            if sub:
                return sub

        return []

    def _save_market_uploaded_product_photo(self, upload_data: dict) -> List[Dict]:
        """
        Сохранить фото товара после POST на upload_url.

        Классический ответ (photos.getMarketUploadServer): есть строка photo + server + hash → photos.saveMarketPhoto.
        Новый ответ (market.getProductPhotoUploadServer): часто нет ключа photo → market.saveProductPhoto
        с параметром upload_response (JSON всего ответа upload-сервера; иначе VK: «upload_response is undefined»).
        """
        gid = self.group_id
        if upload_data.get("photo") is not None:
            save_params = {
                "group_id": gid,
                "photo": upload_data["photo"],
                "server": upload_data["server"],
                "hash": upload_data["hash"],
            }
            raw = self.vk.photos.saveMarketPhoto(**save_params)
        else:
            upload_response_json = json.dumps(upload_data, ensure_ascii=False)
            params: Dict = {
                "group_id": gid,
                "upload_response": upload_response_json,
            }
            raw = self.vk.market.saveProductPhoto(**params)

        return self._coerce_saved_market_photo_list(raw)

    async def download_telegram_file(self, file_id):
        """Download file from Telegram by file_id."""
        # Используем ту же логику, что и в VKPublisher
        bot = None
        try:
            from app.config.settings import TELEGRAM_BOT_TOKEN
            from aiogram import Bot
            bot = Bot(token=TELEGRAM_BOT_TOKEN)

            file_info = await bot.get_file(file_id)
            file_path = file_info.file_path
            file_url = f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}"

            async with aiohttp.ClientSession() as session:
                try:
                    import ssl
                    ssl_context = ssl.create_default_context()
                    ssl_context.check_hostname = False
                    ssl_context.verify_mode = ssl.CERT_NONE

                    async with session.get(file_url, ssl=ssl_context) as response:
                        if response.status == 200:
                            return await response.read()
                    logger.error(f"Failed to download file from Telegram: {response.status}")
                    return None
                except Exception as e:
                    logger.error(f"Error downloading file from Telegram: {str(e)}")
                    return None
        except Exception as e:
            logger.error(f"Error downloading file {file_id} from Telegram: {str(e)}")
            return None
        finally:
            if bot:
                await bot.session.close()

    async def _download_telegram_file_with_retry(self, file_id, attempts: int = 3):
        """Повторить временно неудачное скачивание файла из Telegram."""
        for attempt in range(1, attempts + 1):
            data = await self.download_telegram_file(file_id)
            if data:
                return data
            if attempt < attempts:
                logger.warning(
                    "Telegram media download failed (attempt %s/%s), retrying",
                    attempt,
                    attempts,
                )
                await asyncio.sleep(attempt)
        return None

    @staticmethod
    def _is_retryable_upload_error(exc: BaseException) -> bool:
        code = getattr(exc, "code", None)
        message = str(exc).lower()
        # Flood (9) не повторяем: повторы продлевают окно, работает стоп-кран.
        if code == 9 or "flood control" in message:
            return False
        return (
            isinstance(exc, requests.RequestException)
            or isinstance(exc, TimeoutError)
            or code in {6, 8, 10, 29}
            or (code == 100 and "photo is undefined" in message)
            or "timeout" in message
            or "timed out" in message
            or "temporar" in message
            or "connection" in message
        )

    def _get_market_upload_server_sync(self) -> Dict:
        params = {"group_id": self.group_id}
        try:
            return self.vk.market.getProductPhotoUploadServer(**params)
        except ApiError as exc:
            err_code = getattr(exc, "code", None)
            if err_code is None and isinstance(getattr(exc, "error", None), dict):
                err_code = exc.error.get("error_code")
            if err_code == 3:
                return self.vk.photos.getMarketUploadServer(**params)
            raise

    @staticmethod
    def _post_market_photo_sync(upload_url: str, temp_file: str) -> Tuple[int, Dict]:
        with open(temp_file, "rb") as photo_file:
            response = requests.post(
                upload_url,
                files={"file": photo_file},
                timeout=VK_MARKET_POST_TIMEOUT,
            )
        response.raise_for_status()
        return response.status_code, response.json()

    def _upload_product_video_sync(self, temp_file: str, name: str) -> Dict:
        return self.upload.video(
            video_file=temp_file,
            name=name,
            description="Product video",
            group_id=self.group_id,
        )

    def get_market_categories(self) -> Optional[Dict]:
        """
        Получить список категорий товаров через market.getCategories.

        Returns:
            Словарь с категориями или None
        """
        if self._categories_cache:
            return self._categories_cache

        try:
            # Используем синхронный вызов, так как метод вызывается из синхронного контекста
            elapsed = time.time() - self._last_api_call
            if elapsed < self._min_api_interval:
                time.sleep(self._min_api_interval - elapsed)
            self._last_api_call = time.time()

            response = self.vk.market.getCategories()
            self._categories_cache = response
            return response
        except Exception as e:
            logger.error(f"Error getting market categories: {str(e)}")
            return None

    def find_category_id(self, category_name: str) -> Optional[int]:
        """
        Найти ID категории по названию.

        Важно: VK требует листовую категорию (без children). Родитель вроде
        «Смартфоны и гаджеты» API принимает, но в UI поле «Категория» остаётся пустым.

        Args:
            category_name: Название категории (например, "Смартфоны")

        Returns:
            ID категории или None
        """
        if not category_name:
            return None

        # Получаем категории через API
        categories = self.get_market_categories()
        if not categories:
            logger.warning("Could not get categories from VK API, category will be determined by VK")
            return None

        # Обрабатываем структуру ответа от VK API
        # API может возвращать либо dict с 'response' -> 'items', либо список напрямую
        items = None
        if isinstance(categories, dict):
            if 'response' in categories:
                if 'items' in categories['response']:
                    items = categories['response']['items']
                else:
                    items = categories['response']
            elif 'items' in categories:
                items = categories['items']
        elif isinstance(categories, list):
            items = categories

        if not items:
            logger.warning("No category items found in API response")
            return None

        # Парсим дерево категорий
        category_lower = category_name.lower().strip()

        # Маппинг русских названий на английские для поиска в API
        name_mapping = {
            'смартфоны': ['смартфон', 'smartphone', 'телефон', 'phone', 'мобильный телефон'],
            'планшеты': ['планшет', 'tablet', 'ipad'],
            'ноутбуки': ['ноутбук', 'laptop', 'macbook'],
            'часы': ['часы', 'watch', 'apple watch'],
            'наушники': ['наушники', 'headphones', 'airpods', 'earbuds'],
            'компьютеры': ['компьютер', 'computer', 'pc', 'desktop', 'imac']
        }

        search_terms = name_mapping.get(category_lower, [category_lower])

        flat: List[Dict[str, Any]] = []

        def walk(cats, path: str = "") -> None:
            if isinstance(cats, list):
                for cat in cats:
                    walk(cat, path)
                return
            if not isinstance(cats, dict):
                return
            name = cats.get("name") or ""
            cat_id = cats.get("id")
            children = cats.get("children") or cats.get("categories")
            has_children = bool(children)
            full_path = f"{path} > {name}" if path else name
            if cat_id is not None and name:
                flat.append(
                    {
                        "id": cat_id,
                        "name": name,
                        "name_l": name.lower(),
                        "has_children": has_children,
                        "path": full_path,
                    }
                )
            if children:
                walk(children, full_path)

        walk(items)

        def _pick(rows: List[Dict[str, Any]]) -> Optional[int]:
            if not rows:
                return None
            # Точное имя важнее; среди равных — более короткое («Смартфоны» vs длинные)
            rows = sorted(
                rows,
                key=lambda r: (
                    0 if r["name_l"] == category_lower else 1,
                    len(r["name_l"]),
                    r["path"],
                ),
            )
            chosen = rows[0]
            logger.info(
                "Found category '%s' with ID: %s (leaf=%s path=%s)",
                chosen["name"],
                chosen["id"],
                not chosen["has_children"],
                chosen["path"],
            )
            return int(chosen["id"])

        # 1) Точное совпадение листовой категории с нашим именем («смартфоны»)
        exact_leaves = [
            r for r in flat if r["name_l"] == category_lower and not r["has_children"]
        ]
        category_id = _pick(exact_leaves)
        if category_id:
            # #region agent log
            _agent_dbg(
                "B",
                "product_publisher.py:find_category_id",
                "category resolved exact leaf",
                {"wanted": category_name, "category_id": category_id},
            )
            # #endregion
            return category_id

        # 2) Листовые категории, в названии которых есть search term
        leaf_hits = [
            r
            for r in flat
            if (not r["has_children"])
            and any(term in r["name_l"] for term in search_terms)
        ]
        # Отсекаем ложные «телефон» в аксессуарах, если есть чистое «Смартфоны»
        preferred = [r for r in leaf_hits if r["name_l"] == category_lower]
        category_id = _pick(preferred or leaf_hits)
        if category_id:
            # #region agent log
            _agent_dbg(
                "B",
                "product_publisher.py:find_category_id",
                "category resolved leaf term",
                {
                    "wanted": category_name,
                    "category_id": category_id,
                    "leaf_hits": [
                        {"id": r["id"], "name": r["name"]} for r in leaf_hits[:8]
                    ],
                },
            )
            # #endregion
            return category_id

        # 3) Fallback: родитель (UI может оставить поле пустым)
        parent_hits = [
            r
            for r in flat
            if r["has_children"] and any(term in r["name_l"] for term in search_terms)
        ]
        category_id = _pick(parent_hits)
        if category_id:
            logger.warning(
                "Only non-leaf category found for '%s' (id=%s); VK UI may show empty category",
                category_name,
                category_id,
            )
            # #region agent log
            _agent_dbg(
                "B",
                "product_publisher.py:find_category_id",
                "category resolved parent fallback",
                {"wanted": category_name, "category_id": category_id},
            )
            # #endregion
            return category_id

        logger.warning(f"Category '{category_name}' not found in API response")
        # #region agent log
        _agent_dbg(
            "B",
            "product_publisher.py:find_category_id",
            "category not found",
            {"wanted": category_name, "flat_count": len(flat)},
        )
        # #endregion
        return None

    async def get_market_albums(self) -> Optional[List[Dict]]:
        """
        Получить список подборок (альбомов) товаров через market.getAlbums.

        Returns:
            Список подборок или None
        """
        if self._albums_cache:
            return self._albums_cache

        try:
            await self._wait_for_api_interval()
            response = self.vk.market.getAlbums(
                owner_id=self.owner_id,
                count=100
            )

            if response and 'items' in response:
                self._albums_cache = response['items']
                return response['items']
            return []
        except Exception as e:
            logger.error(f"Error getting market albums: {str(e)}")
            return None

    async def find_collection_id(self, collection_name: str) -> Optional[int]:
        """
        Найти ID подборки по названию.

        Args:
            collection_name: Название подборки (например, "iPhone б/у")

        Returns:
            ID подборки или None
        """
        if not collection_name:
            return None

        # Обновляем кэш подборок перед поиском
        self._albums_cache = None
        albums = await self.get_market_albums()

        if not albums:
            logger.warning("No albums found in VK group")
            return None

        collection_lower = collection_name.lower().strip()
        logger.info(f"Searching for collection: '{collection_name}' (normalized: '{collection_lower}')")
        logger.info(f"Available albums: {[album.get('title', '') for album in albums]}")

        for album in albums:
            album_title = album.get('title', '').lower().strip()
            if album_title == collection_lower:
                album_id = album.get('id')
                logger.info(f"Found collection '{collection_name}' with ID: {album_id}")
                return album_id

        logger.warning(f"Collection '{collection_name}' not found in available albums")
        return None

    async def upload_product_photos(
        self, photo_file_ids: List[str], post: Any
    ) -> Tuple[List[Dict], List[str]]:
        """
        Загрузить фотографии товара на сервер ВК (первые 5).

        Returns:
            (photo_data_list, failed_file_ids)
        """
        photo_data_list: List[Dict] = []
        failed_file_ids: List[str] = []

        photos_to_upload = photo_file_ids[:5]

        for idx, file_id in enumerate(photos_to_upload):
            uploaded = False
            temp_file = None
            try:
                # Скачиваем фото из Telegram
                photo_data = await self._download_telegram_file_with_retry(file_id)
                if not photo_data:
                    logger.error(f"Failed to download photo {file_id}")
                    failed_file_ids.append(file_id)
                    continue

                # Сохраняем во временный файл
                temp_file = f"/tmp/product_{file_id}.jpg"
                with open(temp_file, "wb") as f:
                    f.write(photo_data)

                # Проверяем размер изображения и обрезаем первую фотографию, если она альбомная
                try:
                    from PIL import Image
                    img = Image.open(temp_file)
                    width, height = img.size
                    
                    # Для первой фотографии (главной): если она альбомная, обрезаем до портретной ориентации
                    # VK Market требует портретную ориентацию для главной фотографии товара
                    # Используем соотношение сторон 3:4 (как у работающих портретных фотографий 960x1280)
                    if idx == 0 and width > height:
                        logger.info(f"Cropping main photo from landscape ({width}x{height}) to portrait 3:4")
                        # Вычисляем новую ширину для соотношения 3:4 при текущей высоте
                        # Для соотношения 3:4 (ширина:высота): ширина = высота * 3/4
                        new_width = int(height * 3 / 4)
                        # Убеждаемся, что новая ширина не меньше минимального требования VK (400px)
                        if new_width < 400:
                            logger.warning(f"Calculated width {new_width} is less than minimum 400px, using 400px")
                            new_width = 400
                        
                        # Обрезаем слева и справа поровну
                        left = (width - new_width) // 2
                        right = left + new_width
                        img = img.crop((left, 0, right, height))
                        width, height = img.size
                        
                        # Сохраняем обрезанное изображение
                        img.save(temp_file, "JPEG", quality=95)
                        logger.info(f"Main photo cropped to portrait 3:4 ({width}x{height})")
                    
                    img.close()

                    if width < 400 or height < 400:
                        logger.warning(f"Image {file_id} size {width}x{height} is less than minimum 400x400px required by VK Market")
                except ImportError:
                    logger.debug("PIL/Pillow not available, skipping image size check")
                except Exception as e:
                    logger.warning(f"Could not check image size for {file_id}: {str(e)}")

                # Загружаем фото на сервер ВК для товаров
                try:
                    for attempt in range(1, VK_MARKET_UPLOAD_ATTEMPTS + 1):
                        try:
                            await self._wait_for_api_interval()
                            upload_server = await self._await_vk_step(
                                "get_server",
                                asyncio.to_thread(self._get_market_upload_server_sync),
                                VK_API_CALL_TIMEOUT,
                            )
                            post_budget = (
                                VK_MARKET_POST_TIMEOUT[0] + VK_MARKET_POST_TIMEOUT[1] + 5
                            )
                            _status, upload_data = await self._await_vk_step(
                                "post",
                                asyncio.to_thread(
                                    self._post_market_photo_sync,
                                    upload_server["upload_url"],
                                    temp_file,
                                ),
                                post_budget,
                            )
                            await self._wait_for_api_interval()
                            photo_result = await self._await_vk_step(
                                "save",
                                asyncio.to_thread(
                                    self._save_market_uploaded_product_photo, upload_data
                                ),
                                VK_API_CALL_TIMEOUT,
                            )
                            if not photo_result:
                                raise RuntimeError(
                                    "VK Market returned no saved photo metadata"
                                )

                            photo_info = photo_result[0]
                            photo_data_list.append({
                                'id': photo_info['id'],
                                'owner_id': photo_info['owner_id']
                            })
                            logger.info(
                                f"Uploaded product photo {file_id} to VK, got ID {photo_info['id']}"
                            )
                            uploaded = True
                            break
                        except Exception as exc:
                            note_vk_flood(exc, "market photo upload")
                            if attempt >= VK_MARKET_UPLOAD_ATTEMPTS or not self._is_retryable_upload_error(exc):
                                raise
                            delay = vk_upload_backoff_seconds(attempt, exc)
                            logger.warning(
                                "VK Market photo upload failed (attempt %s/%s, code=%s, type=%s): %s; retry in %ss",
                                attempt,
                                VK_MARKET_UPLOAD_ATTEMPTS,
                                getattr(exc, "code", None),
                                type(exc).__name__,
                                str(exc)[:200],
                                delay,
                            )
                            await asyncio.sleep(delay)

                    # Удаляем временный файл
                    if os.path.exists(temp_file):
                        os.unlink(temp_file)

                except Exception as e:
                    logger.error(f"Error uploading product photo {file_id}: {str(e)}")
                    if os.path.exists(temp_file):
                        os.unlink(temp_file)
                    if not uploaded:
                        failed_file_ids.append(file_id)
                    continue

            except Exception as e:
                logger.error(f"Error processing product photo {file_id}: {str(e)}")
                failed_file_ids.append(file_id)
                continue
            finally:
                if temp_file and os.path.exists(temp_file):
                    os.unlink(temp_file)

            if not uploaded:
                failed_file_ids.append(file_id)

        return photo_data_list, failed_file_ids

    async def upload_product_video(self, video_file_id: str, post: Any) -> Optional[int]:
        """
        Загрузить видео товара на сервер ВК.

        Args:
            video_file_id: file_id видео из Telegram
            post: Объект поста

        Returns:
            ID загруженного видео или None
        """
        temp_file = None
        self._last_video_upload_error = None
        try:
            # Скачиваем видео из Telegram
            video_data = await self._download_telegram_file_with_retry(video_file_id)
            if not video_data:
                logger.error(f"Failed to download video {video_file_id}")
                return None

            # Сохраняем во временный файл
            temp_file = f"/tmp/product_video_{video_file_id}.mp4"
            with open(temp_file, "wb") as f:
                f.write(video_data)

            # Загружаем видео на сервер ВК
            for attempt in range(1, VK_MARKET_UPLOAD_ATTEMPTS + 1):
                await self._wait_for_api_interval()
                try:
                    upload_result = await self._await_vk_step(
                        "video",
                        asyncio.to_thread(
                            self._upload_product_video_sync,
                            temp_file,
                            post.name or "Product video",
                        ),
                        90.0,
                    )
                    video_id = upload_result.get('video_id')
                    if not video_id:
                        raise RuntimeError("VK Market returned no video_id")
                    logger.info(
                        f"Uploaded product video {video_file_id} to VK, got ID {video_id}"
                    )
                    return video_id
                except Exception as exc:
                    note_vk_flood(exc, "market video upload")
                    if attempt >= VK_MARKET_UPLOAD_ATTEMPTS or not self._is_retryable_upload_error(exc):
                        raise
                    delay = vk_upload_backoff_seconds(attempt, exc)
                    logger.warning(
                        "VK Market video upload failed (attempt %s/%s, code=%s, type=%s): %s; retry in %ss",
                        attempt,
                        VK_MARKET_UPLOAD_ATTEMPTS,
                        getattr(exc, "code", None),
                        type(exc).__name__,
                        str(exc)[:200],
                        delay,
                    )
                    await asyncio.sleep(delay)

        except Exception as e:
            self._last_video_upload_error = e
            logger.error(f"Error processing product video {video_file_id}: {str(e)}")
            return None
        finally:
            if temp_file and os.path.exists(temp_file):
                os.unlink(temp_file)

    async def publish_product(
        self,
        post_id: str,
        product_data: Dict,
        category_id: Optional[int],
        category_name: Optional[str],
        collection_id: Optional[int],
        photo_data_list: List[Dict],
        video_id: Optional[int]
    ) -> Optional[Dict]:
        """
        Опубликовать товар через market.add.

        Args:
            post_id: ID поста
            product_data: Словарь с данными товара (name, description, price)
            category_id: ID категории ВК
            collection_id: ID подборки ВК
            photo_data_list: Список словарей с данными фотографий [{'id': int, 'owner_id': int}, ...]
            video_id: ID видео (опционально)

        Returns:
            Результат публикации или None
        """
        if not photo_data_list:
            logger.error("No photos to publish product")
            return None

        try:
            await self._wait_for_api_interval()

            # Используем только ID фотографии (целое число), а не формат owner_id_photo_id
            main_photo = photo_data_list[0]
            main_photo_id = main_photo['id']  # Используем только ID фотографии

            # Подготавливаем параметры для market.add
            params = {
                'owner_id': self.owner_id,
                'name': product_data.get('name', ''),
                'description': product_data.get('description', ''),
                'main_photo_id': main_photo_id,  # Используем только ID фотографии (целое число)
            }

            # Добавляем category_id только если он найден
            # Если не указан, ВК использует категорию по умолчанию группы
            if category_id:
                params['category_id'] = category_id
                logger.info(f"Using category_id: {category_id} for category: {category_name}")
            else:
                logger.info(f"Category ID not specified, VK will use group default category")

            # Добавляем дополнительные фотографии (только ID)
            if len(photo_data_list) > 1:
                additional_photos = [str(photo['id']) for photo in photo_data_list[1:]]
                params['photo_ids'] = ','.join(additional_photos)

            # Добавляем цену, если есть
            price = product_data.get('price', '')
            if price:
                # Извлекаем число из строки цены
                price_match = re.search(r'(\d+)', price.replace(' ', '').replace(',', ''))
                if price_match:
                    params['price'] = int(price_match.group(1))

            # Добавляем видео, если есть
            # В VK API для товаров видео добавляется через параметр video_ids (множественное число)
            if video_id:
                params['video_ids'] = str(video_id)  # video_ids принимает строку с ID видео
                logger.info(f"Adding video {video_id} to product")

            # Добавляем небольшую задержку перед вызовом market.add,
            # чтобы убедиться, что фотографии полностью обработаны сервером VK
            await asyncio.sleep(1)
            await self._wait_for_api_interval()

            # Публикуем товар
            result = self.vk.market.add(**params)
            logger.info(f"Product published to VK Market: {result}")

            # Добавляем товар в подборку после публикации (если указана).
            # При ошибке 1406 (лимит подборки / main album) освобождаем слот и повторяем.
            # Успех пишем в result['_collection_added'] — иначе в БД не сохраняем collection_id.
            if isinstance(result, dict):
                result["_collection_added"] = False
            if collection_id and result:
                vk_product_id = result.get('market_item_id') or result.get('item_id')
                if vk_product_id:
                    added = await self._add_product_to_collection(
                        int(vk_product_id), int(collection_id)
                    )
                    if isinstance(result, dict):
                        result["_collection_added"] = bool(added)

            return result
        except Exception as e:
            logger.error(f"Error publishing product to VK Market: {str(e)}")
            return None

    async def _free_album_slot(self, collection_id: int) -> bool:
        """Удалить самый старый товар из подборки, чтобы освободить место (лимит main=25)."""
        try:
            await self._wait_for_api_interval()
            album = self.vk.market.get(
                owner_id=self.owner_id,
                album_id=int(collection_id),
                count=200,
            )
            items = list(album.get("items") or [])
            if not items:
                logger.warning(
                    "Cannot free album %s slot: album empty/unreadable count=%s",
                    collection_id,
                    album.get("count"),
                )
                return False
            # VK обычно отдаёт новые первыми — берём хвост как самый старый.
            # Сначала пытаемся выкинуть недоступные (availability != 0).
            victim = None
            for it in reversed(items):
                if it.get("availability", 0) != 0:
                    victim = it
                    break
            if victim is None:
                victim = items[-1]
            victim_id = victim.get("id")
            if not victim_id:
                return False
            await self._wait_for_api_interval()
            self.vk.market.removeFromAlbum(
                owner_id=self.owner_id,
                item_id=int(victim_id),
                album_ids=str(collection_id),
            )
            logger.warning(
                "Freed album %s slot by removing item %s (%s)",
                collection_id,
                victim_id,
                (victim.get("title") or "")[:60],
            )
            # #region agent log
            _agent_dbg(
                "C",
                "product_publisher.py:_free_album_slot",
                "freed album slot",
                {
                    "collection_id": collection_id,
                    "removed_item_id": victim_id,
                    "availability": victim.get("availability"),
                    "album_count": album.get("count"),
                },
            )
            # #endregion
            return True
        except Exception as e:
            logger.error(f"Error freeing album {collection_id} slot: {e}")
            return False

    async def _add_product_to_collection(
        self, vk_product_id: int, collection_id: int
    ) -> bool:
        """Добавить товар в подборку; при 1406 освободить слот и повторить."""
        last_err: Optional[BaseException] = None
        for attempt in range(1, 7):
            try:
                await self._wait_for_api_interval()
                self.vk.market.addToAlbum(
                    owner_id=self.owner_id,
                    item_id=vk_product_id,
                    album_ids=str(collection_id),
                )
                logger.info(
                    "Product %s added to collection %s (attempt %s)",
                    vk_product_id,
                    collection_id,
                    attempt,
                )
                # #region agent log
                _agent_dbg(
                    "C",
                    "product_publisher.py:_add_product_to_collection",
                    "addToAlbum ok",
                    {
                        "vk_product_id": vk_product_id,
                        "collection_id": collection_id,
                        "attempt": attempt,
                    },
                )
                # #endregion
                return True
            except Exception as e:
                last_err = e
                code = getattr(e, "code", None)
                # #region agent log
                _agent_dbg(
                    "C",
                    "product_publisher.py:_add_product_to_collection",
                    "addToAlbum fail",
                    {
                        "vk_product_id": vk_product_id,
                        "collection_id": collection_id,
                        "attempt": attempt,
                        "code": code,
                        "error": str(e)[:240],
                    },
                )
                # #endregion
                if code != 1406:
                    logger.error(
                        "Error adding product %s to collection %s: %s",
                        vk_product_id,
                        collection_id,
                        e,
                    )
                    return False
                logger.warning(
                    "Album %s full (1406) for item %s; freeing slot (attempt %s/6)",
                    collection_id,
                    vk_product_id,
                    attempt,
                )
                if not await self._free_album_slot(collection_id):
                    break
        logger.error(
            "Failed to add product %s to collection %s after retries: %s",
            vk_product_id,
            collection_id,
            last_err,
        )
        return False

    async def update_product_price(self, vk_product_id: int, price: int):
        """
        Обновить цену товара в ВК через market.edit.

        Args:
            vk_product_id: ID товара в ВК
            price: Новая цена (число в копейках или рублях, зависит от настроек ВК)

        Returns:
            True если успешно, False в противном случае
        """
        before_vk_call("market.edit price")
        try:
            await self._wait_for_api_interval()

            await asyncio.to_thread(
                lambda: self.vk.market.edit(
                    owner_id=self.owner_id,
                    item_id=vk_product_id,
                    price=price,
                )
            )

            logger.info(f"Product {vk_product_id} price updated to {price}")
            return True
        except Exception as e:
            note_vk_flood(e, "market.edit price")
            if getattr(e, "code", None) == 27 and not VK_MARKET_ACCESS_TOKEN:
                logger.error(
                    "market.edit unavailable with community token (error 27). "
                    "Set VK_MARKET_ACCESS_TOKEN to official user OAuth token (market scope)."
                )
            logger.error(f"Error updating product price in VK Market: {str(e)}")
            raise

    async def publish_product_to_vk(
        self,
        post_id: str,
        video_id: Optional[int] = None,
        defer_video: bool = False,
    ) -> bool:
        """
        Главная функция публикации товара в ВК.

        Args:
            post_id: ID поста
            video_id: уже загруженный ID видео для стены и товара
            defer_video: не грузить видео сейчас (ошибка 807), догрузить позже

        Returns:
            True если успешно, False иначе
        """
        before_vk_call("market publish")
        try:
            from app.services.settings_service import get_settings_service

            _svc = get_settings_service()
            _publish_allowed = _svc.is_vk_market_publish_allowed()
            try:
                _s_vm = bool(_svc.is_vk_market_enabled())
            except Exception:
                _s_vm = None
        except Exception:
            _publish_allowed = bool(VK_MARKET_ENABLED)
            _s_vm = None
        if not _publish_allowed:
            logger.info("VK Market publishing disabled (env or app settings)")
            return False

        # Короткое чтение из БД, затем сразу закрываем сессию.
        # Иначе idle_in_transaction_session_timeout=15s рвёт соединение во время
        # загрузки фото / market.add (часто >30с), INSERT не проходит, товар остаётся
        # только в VK Market без строки products и без market-вложения на стене.
        post = None
        telegram_link = None
        post_photos: List[str] = []
        post_videos: List[str] = []
        product_data: Dict[str, Any] = {}
        db = SessionLocal()
        try:
            post = fetch_post(db, post_id)
            if not post:
                logger.error(f"Post {post_id} not found")
                return False

            existing_product = fetch_product_row_by_post_id(db, post_id)
            if existing_product and existing_product.get("vk_product_id"):
                logger.info(f"Product already published for post {post_id}")
                return True

            product_data = parse_product_data(post.text)
            if not product_data.get("name"):
                logger.warning(f"Could not extract product name from post {post_id}")
                return False

            post_photos = list(post.photos or [])
            post_videos = list(post.videos or [])
            if getattr(post, "is_published_telegram", False) and getattr(
                post, "telegram_link", None
            ):
                telegram_link = post.telegram_link
        finally:
            try:
                db.rollback()
            except Exception:
                pass
            try:
                db.close()
            except Exception:
                pass

        try:
            # Определяем категорию
            category_id = None
            category_name = None
            if VK_MARKET_AUTO_CATEGORY and product_data.get("category"):
                category_name = product_data["category"]
                category_id = self.find_category_id(category_name)
                if not category_id:
                    logger.warning(
                        f"Category '{category_name}' not found via API, will use group default category"
                    )
                    category_name = "Смартфоны"
            else:
                category_name = "Смартфоны"

            # #region agent log
            _agent_dbg(
                "B",
                "product_publisher.py:publish_product_to_vk",
                "category decision",
                {
                    "parsed_category": product_data.get("category"),
                    "category_name": category_name,
                    "category_id": category_id,
                    "auto_category": VK_MARKET_AUTO_CATEGORY,
                },
            )
            # #endregion

            # Определяем подборку
            collection_id = None
            collection_name = None
            if VK_MARKET_AUTO_COLLECTION and product_data.get("collection"):
                collection_name = product_data["collection"]
                collection_id = await self.find_collection_id(collection_name)
                if not collection_id:
                    logger.warning(
                        f"Collection '{collection_name}' not found, will create without collection"
                    )

            # #region agent log
            _agent_dbg(
                "C",
                "product_publisher.py:publish_product_to_vk",
                "collection decision",
                {
                    "parsed_collection": product_data.get("collection"),
                    "collection_name": collection_name,
                    "collection_id": collection_id,
                    "auto_collection": VK_MARKET_AUTO_COLLECTION,
                },
            )
            # #endregion

            # Загружаем фотографии (первые 5)
            photo_data_list: List[Dict] = []
            failed_photo_ids: List[str] = []
            expected_photos = min(len(post_photos), 5)
            if post_photos:
                photo_data_list, failed_photo_ids = await self.upload_product_photos(
                    post_photos, post
                )
                if _vk_upload_strict_mode() and failed_photo_ids:
                    msg = (
                        f"VK Market upload strict mode: failed_photo_ids={','.join(failed_photo_ids)}"
                    )
                    logger.error(msg)
                    from app.db.post_queries import insert_publication_log

                    db_err = SessionLocal()
                    try:
                        insert_publication_log(db_err, post_id, "vk_market", "error", msg)
                        db_err.commit()
                    finally:
                        db_err.close()
                    return False
                if not photo_data_list:
                    logger.error(f"No photos uploaded for post {post_id}")
                    from app.db.post_queries import insert_publication_log

                    db_err = SessionLocal()
                    try:
                        insert_publication_log(
                            db_err,
                            post_id,
                            "vk_market",
                            "error",
                            "No photos uploaded to VK Market",
                        )
                        db_err.commit()
                    finally:
                        db_err.close()
                    return False

            # Если стена уже загрузила ролик — берём тот же ID.
            video_deferred = bool(defer_video)
            if not post_videos:
                video_id = None
            elif post_videos and not video_deferred:
                if video_id:
                    logger.info(
                        "Reusing wall video %s for VK Market post %s",
                        video_id,
                        post_id,
                    )
                else:
                    video_id = await self.upload_product_video(post_videos[0], post)
                    from app.utils.vk_video_limit import is_vk_video_upload_limit_error

                    if not video_id and is_vk_video_upload_limit_error(
                        self._last_video_upload_error
                    ):
                        video_deferred = True
                        logger.warning(
                            "VK Market video upload blocked (807) for post %s; publishing photos only",
                            post_id,
                        )
                    elif _vk_upload_strict_mode() and not video_id:
                        logger.error(
                            "VK Market upload strict mode: product video upload failed"
                        )
                        return False
            elif video_deferred:
                video_id = None

            # Публикуем товар
            result = await self.publish_product(
                post_id=post_id,
                product_data=product_data,
                category_id=category_id,
                category_name=category_name,
                collection_id=collection_id,
                photo_data_list=photo_data_list,
                video_id=video_id,
            )

            if not result:
                logger.error(f"Failed to publish product for post {post_id}")
                return False

            # Свежая сессия только для INSERT (после долгого VK API).
            from app.db.product_queries import insert_product_row
            from app.db.post_queries import insert_publication_log

            vk_product_id = result.get("market_item_id") or result.get("item_id")
            # Лог успеха Market пишем до INSERT: если строка products не сохранится,
            # «Обновление постов» сможет добрать товар только для реальной публикации.
            db_market_log = SessionLocal()
            try:
                insert_publication_log(
                    db_market_log,
                    post_id,
                    "vk_market",
                    "success",
                    f"Published to VK Market item {vk_product_id}",
                )
                db_market_log.commit()
            except Exception as market_log_err:
                logger.warning(
                    "Failed to persist vk_market success log for post %s: %s",
                    post_id,
                    market_log_err,
                )
                try:
                    db_market_log.rollback()
                except Exception:
                    pass
            finally:
                db_market_log.close()

            from app.utils.vk_urls import market_product_url

            vk_product_link = market_product_url(self.group_id, int(vk_product_id))
            collection_added = bool(result.get("_collection_added"))
            db_collection_id = collection_id if collection_added else None
            db_collection_name = collection_name if collection_added else None

            db = SessionLocal()
            try:
                t_ins = time.perf_counter()
                product_id = insert_product_row(
                    db,
                    post_id=post_id,
                    name=product_data.get("name", "") or "",
                    price=product_data.get("price"),
                    vk_product_id=vk_product_id,
                    vk_product_link=vk_product_link,
                    telegram_link=telegram_link,
                    category_id=category_id,
                    category_name=category_name,
                    collection_id=db_collection_id,
                    collection_name=db_collection_name,
                    status="active",
                )
                logger.info(
                    "product INSERT ok post_id=%s product_id=%s vk_id=%s insert_ms=%.0f",
                    post_id,
                    product_id,
                    vk_product_id,
                    (time.perf_counter() - t_ins) * 1000,
                )
                from app.services.product_price_history_service import record_publication_price

                pub_price = product_data.get("price") or ""
                if pub_price:
                    record_publication_price(
                        db,
                        product_id,
                        pub_price,
                        changed_at=datetime.now(timezone.utc),
                    )
                market_log = (
                    f"Published to VK Market (photos {len(photo_data_list)}/{expected_photos}, "
                    f"strict={_vk_upload_strict_mode()})"
                )
                if failed_photo_ids:
                    market_log += f"; failed_photo_ids={','.join(failed_photo_ids)}"
                if video_deferred:
                    market_log += "; video deferred (807)"
                insert_publication_log(db, post_id, "vk_market", "success", market_log)
                db.commit()
            finally:
                db.close()

            if video_deferred:
                try:
                    from app.utils.vk_video_backfill import enqueue_vk_video_backfill

                    enqueue_vk_video_backfill(post_id)
                except Exception as enqueue_err:
                    logger.error(
                        "Failed to enqueue VK video backfill for market post %s: %s",
                        post_id,
                        enqueue_err,
                    )

            logger.info(f"Product {vk_product_id} published successfully for post {post_id}")
            return True

        except Exception as e:
            logger.error(f"Error publishing product to VK for post {post_id}: {str(e)}")
            return False


async def publish_product_to_vk(
    post_id: str,
    video_id: Optional[int] = None,
    defer_video: bool = False,
) -> bool:
    """Publish a product to VK Market."""
    publisher = VKProductPublisher()
    return await publisher.publish_product_to_vk(
        post_id, video_id=video_id, defer_video=defer_video
    )
