"""Verify Home Assistant selects the custom domain and imports every platform."""

import importlib
from pathlib import Path

from homeassistant import loader
from homeassistant.core import HomeAssistant


async def test_core_domain_override(tmp_path: Path) -> None:
    hass = HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    try:
        integration = await loader.async_get_integration(hass, "apple_tv")
        assert integration.pkg_path == "custom_components.apple_tv"
        assert integration.is_built_in is False
        assert integration.version is not None
        for platform in ("config_flow", "media_player", "remote", "binary_sensor", "diagnostics"):
            module = await hass.async_add_executor_job(
                importlib.import_module, f"custom_components.apple_tv.{platform}"
            )
            assert "custom_components/apple_tv" in module.__file__
    finally:
        await hass.async_stop()
