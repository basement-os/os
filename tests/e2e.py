#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""End-to-end test against a fresh VM started with dev-vm.py.

Goes the way of a user: create the first account in Home Assistant, accept the discovered Basement host, install apps.
Usage: e2e.py [STEP ...]   Steps: onboard pair app ingress models. Default: all. The login is kept in the file named by E2E_STATE.
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import aiohttp

HA, AGENT = os.environ.get("HA", "http://127.0.0.1:18123"), os.environ.get("AGENT", "http://127.0.0.1:18125")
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
        async with self.session.ws_connect(f"{HA}/api/websocket") as ws:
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
            except (aiohttp.ClientError, RuntimeError, TimeoutError):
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

    async def pair(self):
        async def flow():
            flows = await self.ws(type="config_entries/flow/progress")
            return next((f for f in flows if f["handler"] == "basement"), None)
        found = await self.until("Basement host discovered", flow)
        assert found["step_id"] == "confirm", found
        result = await self.call("POST", f"/api/config/config_entries/flow/{found['flow_id']}", {})
        assert result["type"] == "create_entry", result
        print("  paired without a code")
        states = await self.until("entities", lambda: self.states("update.basement"))
        print("  ", [s["entity_id"] for s in states])
        # Values that need two measurements follow a little later.
        print("  ", [s["entity_id"] for s in await self.until("network sensor", self.hardware)])
        assert "basement" in await self.ws(type="get_panels")
        assert not (await self.agent("GET", "backups"))["backups"]

    async def hardware(self):
        devices = {d["id"]: d for d in await self.ws(type="config/device_registry/list")}
        ids = {e["entity_id"] for e in await self.ws(type="config/entity_registry/list")
               if e["platform"] == "basement" and devices[e["device_id"]]["model"] in ("Host", "CPU", "SSD", "HDD", "GPU")}
        found = [s for s in await self.states("sensor.") if s["entity_id"] in ids and s["state"] not in ("unknown", "unavailable")]
        return found if any("received" in s["entity_id"] for s in found) else None

    async def states(self, prefix):
        return [s for s in await self.call("GET", "/api/states") if s["entity_id"].startswith(prefix)]

    async def agent(self, method, path, data=None, **kwargs):
        return await self.call(method, f"/api/basement/agent/{path}", data, **kwargs)

    async def install(self, slug):
        store = await self.until("store", lambda: self.agent("GET", "store"))
        assert any(a["slug"] == slug for a in store["apps"]), [a["slug"] for a in store["apps"]]
        await self.agent("POST", f"apps/{slug}/install", {})
        await self.job(slug, "installed", lambda a: a["installed"])
        await self.agent("POST", f"apps/{slug}/start", {})
        await self.job(slug, "started", lambda a: a["state"] == "started")

    async def job(self, slug, what, done):
        async def check():
            app = await self.agent("GET", f"apps/{slug}")
            if app["error"] and not app["job"]:
                print("  error:", app["error"])
                print(await self.agent("GET", f"apps/{slug}/logs", raw=True) if app["installed"] else "")
                sys.exit(1)
            return done(app) and not app["job"]
        await self.until(f"{slug} {what}", check, 600)

    async def app(self):
        """A speech app: started on the host, found by Home Assistant in the VM."""
        await self.install("core_piper")

        async def flow():
            flows = await self.ws(type="config_entries/flow/progress")
            return next((f for f in flows if f["handler"] == "wyoming"), None)
        found = await self.until("Piper discovered", flow, 400)
        result = await self.call("POST", f"/api/config/config_entries/flow/{found['flow_id']}", {})
        assert result["type"] == "create_entry", result
        assert await self.until("text to speech", lambda: self.states("tts."))

    async def ingress(self):
        """An app with a web interface, seen through Home Assistant."""
        slug = os.environ.get("E2E_INGRESS", "a0d7b954_vscode")
        await self.install(slug)
        session = await self.until("interface", lambda: self.call("POST", f"/api/basement/ingress/{slug}"), 60)
        page = await self.until("page", lambda: self.call("GET", session["url"], raw=True), 120)
        assert "<html" in page.lower(), page[:500]
        async with aiohttp.ClientSession() as other, other.get(HA + session["url"]) as r:
            assert r.status == 401, r.status
        print("  closed without a session")

    async def models(self):
        """Models from Hugging Face become agents, speech-to-text and text-to-speech without any setup by the user."""
        slug = "9e8ff415_models"
        await self.install(slug)
        base = (await self.call("POST", f"/api/basement/ingress/{slug}"))["url"].rstrip("/") + "/api"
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
        for step in sys.argv[1:] or ["onboard", "pair", "app", "ingress", "models"]:
            print(step, flush=True)
            if step != "onboard" and not test.token:
                await test.login()
            await getattr(test, step)()
    print("passed")


asyncio.run(main())
