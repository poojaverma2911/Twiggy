"""Spins up the real server (uvicorn subprocess) and talks to it over HTTP, exactly like a grader would."""
import asyncio, json, os, socket, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ROOT = Path(__file__).resolve().parent.parent


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def _start_server(sim_seconds_per_minute):
    port = _free_port()
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, TWIGGY_DB=f"{tmp}/t.db", SIM_SECONDS_PER_MINUTE=str(sim_seconds_per_minute), PORT=str(port), GEMINI_API_KEY="")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:application", "--port", str(port), "--log-level", "warning"],
                         cwd=ROOT, env=env)
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            if httpx.get(base + "/api/health", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.25)
    return p, {"base": base, "db": f"{tmp}/t.db"}


@pytest.fixture(scope="session")
def server():
    """Fast simulator: a whole delivery takes about a second."""
    p, info = _start_server(0.04)
    yield info
    p.terminate()


@pytest.fixture(scope="session")
def slow_server():
    """Slow simulator (1 simulated minute = 30 s) so 'cancel right after placing' never depends on machine speed."""
    p, info = _start_server(30)
    yield info
    p.terminate()


def make_token(server, **profile):
    prof = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile}
    r = httpx.post(server["base"] + "/api/eval/token", json=prof)
    assert r.status_code == 200, r.text
    return r.json()["token"]


class Mcp:
    def __init__(self, server, token):
        self.url, self.token = server["base"] + "/mcp", token

    def call(self, tool, **args):
        """Returns (is_error, payload_dict_or_text)."""
        async def run():
            async with streamablehttp_client(self.url, headers={"Authorization": f"Bearer {self.token}"}) as (r, w, _):
                async with ClientSession(r, w) as s:
                    await s.initialize()
                    res = await s.call_tool(tool, args)
                    if res.isError:
                        txt = res.content[0].text
                        try:
                            return True, json.loads(txt.split(": ", 1)[1] if txt.startswith("Error executing") else txt)
                        except Exception:
                            return True, {"raw": txt}
                    return False, res.structuredContent
        return asyncio.run(run())

    def ok(self, tool, **args):
        err, data = self.call(tool, **args)
        assert not err, data
        return data

    def err(self, tool, **args):
        err, data = self.call(tool, **args)
        assert err, f"expected error from {tool}, got {data}"
        return data


@pytest.fixture()
def client(server):
    def _make(**profile):
        return Mcp(server, make_token(server, **profile))
    return _make


@pytest.fixture()
def slow_client(slow_server):
    def _make(**profile):
        return Mcp(slow_server, make_token(slow_server, **profile))
    return _make


def dishes():
    return json.loads((ROOT / "data" / "dishes.json").read_text())


def restaurants():
    return {r["id"]: r for r in json.loads((ROOT / "data" / "restaurants.json").read_text())}
