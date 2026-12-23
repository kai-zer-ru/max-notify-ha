"""Тесты сенсоров id последнего сообщения."""

from __future__ import annotations

from types import SimpleNamespace

from custom_components.max_notify.message_state import (
    set_last_incoming_message_id,
    set_last_outgoing_message_id,
)
from custom_components.max_notify.sensor import (
    MaxNotifyLastIncomingMessageIdSensor,
    MaxNotifyLastOutgoingMessageIdSensor,
)


def test_outgoing_sensor_reads_store(hass, mock_config_entry) -> None:
    sub = SimpleNamespace(subentry_id="sub-1", title="User 111")
    sensor = MaxNotifyLastOutgoingMessageIdSensor(
        hass, mock_config_entry, recipient_id=111, subentry=sub
    )
    assert sensor.native_value is None
    set_last_outgoing_message_id(
        hass, mock_config_entry.entry_id, "mid.out", recipient_id=111
    )
    assert sensor.native_value == "mid.out"
    assert sensor.unique_id == f"{mock_config_entry.entry_id}_sub-1_last_outgoing_message_id"


def test_incoming_sensor_reads_store(hass, mock_config_entry) -> None:
    sub = SimpleNamespace(subentry_id="sub-2", title="Chat -5")
    sensor = MaxNotifyLastIncomingMessageIdSensor(
        hass, mock_config_entry, recipient_id=-5, subentry=sub
    )
    assert sensor.native_value is None
    set_last_incoming_message_id(
        hass, mock_config_entry.entry_id, "mid.in", recipient_id=-5
    )
    assert sensor.native_value == "mid.in"
    assert sensor.unique_id == f"{mock_config_entry.entry_id}_sub-2_last_incoming_message_id"
