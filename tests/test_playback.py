"""Exercise the actual downstream entity with real HA and pyatv types."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from homeassistant.components.media_player import MediaPlayerState
from pyatv.const import DeviceState, FeatureName, PowerState
from pyatv.interface import Playing

from custom_components.apple_tv.media_player import AppleTvMediaPlayer
from custom_components.apple_tv.remote import AppleTVRemote


@pytest.fixture
def player() -> AppleTvMediaPlayer:
    manager = SimpleNamespace(is_connecting=False, is_on=True)
    entity = AppleTvMediaPlayer("Living room", "existing-unique-id", manager)
    entity.atv = Mock()
    entity.atv.power.power_state = PowerState.On
    entity._is_feature_available = Mock(return_value=True)
    return entity


@pytest.mark.parametrize("power", [PowerState.On, PowerState.Off, PowerState.Unknown])
def test_active_playback_wins(player: AppleTvMediaPlayer, power: PowerState) -> None:
    player.atv.power.power_state = power
    player._playing = Playing(device_state=DeviceState.Playing)
    assert player.state is MediaPlayerState.PLAYING


@pytest.mark.parametrize(
    "state",
    [
        DeviceState.Idle,
        DeviceState.Loading,
        DeviceState.Seeking,
        DeviceState.Stopped,
    ],
)
def test_standby_without_playback_is_off(player: AppleTvMediaPlayer, state: DeviceState) -> None:
    player.atv.power.power_state = PowerState.Off
    player._playing = Playing(device_state=state)
    assert player.state is MediaPlayerState.OFF


def test_standby_without_metadata(player: AppleTvMediaPlayer) -> None:
    player.atv.power.power_state = PowerState.Off
    assert player.state is MediaPlayerState.OFF


@pytest.mark.parametrize("power", [PowerState.On, PowerState.Off, PowerState.Unknown])
def test_paused_playback_wins(player: AppleTvMediaPlayer, power: PowerState) -> None:
    player.atv.power.power_state = power
    player._playing = Playing(device_state=DeviceState.Paused)
    assert player.state is MediaPlayerState.PAUSED


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (DeviceState.Idle, MediaPlayerState.IDLE),
        (DeviceState.Loading, MediaPlayerState.IDLE),
        (DeviceState.Paused, MediaPlayerState.PAUSED),
        (DeviceState.Seeking, MediaPlayerState.PAUSED),
        (DeviceState.Stopped, MediaPlayerState.PAUSED),
    ],
)
def test_awake_mapping(
    player: AppleTvMediaPlayer, state: DeviceState, expected: MediaPlayerState
) -> None:
    player._playing = Playing(device_state=state)
    assert player.state is expected


def test_unsupported_power_state_uses_playback(player: AppleTvMediaPlayer) -> None:
    player.atv.power.power_state = PowerState.Off
    player._is_feature_available.return_value = False
    player._playing = Playing(device_state=DeviceState.Stopped)
    assert player.state is MediaPlayerState.PAUSED
    player._is_feature_available.assert_called_with(FeatureName.PowerState)


@pytest.mark.parametrize(
    ("is_connecting", "is_on", "expected"),
    [
        (True, True, None),
        (False, True, None),
        (False, False, MediaPlayerState.OFF),
    ],
)
@pytest.mark.parametrize("state", [DeviceState.Playing, DeviceState.Paused])
def test_disconnect_does_not_reuse_playing(
    player: AppleTvMediaPlayer,
    is_connecting: bool,
    is_on: bool,
    expected: MediaPlayerState | None,
    state: DeviceState,
) -> None:
    player._playing = Playing(device_state=state)
    player.atv = None
    player.manager.is_connecting = is_connecting
    player.manager.is_on = is_on
    assert player.state is expected


@pytest.mark.parametrize("state", [DeviceState.Playing, DeviceState.Paused])
def test_reconnecting_with_connection_does_not_report_cached_playback(
    player: AppleTvMediaPlayer,
    state: DeviceState,
) -> None:
    player._playing = Playing(device_state=state)
    player.manager.is_connecting = True
    assert player.state is None


def test_push_and_power_updates(player: AppleTvMediaPlayer) -> None:
    player.async_write_ha_state = Mock()
    player.atv.power.power_state = PowerState.Off
    player.playstatus_update(Mock(), Playing(device_state=DeviceState.Playing))
    assert player.state is MediaPlayerState.PLAYING
    player.powerstate_update(PowerState.On, PowerState.Off)
    assert player.state is MediaPlayerState.PLAYING
    player.playstatus_update(Mock(), Playing(device_state=DeviceState.Paused))
    assert player.state is MediaPlayerState.PAUSED
    player.powerstate_update(PowerState.On, PowerState.Off)
    assert player.state is MediaPlayerState.PAUSED
    player.playstatus_update(Mock(), Playing(device_state=DeviceState.Playing))
    assert player.state is MediaPlayerState.PLAYING
    player.playstatus_update(Mock(), Playing(device_state=DeviceState.Stopped))
    assert player.state is MediaPlayerState.OFF
    assert player.async_write_ha_state.call_count == 6


def test_remote_retains_connection_semantics(player: AppleTvMediaPlayer) -> None:
    remote = AppleTVRemote("Living room", "existing-unique-id", player.manager)
    remote.atv = player.atv
    player.atv.power.power_state = PowerState.Off
    assert remote.is_on is True
    remote.atv = None
    assert remote.is_on is False
    assert remote.unique_id == player.unique_id == "existing-unique-id"


def test_playstatus_error_discards_cached_playing(player: AppleTvMediaPlayer) -> None:
    player.async_write_ha_state = Mock()
    player.atv.power.power_state = PowerState.Off
    player._playing = Playing(device_state=DeviceState.Playing)
    player.playstatus_error(Mock(), ConnectionError("test"))
    assert player.state is MediaPlayerState.OFF
    assert player._playing is None


def test_awake_without_metadata_is_unknown(player: AppleTvMediaPlayer) -> None:
    assert player.state is None
