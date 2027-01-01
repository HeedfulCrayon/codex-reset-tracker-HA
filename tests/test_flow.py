"""Config flow tests."""

from homeassistant import config_entries


async def test_flow_creates_singleton_entry(
    hass, enable_custom_integrations, aioclient_mock
):
    from datetime import UTC, datetime

    aioclient_mock.get(
        "https://codex-reset.com/api/forecast",
        json={
            "updated_at": datetime.now(UTC).isoformat(),
            "probabilities": {"rounded_24h": 11, "rounded_48h": 21},
        },
    )
    form = await hass.config_entries.flow.async_init(
        "codex_reset_tracker", context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    assert result["type"] == "create_entry"
    assert result["result"].unique_id == "global"
    await hass.async_block_till_done()


async def test_duplicate_aborts(hass, enable_custom_integrations):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain="codex_reset_tracker", unique_id="global")
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        "codex_reset_tracker", context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"


async def test_flow_shows_confirmation(hass, enable_custom_integrations):
    result = await hass.config_entries.flow.async_init(
        "codex_reset_tracker", context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "user"
