"""Sensor platform for SMA Webbox integration."""
from __future__ import annotations

import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTime,
    UnitOfTemperature,
    UnitOfIrradiance,
    UnitOfSpeed,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)

from .const import DOMAIN, SMA_WEBBOX_ENTRIES, SMA_WEBBOX_COORDINATOR, SMA_WEBBOX_INSTANCE
from .sma_webbox import (
    WEBBOX_CHANNEL_VALUES,
    WEBBOX_REP_DEVICE_NAME,
    WEBBOX_REP_DEVICES,
    WEBBOX_REP_OVERVIEW,
    WEBBOX_REP_VALUE_UNIT,
    WEBBOX_REP_VALUE_VALUE,
    WEBBOX_UNIT_AMPERE,
    WEBBOX_UNIT_HERTZ,
    WEBBOX_UNIT_HOURS,
    WEBBOX_UNIT_KILO_WATT_HOUR,
    WEBBOX_UNIT_OHMS,
    WEBBOX_UNIT_VOLT,
    WEBBOX_UNIT_WATT,
    WEBBOX_UNIT_TEMP_CELSIUS,
    WEBBOX_UNIT_TEMP_KELVIN,
    WEBBOX_UNIT_TEMP_FAHRENHEIT,
    WEBBOX_UNIT_WATTS_PER_SQUARE_METER,
    WEBBOX_UNIT_METERS_PER_SECOND,
    WEBBOX_UNIT_KILOMETERS_PER_HOUR,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up SMA Webbox sensors."""
    sma_webbox = hass.data[DOMAIN][SMA_WEBBOX_ENTRIES][config_entry.entry_id]

    instance = sma_webbox[SMA_WEBBOX_INSTANCE]
    coordinator = sma_webbox[SMA_WEBBOX_COORDINATOR]

    _LOGGER.info(
        "Creating sensors for %s:%d %s integration",
        instance.addr[0],
        instance.addr[1],
        DOMAIN,
    )

    entities = []

    device_id = 0
    # Create DeviceInfo for webbox 'plant'
    device_info = DeviceInfo(
        configuration_url=f"http://{instance.addr[0]}",
        identifiers={(DOMAIN, config_entry.entry_id)},
        manufacturer="SMA",
        model="Webbox",
        name=f"{DOMAIN}[{instance.addr[0]}:{device_id}]:My Plant",
    )

    # Add sensors from PlantOverview
    for name, data_dict in instance.data[WEBBOX_REP_OVERVIEW].items():
        entities.append(
            SMAWebboxSensor(
                f"{DOMAIN}_{instance.addr[0]}_{device_id}_{name}",
                data_dict,
                coordinator,
                config_entry.unique_id,
                device_info,
            )
        )

    # Register the webbox plant device.
    # DeviceInfo is a plain dict (TypedDict) on older HA versions and a
    # dataclass with as_dict() on newer ones; support both.
    device_info_dict = (
        device_info.as_dict() if hasattr(device_info, "as_dict") else dict(device_info)
    )
    plant_device = device_registry.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        **device_info_dict,
    )

    # Add sensors from device list
    # TODO: Handle hierarchy ('children' nodes) pylint: disable=fixme
    for device in instance.data[WEBBOX_REP_DEVICES]:
        device_id += 1
        # Create DeviceInfo for each webbox device
        device_info = DeviceInfo(
            configuration_url=plant_device.configuration_url,
            identifiers={(DOMAIN, device[WEBBOX_REP_DEVICE_NAME])},
            manufacturer=plant_device.manufacturer,
            model=plant_device.model,
            name=f"{DOMAIN}[{instance.addr[0]}:{device_id}]:{device[WEBBOX_REP_DEVICE_NAME]}",
            via_device_id=plant_device.id,
        )
        for name, data_dict in device[WEBBOX_CHANNEL_VALUES].items():
            entities.append(
                SMAWebboxSensor(
                    f"{DOMAIN}_{instance.addr[0]}_{device_id}_{name}",
                    data_dict,
                    coordinator,
                    config_entry.unique_id,
                    device_info,
                )
            )

    async_add_entities(entities)


class SMAWebboxSensor(CoordinatorEntity, SensorEntity):
    """Representation of a SMA Webbox sensor."""

    def __init__(# pylint: disable=too-many-arguments too-many-positional-arguments
        self,
        name: str,
        data: dict,
        coordinator: DataUpdateCoordinator,
        config_entry_unique_id: str,
        device_info: DeviceInfo,
    ) -> None:
        """Attach sensor to coordinator so we are scheduled on updates."""
        super().__init__(coordinator)

        # Keep a reference to sensor data (updated by ordinator)
        self._data = data
        self._name = name
        self._unique_id = f"{config_entry_unique_id}-{name}"
        self._device_info = device_info

        if WEBBOX_REP_VALUE_UNIT in self._data:
            self.set_sensor_attributes(self._data[WEBBOX_REP_VALUE_UNIT])

    def set_sensor_attributes(self, unit) -> None: # pylint: disable= too-many-branches too-many-statements
        """Define HA sensor attributes based on webbox units."""
        if unit == WEBBOX_UNIT_AMPERE:
            self._attr_unit_of_measurement = UnitOfElectricCurrent.AMPERE
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.CURRENT
        elif unit == WEBBOX_UNIT_VOLT:
            self._attr_unit_of_measurement = UnitOfElectricPotential.VOLT
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.VOLTAGE
        elif unit == WEBBOX_UNIT_HERTZ:
            self._attr_unit_of_measurement = UnitOfFrequency.HERTZ
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.FREQUENCY
        elif unit == WEBBOX_UNIT_WATT:
            self._attr_unit_of_measurement = UnitOfPower.WATT
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.POWER
        elif unit == WEBBOX_UNIT_KILO_WATT_HOUR:
            self._attr_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
            self._attr_device_class = SensorDeviceClass.ENERGY
        elif unit == WEBBOX_UNIT_HOURS:
            self._attr_unit_of_measurement = UnitOfTime.HOURS
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
            self._attr_device_class = SensorDeviceClass.DURATION
        elif unit == WEBBOX_UNIT_TEMP_CELSIUS:
            self._attr_unit_of_measurement = UnitOfTemperature.CELSIUS
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
        elif unit == WEBBOX_UNIT_TEMP_KELVIN:
            self._attr_unit_of_measurement = UnitOfTemperature.KELVIN
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
        elif unit == WEBBOX_UNIT_TEMP_FAHRENHEIT:
            self._attr_unit_of_measurement = UnitOfTemperature.FAHRENHEIT
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
        elif unit == WEBBOX_UNIT_WATTS_PER_SQUARE_METER:
            self._attr_unit_of_measurement = UnitOfIrradiance.WATTS_PER_SQUARE_METER
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.IRRADIANCE
        elif unit == WEBBOX_UNIT_METERS_PER_SECOND:
            self._attr_unit_of_measurement = UnitOfSpeed.METERS_PER_SECOND
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.WIND_SPEED
        elif unit == WEBBOX_UNIT_KILOMETERS_PER_HOUR:
            self._attr_unit_of_measurement = UnitOfSpeed.KILOMETERS_PER_HOUR
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_device_class = SensorDeviceClass.WIND_SPEED
        elif unit == WEBBOX_UNIT_OHMS:
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def name(self) -> str:
        """Return the name of the sensor."""
        return self._name

    @property
    def device_info(self) -> DeviceInfo:
        """Return sensor's device info."""
        return self._device_info

    @property
    def native_value(self) -> StateType:
        """Return the state of the sensor."""
        value = self._data[WEBBOX_REP_VALUE_VALUE]
        try:
            if hasattr(self, '_attr_state_class'):
                value = float(value)
        except ValueError:
            value = None

        return value

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit the value is expressed in."""
        return self._attr_unit_of_measurement

    @property
    def unique_id(self) -> str:
        """Return a unique identifier for this sensor."""
        return self._unique_id

    @property
    def entity_registry_enabled_default(self) -> bool:
        """Sensor should be manually enabled after first registration."""
        return False
