"""Config flow."""

from homeassistant import config_entries


class ConfigFlow(config_entries.ConfigFlow, domain="codex_reset_tracker"):
    """Configure a single forecast."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id("global")
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="Codex Reset Tracker", data={})
        return self.async_show_form(step_id="user")
