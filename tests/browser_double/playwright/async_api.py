"""Offline Playwright stand-in loaded only in isolated CLI subprocesses."""

import asyncio
import inspect
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

home = Path.home()
PID = "7000000000000000001"
FOLDERS = ["7100000000000000001", "7100000000000000002"]

if hasattr(sys.modules["__main__"], "PAGE_GAP_S"):  # tests/test_pace.py covers the gaps; elsewhere they only cost time
    sys.modules["__main__"].PAGE_GAP_S = sys.modules["__main__"].BATCH_GAP_S = 0


def log(line):
    with (home / "events").open("a") as f:
        print(line, file=f)


class Page:
    def __init__(self):
        self.events = {}
        self.url = "about:blank"
        self.main_frame = self
        self.mouse = SimpleNamespace(move=AsyncMock(), wheel=AsyncMock(side_effect=AssertionError("unexpected scroll")))

    def on(self, name, callback):
        assert name not in self.events, f"leaked {name} listener"
        self.events[name] = callback

    def remove_listener(self, name, callback):
        assert self.events.pop(name) == callback

    async def title(self):
        return "验证码中间页" if (home / "challenge").exists() else "抖音"

    async def emit(self, endpoint, body):
        url = "https://www.douyin.com/aweme/v1/web/" + endpoint
        request = SimpleNamespace(frame=self, url=url, resource_type="fetch")
        self.events["request"](request)
        self.old = SimpleNamespace(url=url, request=request, status=200, ok=True, json=AsyncMock(return_value=body))
        event = self.events["response"](self.old)
        if inspect.isawaitable(event):
            await event

    async def folder_batch(self, index, desc, more=False):
        row = {"aweme_id": str(int(PID) + (2 if desc == "next" else index)), "aweme_type": 0, "desc": desc}
        await self.emit(f"collects/video/list/?collects_id={FOLDERS[index]}", {"aweme_list": [row], "has_more": more})

    def locator(self, selector):
        def card(index):
            async def click(**kwargs):
                assert index == 0
                await self.folder_batch(index, "next")

            return SimpleNamespace(get_by_text=lambda *args, **kwargs: SimpleNamespace(click=click))

        return SimpleNamespace(nth=card)

    async def goto(self, url, **kwargs):
        self.url = url
        if url == "https://www.douyin.com/":
            log("login")
            return
        self.events["framenavigated"](self)
        if "showSubTab=favorite_folder" in url:
            renamed = (home / "renamed").exists()
            name = "旅行日记" if renamed else "旅行"
            rows = [{"collects_id_str": fid, "collects_name": name, "total_number": 2 - i} for i, fid in enumerate(FOLDERS)]
            await self.emit("collects/list/", {"collects_list": rows, "has_more": False})
            await self.folder_batch(1, "updated" if renamed else "other")
            await self.folder_batch(0, "first", more=True)
            return
        if "/video/" in url:
            log("detail")
            await self.emit(
                f"aweme/detail/?aweme_id={PID}",
                {
                    "aweme_detail": {
                        "aweme_id": PID,
                        "aweme_type": 0,
                        "duration": 100,
                        "desc": "caption",
                        "statistics": {"comment_count": 0},
                    }
                },
            )
            return
        tab = url.split("=")[-1]
        log(tab)
        if (home / "crash").exists():
            os._exit(1)
        endpoint = {
            "like": "aweme/favorite",
            "favorite_collection": "aweme/listcollection",
            "recommend": "familiar/recommend/feed",
            "post": "aweme/post",
        }[tab]
        if (home / "late").exists():
            self.events["response"](self.old)
        for n in (1, 2):
            row = {"aweme_id": str(int(PID) + n - 1), "aweme_type": 0, "desc": str(n)}
            body = {"aweme_list": [row], "has_more": n == 1}
            if (home / "stall").exists():
                row["video"] = {"play_addr": {"url_list": [(home / "stall").read_text()]}}
            await self.emit(f"{endpoint}/", body)


class Browser:
    def __init__(self):
        self._pages = [Page()]
        self.request = self
        self.count = 0
        loop = asyncio.get_running_loop()
        loop.time = lambda: time.monotonic() + float((home / "clock").read_text() or 0) if (home / "clock").exists() else time.monotonic()

    @property
    def pages(self):
        if (home / "manual").exists():
            (home / "manual").unlink()
            self._pages.clear()
        return self._pages

    async def get(self, url, **kwargs):
        log("transfer")
        while (home / "stall").exists():
            await asyncio.sleep(0.05)
        return SimpleNamespace(status=200, headers={}, body=AsyncMock(return_value=b"video"), dispose=AsyncMock())

    async def add_cookies(self, cookies):
        db = home / ".config/douyin-cli/browser-profile/Default/Cookies"
        db.with_suffix(".bak").rename(db)
        log("import")

    async def cookies(self, *args):
        self.count += 1
        if self.count > 1 and self._pages[0].url == "https://www.douyin.com/":
            return [{"name": "sessionid", "value": "renewed"}]
        value = "changed" if (home / "changed").exists() else "test"
        return [{"name": "sessionid", "value": value, "domain": ".douyin.com", "path": "/"}]

    async def close(self):
        log("close")


class async_playwright:
    async def __aenter__(self):
        self.chromium = self
        return self

    async def __aexit__(self, *args):
        pass

    async def launch_persistent_context(self, profile, **kwargs):
        log(f"launch {os.getpid()}")
        return Browser()
