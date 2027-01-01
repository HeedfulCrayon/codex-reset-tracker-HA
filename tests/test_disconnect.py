"""Exercise aiohttp disconnect retry over a real Unix socket."""

import asyncio
import gc
import json
import socket
from datetime import UTC, datetime
from types import SimpleNamespace

import aiohttp
import pytest_socket
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import aiohttp_client
from pytest_homeassistant_custom_component.common import MockConfigEntry


async def test_disconnect_sends_one_request_and_cleans_failed_session(
    hass, enable_custom_integrations, tmp_path, monkeypatch
):
    # Permit only Unix connections; the HA test plugin normally blocks those too.
    monkeypatch.setattr(socket.socket, "connect", socket.socket.connect)
    pytest_socket.socket_allow_hosts([], allow_unix_socket=True)
    socket_path = str(tmp_path / "ha.sock")
    requests = []
    sessions = []
    reply_success = False
    connector = aiohttp.UnixConnector(path=socket_path)

    async def disconnect(reader, writer):
        try:
            requests.append(await reader.readuntil(b"\r\n\r\n"))
            sessions.extend(
                obj
                for obj in gc.get_objects()
                if isinstance(obj, aiohttp.ClientSession)
                and obj.connector is connector
                and obj not in sessions
            )
            if reply_success:
                body = json.dumps(
                    {
                        "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
                        "updated_at": datetime.now(UTC).isoformat(),
                    }
                ).encode()
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Length: "
                    + str(len(body)).encode()
                    + b"\r\nConnection: close\r\n\r\n"
                    + body
                )
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_unix_server(disconnect, path=socket_path)
    monkeypatch.setattr(aiohttp_client, "_async_get_connector", lambda *args: connector)
    try:
        entry = MockConfigEntry(
            domain="codex_reset_tracker", unique_id="global", data={}
        )
        entry.add_to_hass(hass)
        assert not await hass.config_entries.async_setup(entry.entry_id)
        assert entry.state == ConfigEntryState.SETUP_RETRY
        assert len(requests) == 1
        assert len(sessions) == 1 and sessions[0].closed
        reply_success = True
        hass.data["codex_reset_tracker_deadline"] = 0
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert len(requests) == 2
        assert len(sessions) == 2 and not sessions[1].closed
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert sessions[1].closed
    finally:
        server.close()
        await server.wait_closed()
        await connector.close()


async def test_cooldown_spaces_actual_forecast_and_timeline_requests(
    hass, enable_custom_integrations, tmp_path, monkeypatch
):
    from custom_components import codex_reset_tracker

    monkeypatch.setattr(socket.socket, "connect", socket.socket.connect)
    pytest_socket.socket_allow_hosts([], allow_unix_socket=True)
    socket_path = str(tmp_path / "rate-limit.sock")
    clock = SimpleNamespace(value=1000.0)
    monkeypatch.setattr(
        codex_reset_tracker, "time", SimpleNamespace(monotonic=lambda: clock.value)
    )
    requests = []

    class SlowFirstConnection(aiohttp.UnixConnector):
        async def _create_connection(self, *args, **kwargs):
            if not requests:
                clock.value += 20
            return await super()._create_connection(*args, **kwargs)

    connector = SlowFirstConnection(path=socket_path)
    monkeypatch.setattr(aiohttp_client, "_async_get_connector", lambda *args: connector)

    async def serve(reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            path = request.split(b" ")[1]
            requests.append((path, clock.value))
            payload = (
                {
                    "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
                    "updated_at": datetime.now(UTC).isoformat(),
                }
                if path == b"/api/forecast"
                else {"events": []}
            )
            body = json.dumps(payload).encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\nConnection: close\r\n\r\n"
                + body
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_unix_server(serve, path=socket_path):
        try:
            entry = MockConfigEntry(
                domain="codex_reset_tracker", unique_id="global", data={}
            )
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
            clock.value = 1061.0
            await entry.runtime_data.timeline.async_refresh()
            assert requests == [(b"/api/forecast", 1020.0)]
            clock.value = 1080.0
            await entry.runtime_data.timeline.async_refresh()
            assert requests == [(b"/api/forecast", 1020.0), (b"/api/timeline", 1080.0)]
        finally:
            await hass.config_entries.async_unload(entry.entry_id)
            await connector.close()
