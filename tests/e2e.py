#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""End-to-end test against a fresh VM started with dev-vm.py.

Goes the way of a user: create the first account in Home Assistant, install apps, open one, make a backup.
Usage: e2e.py [STEP ...]   Steps: onboard host app ingress backup models restore. Default: all but restore.
The login is kept in the file named by E2E_STATE.
"""
import asyncio
import contextlib
import json
import os
import sys
import time
from pathlib import Path

import aiohttp
from yarl import URL

HA = os.environ.get("HA", "http://127.0.0.1:18123")
STATE = Path(os.environ.get("E2E_STATE", "/tmp/basement-e2e.json"))
CLIENT = f"{HA}/"


class Test:
    def __init__(self, session):
        self.session, self.token = session, None

    async def call(self, method, path, data=None, raw=False, **kwargs):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        async with self.session.request(method, HA + path, json=data, headers=headers, **kwargs) as r:
            text = await r.text()
            if r.status >= 400:
                raise RuntimeError(f"{method} {path}: {r.status} {text[:500]}")
            return text if raw else json.loads(text)

    async def ws(self, **message):
        async with self.session.ws_connect(f"{HA}/api/websocket", max_msg_size=0) as ws:
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": self.token})
            assert (await ws.receive_json())["type"] == "auth_ok"
            await ws.send_json({"id": 1, **message})
            result = await ws.receive_json()
            assert result["success"], result
            return result["result"]

    async def until(self, what, check, timeout=300):
        start = time.monotonic()
        while True:
            try:
                if result := await check():
                    print(f"  {what}: {time.monotonic() - start:.0f} s", flush=True)
                    return result
            except (aiohttp.ClientError, AssertionError, RuntimeError, TimeoutError, ValueError):  # not ready yet
                pass
            if time.monotonic() - start > timeout:
                raise TimeoutError(what)
            await asyncio.sleep(2)

    async def login(self):
        data = json.loads(STATE.read_text())
        async with self.session.post(f"{HA}/auth/token", data={"grant_type": "refresh_token", "client_id": CLIENT,
                                                               "refresh_token": data["refresh_token"]}) as r:
            self.token = (await r.json())["access_token"]

    async def onboard(self):
        await self.until("Home Assistant answers", lambda: self.call("GET", "/api/onboarding"), 900)
        code = (await self.call("POST", "/api/onboarding/users", {
            "client_id": CLIENT, "name": "Test", "username": "test", "password": "test-password", "language": "en"}))["auth_code"]
        async with self.session.post(f"{HA}/auth/token", data={
                "grant_type": "authorization_code", "code": code, "client_id": CLIENT}) as r:
            tokens = await r.json()
        STATE.write_text(json.dumps(tokens))
        self.token = tokens["access_token"]
        for step in ("core_config", "analytics"):
            await self.call("POST", f"/api/onboarding/{step}", {})
        await self.call("POST", "/api/onboarding/integration", {"client_id": CLIENT, "redirect_uri": CLIENT})

    async def restore(self):
        """Move to a new host: upload the backup named by E2E_BACKUP on the start page. The login of the old host works again."""
        async def ready():
            return (await self.call("GET", "/api/onboarding/backup/info"))["state"] == "idle"
        await self.until("Home Assistant answers", ready, 900)
        with open(os.environ["E2E_BACKUP"], "rb") as file:  # noqa: ASYNC230
            form = aiohttp.FormData()
            form.add_field("file", file, filename="backup.tar")
            async with self.session.post(f"{HA}/api/onboarding/backup/upload?agent_id=hassio.local", data=form,
                                         timeout=aiohttp.ClientTimeout(total=900)) as r:
                assert r.status < 300, (r.status, await r.text())
        backup = (await self.until("upload", lambda: self.uploaded()))[0]
        with contextlib.suppress(aiohttp.ServerDisconnectedError):  # Home Assistant stops for it
            await self.call("POST", "/api/onboarding/backup/restore", {
                "agent_id": "hassio.local", "backup_id": backup["backup_id"],
                **({"password": os.environ["E2E_PASSWORD"]} if os.environ.get("E2E_PASSWORD") else {}),
                "restore_addons": [a["slug"] for a in backup["addons"]], "restore_database": True,
                "restore_folders": backup["folders"]}, timeout=aiohttp.ClientTimeout(total=1800))

        async def back():
            await self.login()
            return (await self.supervisor("get", "/core/info"))["version"]
        await self.until("old login works", back, 900)
        apps = (await self.supervisor("get", "/addons"))["addons"]
        print("  ", {a["slug"]: a["state"] for a in apps})
        assert {a["slug"] for a in apps} == {a["slug"] for a in backup["addons"]}

    async def uploaded(self):
        return (await self.call("GET", "/api/onboarding/backup/info"))["backups"]

    async def supervisor(self, method, endpoint, data=None):
        """Ask like the pages of Home Assistant do."""
        return await self.ws(type="supervisor/api", endpoint=endpoint, method=method, data=data or {}, timeout=None)

    async def host(self):
        """Home Assistant believes in its Supervisor, and our integration is there without any setup."""
        components = (await self.call("GET", "/api/config"))["components"]
        assert "hassio" in components, components
        for path in ("info", "supervisor/info", "core/info", "os/info", "host/info", "network/info", "hardware/info", "store",
                     "addons", "backups", "mounts", "resolution/info", "audio/info", "dns/info", "jobs/info"):
            await self.supervisor("get", f"/{path}")
        problems = await self.supervisor("get", "/resolution/info")
        assert not problems["issues"] and not problems["unhealthy"] and not problems["unsupported"], problems

        async def loaded():
            return any(e["state"] == "loaded" for e in await self.entries("basement"))
        await self.until("integration", loaded)
        # Values that need two measurements follow a little later.
        print("  ", [s["entity_id"] for s in await self.until("sensors", self.hardware)])

    async def entries(self, domain):
        return [e for e in await self.call("GET", "/api/config/config_entries/entry") if e["domain"] == domain]

    async def hardware(self):
        devices = {d["id"]: d for d in await self.ws(type="config/device_registry/list")}
        ids = {e["entity_id"] for e in await self.ws(type="config/entity_registry/list")
               if e["platform"] == "basement" and devices[e["device_id"]]["model"] in ("Host", "CPU", "SSD", "HDD", "GPU")}
        found = [s for s in await self.states("sensor.") if s["entity_id"] in ids and s["state"] not in ("unknown", "unavailable")]
        return found if any("received" in s["entity_id"] for s in found) else None

    async def states(self, prefix):
        return [s for s in await self.call("GET", "/api/states") if s["entity_id"].startswith(prefix)]

    async def info(self, slug):
        return await self.supervisor("get", f"/addons/{slug}/info")

    async def install(self, slug):
        async def offered():
            return any(a["slug"] == slug for a in (await self.supervisor("get", "/store"))["addons"])
        await self.until("store", offered)
        start = time.monotonic()
        if not (await self.supervisor("get", f"/store/addons/{slug}"))["installed"]:
            await self.supervisor("post", f"/store/addons/{slug}/install")
        await self.supervisor("post", f"/addons/{slug}/start")
        assert (await self.info(slug))["state"] == "started"
        print(f"  {slug} installed and started: {time.monotonic() - start:.0f} s", flush=True)

    async def app(self):
        """A speech app: Home Assistant finds it by itself."""
        await self.install("core_piper")

        async def flow():
            flows = await self.ws(type="config_entries/flow/progress")
            return next((f for f in flows if f["handler"] == "wyoming"), None)
        found = await self.until("Piper discovered", flow, 400)
        result = await self.call("POST", f"/api/config/config_entries/flow/{found['flow_id']}", {})
        assert result["type"] == "create_entry", result
        assert await self.until("text to speech", lambda: self.states("tts."))

    async def open(self, slug):
        """Open the interface of an app and return its address."""
        session = (await self.supervisor("post", "/ingress/session"))["session"]
        self.session.cookie_jar.update_cookies({"ingress_session": session}, URL(HA))
        return (await self.info(slug))["ingress_url"]

    async def ingress(self):
        """An app with a web interface, seen through Home Assistant."""
        slug = os.environ.get("E2E_INGRESS", "a0d7b954_vscode")
        await self.install(slug)
        url = await self.open(slug)
        page = await self.until("page", lambda: self.call("GET", url, raw=True), 120)
        assert "<html" in page.lower(), page[:500]
        async with aiohttp.ClientSession() as other, other.get(HA + url) as r:
            assert r.status == 401, r.status
        print("  closed without a session")

    async def backup(self):
        """Back up Home Assistant and an app on the backup page, then restore the app alone."""
        await self.install("core_piper")
        await self.ws(type="backup/generate", agent_ids=["hassio.local"], include_addons=["core_piper"], include_homeassistant=True,
                      include_database=True, name="Test")

        async def ready():
            info = await self.ws(type="backup/info")
            return info["state"] == "idle" and [b for b in info["backups"] if b["name"] == "Test"]
        backup = (await self.until("backup", ready))[0]
        assert backup["homeassistant_included"] and [a["slug"] for a in backup["addons"]] == ["core_piper"], backup
        await self.supervisor("post", "/addons/core_piper/uninstall")
        slug = next(b["slug"] for b in (await self.supervisor("get", "/backups"))["backups"] if b["name"] == "Test")
        await self.supervisor("post", f"/backups/{slug}/restore/partial", {"addons": ["core_piper"]})
        assert (await self.info("core_piper"))["version"]
        print("  app restored")

    async def models(self):
        """Models from Hugging Face become agents, speech-to-text and text-to-speech without any setup by the user."""
        slug = "9e8ff415_models"
        await self.install(slug)
        base = (await self.open(slug)).rstrip("/") + "/api"
        await self.until("interface", lambda: self.call("GET", f"{base}/state"), 60)
        for model in ({"kind": "llm", "repo": "unsloth/Qwen3-0.6B-GGUF", "variant": "Q4_K_M"},
                      {"kind": "stt", "repo": "Systran/faster-whisper-tiny"}, {"kind": "tts", "voice": "de_DE-thorsten-low"}):
            await self.call("POST", f"{base}/models", model)

        async def agents():
            found = {k: await self.states(f"{k}.") for k in ("conversation", "ai_task", "stt", "tts")}
            agent = next((s["entity_id"] for s in found["conversation"] if "qwen3" in s["entity_id"]), None)
            return agent if agent and all(found.values()) else None
        agent = await self.until("agents", agents, 600)
        answer = await self.call("POST", "/api/conversation/process", {"text": "Say hello.", "agent_id": agent},
                                 timeout=aiohttp.ClientTimeout(total=300))
        text = answer["response"]["speech"]["plain"]["speech"]
        print("  answer:", text[:100])
        assert answer["response"]["response_type"] != "error", answer


async def main():
    jar = aiohttp.CookieJar(unsafe=True)  # accept cookies from an IP address
    async with aiohttp.ClientSession(cookie_jar=jar, timeout=aiohttp.ClientTimeout(total=60)) as session:
        test = Test(session)
        for step in sys.argv[1:] or ["onboard", "host", "app", "ingress", "backup", "models"]:
            print(step, flush=True)
            if step not in ("onboard", "restore") and not test.token:
                await test.login()
            await getattr(test, step)()
    print("passed")


asyncio.run(main())
