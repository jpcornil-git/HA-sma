"""SMA Webbox component entry point."""
import logging
import asyncio
import voluptuous as vol
from datetime import timedelta
from ipaddress import ip_address
from typing import Tuple

import homeassistant.helpers.config_validation as cv
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import (
    CONF_IP_ADDRESS,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_TIMEOUT,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .const import *

from .sma_webbox import (
    WEBBOX_PORT,
    WEBBOX_TIMEOUT,
    SmaWebboxBadResponseException,
    SmaWebboxConnectionException,
    SmaWebboxTimeoutException,
    WebboxClientProtocol,
    WebboxClientInstance,
)

_LOGGER = logging.getLogger(__name__)


def _validate_ip_address(value: str) -> str:
    """Validate an IP address while preserving its string representation."""
    try:
        ip_address(value)
    except ValueError as err:
        raise vol.Invalid("Invalid IP address") from err
    return value


CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Required(CONF_IP_ADDRESS): vol.All(
                    cv.string, _validate_ip_address
                ),
                vol.Optional(CONF_PORT, default=WEBBOX_PORT): cv.port,
                vol.Optional(
                    CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                ): cv.positive_int,
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Setup component."""

    # Initiate a configflow from a configuration.yaml entry if any.
    if DOMAIN in config:
        _LOGGER.info("Setting up %s component from configuration.yaml", DOMAIN)
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_IMPORT},
                data=config[DOMAIN],
            )
        )

    return True


async def async_setup_api(hass: HomeAssistant) -> asyncio.DatagramProtocol:
    """Setup api (udp connection) proxy."""

    async with hass.data[DOMAIN][SMA_WEBBOX_API_LOCK]:
        # Check after waiting: another entry may have initialized the API.
        if SMA_WEBBOX_API in hass.data[DOMAIN]:
            return hass.data[DOMAIN][SMA_WEBBOX_API]

        # Create UDP client proxy
        on_connected = hass.loop.create_future()
        _, api = await hass.loop.create_datagram_endpoint(
            lambda: WebboxClientProtocol(on_connected),
            local_addr=("0.0.0.0", WEBBOX_PORT),
            #reuse_port=True,
        )

        # Wait for socket ready signal
        try:
            await asyncio.wait_for(
                on_connected, timeout=10
            )
        except TimeoutError as exc:
            api.close()
            raise SmaWebboxConnectionException(
                f"Unable to setup UDP client for port {WEBBOX_PORT}"
            ) from exc

        # Store shared API object
        hass.data[DOMAIN][SMA_WEBBOX_API] = api
        _LOGGER.info("%s API created", DOMAIN)

        # Close asyncio protocol on shutdown
        async def async_close_api(event):  # pylint: disable=unused-argument
            """Close the transport/protocol."""
            api.close()

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, async_close_api)

        return api


async def async_setup_instance(
    hass: HomeAssistant, ip_address: str, udp_port: int, timeout: int = WEBBOX_TIMEOUT
) -> WebboxClientInstance:
    """Open a connection to the webbox and build device model."""

    domain_data = hass.data.setdefault(DOMAIN, {})
    domain_data.setdefault(SMA_WEBBOX_API_LOCK, asyncio.Lock())

    api = await async_setup_api(hass)

    instance = WebboxClientInstance(
        hass.loop,
        api,
        (ip_address, udp_port),
        timeout,
    )
    # Build webbox model (fetch device tree)
    await instance.create_webbox_model()

    return instance


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up sma webbox from a config entry."""
    # Get timeout from options (falling back to data if not set, or default)
    timeout = entry.options.get(CONF_TIMEOUT, entry.data.get(CONF_TIMEOUT, WEBBOX_TIMEOUT))

    # Setup connection
    try:
        instance = await async_setup_instance(
            hass, entry.data[CONF_IP_ADDRESS], entry.data[CONF_PORT], timeout
        )
    except (OSError, SmaWebboxConnectionException) as exc:
        raise ConfigEntryNotReady from exc

    # Define the coordinator update callback
    async def async_update_data():
        """Update SMA webbox sensors."""
        try:
            await instance.fetch_webbox_data()
        except (
            SmaWebboxBadResponseException,
            SmaWebboxTimeoutException,
        ) as exc:
            raise UpdateFailed(exc) from exc

    interval = timedelta(
        seconds=entry.options.get(
            CONF_SCAN_INTERVAL, entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
    )

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name="sma_webbox_coordinator",
        update_method=async_update_data,
        update_interval=interval,
    )

    # Try to fetch initial data, bail out otherwise
    await coordinator.async_config_entry_first_refresh()

    # Expose data required by coordinated entities
    hass.data[DOMAIN].setdefault(SMA_WEBBOX_ENTRIES, {})
    hass.data[DOMAIN][SMA_WEBBOX_ENTRIES][entry.entry_id] = {
        SMA_WEBBOX_INSTANCE: instance,
        SMA_WEBBOX_COORDINATOR: coordinator,
    }

    _LOGGER.info(
        "SMA Webbox instance created (%s:%d)",
        entry.data[CONF_IP_ADDRESS],
        entry.data[CONF_PORT],
    )

    # Listen for options changes
    entry.async_on_unload(entry.add_update_listener(update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, [Platform.SENSOR])

    return True


async def update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry, [Platform.SENSOR]
    )
    if unload_ok:
        hass.data[DOMAIN][SMA_WEBBOX_ENTRIES].pop(entry.entry_id)

        _LOGGER.info(
            "SMA Webbox instance unloaded(%s:%d)",
            entry.data[CONF_IP_ADDRESS],
            entry.data[CONF_PORT],
        )

    return unload_ok
