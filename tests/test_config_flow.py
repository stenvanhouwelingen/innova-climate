"""Tests for the Innova Climate config, discovery, reconfigure, and options flows."""

from __future__ import annotations

from ipaddress import ip_address
from unittest.mock import patch

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    SOURCE_ZEROCONF,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from modbus_connection import (
    ExceptionCode,
    IllegalDataAddressError,
    ModbusTimeoutError,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.innova_climate.const import (
    BOARD_FAMILY_AUTO,
    CONF_BAUDRATE,
    CONF_BOARD_FAMILY,
    CONF_CONNECTION_TYPE,
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL_PORT,
    CONF_SLAVE_ID,
    CONNECTION_TYPE_SERIAL,
    CONNECTION_TYPE_TCP,
    DOMAIN,
)
from custom_components.innova_climate.innova_modbus import InnovaBoardFamily
from tests.conftest import MockModbusUnit, build_legacy_registers


async def test_user_tcp_flow_success_and_validation_errors(
    hass: HomeAssistant,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test manual TCP flow validation errors and successful creation."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "tcp"

    # 1. Connection failure returns cannot_connect
    patch_modbus_unit.read_error = ModbusTimeoutError("Timed out")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "192.168.1.80",
            CONF_PORT: 8899,
            CONF_SLAVE_ID: 1,
            CONF_BOARD_FAMILY: InnovaBoardFamily.N273025D,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    # 2. Recover and succeed
    patch_modbus_unit.read_error = None
    with patch("custom_components.innova_climate.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.1.80",
                CONF_PORT: 8899,
                CONF_SLAVE_ID: 1,
                CONF_BOARD_FAMILY: InnovaBoardFamily.N273025D,
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Innova Fancoil (192.168.1.80:8899 ID 1)"
    assert result["data"][CONF_HOST] == "192.168.1.80"
    assert result["data"][CONF_PORT] == 8899
    assert result["data"][CONF_SLAVE_ID] == 1


async def test_user_serial_flow_and_device_in_use(
    hass: HomeAssistant,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test manual Serial flow including bus-conflict error mapping."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "serial"

    # Simulate conflicting link settings
    with patch(
        "custom_components.innova_climate.config_flow.async_get_temporary_unit",
        side_effect=HomeAssistantError("device in use"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_SERIAL_PORT: "/dev/ttyUSB0",
                CONF_BAUDRATE: "9600",
                CONF_SLAVE_ID: 2,
                CONF_BOARD_FAMILY: InnovaBoardFamily.N273025C,
            },
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "device_in_use"}

    # Retry successfully
    with patch("custom_components.innova_climate.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_SERIAL_PORT: "/dev/ttyUSB0",
                CONF_BAUDRATE: "9600",
                CONF_SLAVE_ID: 2,
                CONF_BOARD_FAMILY: InnovaBoardFamily.N273025C,
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_BAUDRATE] == 9600
    assert result["data"][CONF_BOARD_FAMILY] == InnovaBoardFamily.N273025C


async def test_zeroconf_discovery_and_ip_update(
    hass: HomeAssistant,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test Zeroconf discovery filtering, creation, and IP update on DHCP change."""
    non_innova = ZeroconfServiceInfo(
        ip_address=ip_address("192.168.1.40"),
        ip_addresses=[ip_address("192.168.1.40")],
        port=6053,
        hostname="living-room-lamp.local.",
        type="_esphomelib._tcp.local.",
        name="living-room-lamp._esphomelib._tcp.local.",
        properties={"mac": "112233445566"},
    )
    res_abort = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=non_innova
    )
    assert res_abort["type"] is FlowResultType.ABORT
    assert res_abort["reason"] == "not_innova_device"

    innova_info = ZeroconfServiceInfo(
        ip_address=ip_address("192.168.1.50"),
        ip_addresses=[ip_address("192.168.1.50")],
        port=6053,
        hostname="innova-nanoc6-living.local.",
        type="_esphomelib._tcp.local.",
        name="innova-nanoc6-living._esphomelib._tcp.local.",
        properties={"mac": "aabbccddeeff"},
    )
    res = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=innova_info
    )
    assert res["type"] is FlowResultType.FORM
    assert res["step_id"] == "discovery_confirm"

    with patch(
        "custom_components.innova_climate.async_setup_entry", return_value=True
    ) as mock_setup:
        res = await hass.config_entries.flow.async_configure(
            res["flow_id"],
            {
                CONF_HOST: "192.168.1.50",
                CONF_PORT: 8899,
                CONF_SLAVE_ID: 1,
                CONF_BOARD_FAMILY: InnovaBoardFamily.N273025D,
            },
        )
        assert res["type"] is FlowResultType.CREATE_ENTRY
        created_entry = res["result"]
        assert created_entry.data["mac"] == "aabbccddeeff"

        # Re-discover same MAC on a new IP -> updates existing entry host & unique_id
        updated_info = ZeroconfServiceInfo(
            ip_address=ip_address("192.168.1.99"),
            ip_addresses=[ip_address("192.168.1.99")],
            port=6053,
            hostname="innova-nanoc6-living.local.",
            type="_esphomelib._tcp.local.",
            name="innova-nanoc6-living._esphomelib._tcp.local.",
            properties={"mac": "AABBCCDDEEFF"},
        )
        res_update = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_ZEROCONF}, data=updated_info
        )
        await hass.async_block_till_done()

    assert res_update["type"] is FlowResultType.ABORT
    assert res_update["reason"] == "already_configured"
    assert created_entry.data[CONF_HOST] == "192.168.1.99"
    assert created_entry.unique_id == "innova_tcp_192.168.1.99_8899_1"
    assert len(mock_setup.mock_calls) == 2


async def test_reconfigure_tcp_and_collision_and_options(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test reconfigure flow validation, collision abort, success, and options flow."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    other_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Other Innova",
        unique_id="innova_tcp_192.168.1.99_8899_1",
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP,
            CONF_HOST: "192.168.1.99",
            CONF_PORT: 8899,
            CONF_SLAVE_ID: 1,
            CONF_BOARD_FAMILY: InnovaBoardFamily.N273025D,
        },
    )
    other_entry.add_to_hass(hass)

    # 1. Collision aborts
    result = await tcp_config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "192.168.1.99",
            CONF_PORT: 8899,
            CONF_SLAVE_ID: 1,
            CONF_BOARD_FAMILY: InnovaBoardFamily.N273025D,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"

    # 2. Validation error then successful update including board_family
    result = await tcp_config_entry.start_reconfigure_flow(hass)
    patch_modbus_unit.read_error = ModbusTimeoutError("Unreachable")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "192.168.1.85",
            CONF_PORT: 8899,
            CONF_SLAVE_ID: 3,
            CONF_BOARD_FAMILY: InnovaBoardFamily.N273025C,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    patch_modbus_unit.read_error = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "192.168.1.85",
            CONF_PORT: 8899,
            CONF_SLAVE_ID: 3,
            CONF_BOARD_FAMILY: InnovaBoardFamily.N273025C,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert tcp_config_entry.data[CONF_HOST] == "192.168.1.85"
    assert tcp_config_entry.data[CONF_SLAVE_ID] == 3
    assert tcp_config_entry.data[CONF_BOARD_FAMILY] == InnovaBoardFamily.N273025C
    assert tcp_config_entry.unique_id == "innova_tcp_192.168.1.85_8899_3"

    # 3. Options flow
    opt_result = await hass.config_entries.options.async_init(tcp_config_entry.entry_id)
    assert opt_result["type"] is FlowResultType.FORM
    assert opt_result["step_id"] == "init"
    opt_result = await hass.config_entries.options.async_configure(
        opt_result["flow_id"],
        {CONF_SCAN_INTERVAL: 20},
    )
    assert opt_result["type"] is FlowResultType.CREATE_ENTRY
    assert tcp_config_entry.options == {CONF_SCAN_INTERVAL: 20}


async def test_reconfigure_serial_entry(
    hass: HomeAssistant,
    serial_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test reconfiguring a serial config entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": SOURCE_RECONFIGURE,
            "entry_id": serial_config_entry.entry_id,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    with patch("custom_components.innova_climate.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_SERIAL_PORT: "/dev/ttyUSB1",
                CONF_BAUDRATE: "19200",
                CONF_SLAVE_ID: 4,
                CONF_BOARD_FAMILY: InnovaBoardFamily.N273025D,
            },
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert serial_config_entry.data[CONF_SERIAL_PORT] == "/dev/ttyUSB1"
    assert serial_config_entry.data[CONF_BAUDRATE] == 19200
    assert serial_config_entry.unique_id == "innova_serial_/dev/ttyUSB1_4"


async def test_auto_detect_board_family(
    hass: HomeAssistant,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test BOARD_FAMILY_AUTO resolves both modern N273025D and legacy N273025C units."""
    # 1. Modern board auto-detected (default BOARD_FAMILY_AUTO)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP},
    )
    with patch("custom_components.innova_climate.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.1.81",
                CONF_PORT: 8899,
                CONF_SLAVE_ID: 1,
                CONF_BOARD_FAMILY: BOARD_FAMILY_AUTO,
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_BOARD_FAMILY] == InnovaBoardFamily.N273025D

    # 2. Legacy board auto-detected when firmware (198) and modern SP (305) fail with IllegalDataAddressError
    class LegacyAutoUnit(MockModbusUnit):
        async def read_holding_registers(self, address: int, count: int) -> list[int]:
            if address in (198, 305):
                raise IllegalDataAddressError(ExceptionCode.ILLEGAL_DATA_ADDRESS)
            return await super().read_holding_registers(address, count)

    legacy_unit = LegacyAutoUnit(build_legacy_registers())
    with (
        patch(
            "custom_components.innova_climate.config_flow.async_get_temporary_unit"
        ) as mock_temp,
        patch("custom_components.innova_climate.async_setup_entry", return_value=True),
    ):
        mock_temp.return_value.__aenter__.return_value = legacy_unit
        res2 = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        res2 = await hass.config_entries.flow.async_configure(
            res2["flow_id"],
            {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP},
        )
        res2 = await hass.config_entries.flow.async_configure(
            res2["flow_id"],
            {
                CONF_HOST: "192.168.1.82",
                CONF_PORT: 8899,
                CONF_SLAVE_ID: 2,
                CONF_BOARD_FAMILY: BOARD_FAMILY_AUTO,
            },
        )
    assert res2["type"] is FlowResultType.CREATE_ENTRY
    assert res2["data"][CONF_BOARD_FAMILY] == InnovaBoardFamily.N273025C
