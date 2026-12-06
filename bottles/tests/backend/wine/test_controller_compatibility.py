from unittest.mock import Mock

import pytest

from bottles.backend.models.config import BottleConfig
from bottles.backend.wine.regkeys import RegKeys


@pytest.mark.parametrize(
    ("output", "enabled"),
    [("", False), ("DisableHidraw    REG_DWORD    0x0", False),
     ("DisableHidraw    REG_DWORD    0x1", True)],
)
def test_controller_compatibility_reads_winebus_value(output, enabled):
    from bottles.backend.models.result import Result

    keys = RegKeys(BottleConfig())
    keys.reg.launch = Mock(return_value=Result(True, data=output))

    result = keys.get_xinput_compatibility()

    assert result.ok
    assert result.data is enabled
    assert "CurrentControlSet" in keys.reg.launch.call_args.args[0]


@pytest.mark.parametrize(("enabled", "value"), [(True, "00000001"), (False, "-")])
def test_controller_compatibility_changes_only_disable_hidraw(enabled, value):
    keys = RegKeys(BottleConfig())
    keys.reg.import_bundle = Mock()

    assert keys.set_xinput_compatibility(enabled) is keys.reg.import_bundle.return_value
    keys.reg.import_bundle.assert_called_once_with({
        r"HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\winebus": [
            {"value": "DisableHidraw", "key_type": "dword", "data": value},
        ],
    })
