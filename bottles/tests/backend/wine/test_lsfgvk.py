from types import SimpleNamespace

import pytest

from bottles.backend.managers.backup import BackupManager
from bottles.backend.models.config import BottleConfig, BottleParams
from bottles.backend.utils import lsfgvk
from bottles.backend.utils.lsfgvk import (
    get_lsfg_vk_dll_path,
    remove_lsfg_vk_dll,
    store_lsfg_vk_dll,
)
from bottles.backend.wine.winecommand import WineEnv, apply_lsfg_vk_preferences


def _apply(params, bottle_path, version=1):
    env = WineEnv(clean=True)
    apply_lsfg_vk_preferences(env, params, str(bottle_path), version)
    return env.get()["envs"]


def _create_dll(bottle_path, filename="lsfg-vk.dll", contents=b"MZ"):
    dll_dir = bottle_path / "lsfg-vk"
    dll_dir.mkdir(parents=True, exist_ok=True)
    dll = dll_dir / filename
    dll.write_bytes(contents)
    return str(dll)


def test_disabled_lsfg_vk_preserves_external_layer_configuration(tmp_path):
    env = _apply(BottleParams(), tmp_path)

    assert env == {}


def test_lsfg_vk_requires_an_available_layer(tmp_path):
    _create_dll(tmp_path)
    params = BottleParams(lsfg_vk=True)

    env = _apply(params, tmp_path, version=0)

    assert env == {
        "DISABLE_LSFG": "1",
        "DISABLE_LSFGVK": "1",
    }


def test_lsfg_vk_requires_a_readable_dll(tmp_path):
    env = _apply(BottleParams(lsfg_vk=True), tmp_path)

    assert env == {
        "DISABLE_LSFG": "1",
        "DISABLE_LSFGVK": "1",
    }


def test_lsfg_vk_rejects_invalid_frame_settings(tmp_path):
    _create_dll(tmp_path)
    params = BottleParams(
        lsfg_vk=True,
        lsfg_vk_multiplier=1,
        lsfg_vk_flow_scale=2,
    )

    env = _apply(params, tmp_path)

    assert env == {
        "DISABLE_LSFG": "1",
        "DISABLE_LSFGVK": "1",
    }


def test_lsfg_vk_sets_stable_environment(tmp_path):
    dll = _create_dll(tmp_path)
    params = BottleParams(
        lsfg_vk=True,
        lsfg_vk_multiplier=3,
        lsfg_vk_flow_scale=0.7,
        lsfg_vk_performance_mode=True,
    )

    env = _apply(params, tmp_path, version=1)

    assert env == {
        "DISABLE_LSFGVK": "1",
        "LSFG_LEGACY": "1",
        "LSFG_DLL_PATH": dll,
        "LSFG_MULTIPLIER": "3",
        "LSFG_FLOW_SCALE": "0.7",
        "LSFG_PERFORMANCE_MODE": "1",
    }


def test_lsfg_vk_sets_version_two_environment(tmp_path):
    dll = _create_dll(tmp_path)
    params = BottleParams(
        lsfg_vk=True,
        lsfg_vk_multiplier=3,
        lsfg_vk_flow_scale=0.7,
        lsfg_vk_performance_mode=True,
    )

    env = _apply(params, tmp_path, version=2)

    assert env == {
        "DISABLE_LSFG": "1",
        "LSFGVK_ENV": "1",
        "LSFGVK_DLL_PATH": dll,
        "LSFGVK_MULTIPLIER": "3",
        "LSFGVK_FLOW_SCALE": "0.7",
        "LSFGVK_PERFORMANCE_MODE": "1",
    }


def test_lsfg_vk_settings_round_trip_through_bottle_config(tmp_path):
    config_path = tmp_path / "bottle.yml"
    config = BottleConfig()
    config.Parameters.lsfg_vk = True
    config.Parameters.lsfg_vk_multiplier = 4
    config.Parameters.lsfg_vk_flow_scale = 0.65
    config.Parameters.lsfg_vk_performance_mode = True

    assert config.dump(str(config_path)).status is True
    loaded = BottleConfig.load(str(config_path))

    assert loaded.status is True
    assert loaded.data.Parameters.lsfg_vk is True
    assert loaded.data.Parameters.lsfg_vk_multiplier == 4
    assert loaded.data.Parameters.lsfg_vk_flow_scale == 0.65
    assert loaded.data.Parameters.lsfg_vk_performance_mode is True
    assert "lsfg_vk_dll" not in config_path.read_text()


def test_lsfg_vk_dll_is_excluded_from_full_backups():
    directory = SimpleNamespace(name="Bottle/lsfg-vk")
    dll = SimpleNamespace(name="Bottle/lsfg-vk/lsfg-vk.dll")
    legacy_dll = SimpleNamespace(name="Bottle/lsfg-vk/Lossless.dll")
    regular = SimpleNamespace(name="Bottle/drive_c/game.exe")

    assert BackupManager.exclude_filter(directory) is None
    assert BackupManager.exclude_filter(dll) is None
    assert BackupManager.exclude_filter(legacy_dll) is None
    assert BackupManager.exclude_filter(regular) is regular


def test_get_lsfg_vk_dll_path_uses_lsfg_vk_filename(tmp_path):
    assert get_lsfg_vk_dll_path(str(tmp_path)) == str(
        tmp_path / "lsfg-vk" / "lsfg-vk.dll"
    )


@pytest.mark.parametrize(
    "source_name",
    [
        "lsfg-vk.dll",
        "LSFG-VK.DLL",
        "Lsfg-Vk.Dll",
        "Lossless.dll",
        "LOSSLESS.DLL",
    ],
)
def test_store_lsfg_vk_dll_accepts_current_and_legacy_filenames(tmp_path, source_name):
    source_dir = tmp_path / "Steam" / "Lossless Scaling"
    source_dir.mkdir(parents=True)
    source = source_dir / source_name
    source.write_bytes(b"MZpayload")
    bottle = tmp_path / "Bottle"

    target = store_lsfg_vk_dll(str(source), str(bottle))

    expected = bottle / "lsfg-vk" / "lsfg-vk.dll"
    assert target == str(expected)
    assert expected.read_bytes() == b"MZpayload"
    assert not list(expected.parent.glob(".*.dll"))


def test_store_lsfg_vk_dll_replaces_existing_and_cleans_legacy_copy(tmp_path):
    source_dir = tmp_path / "Steam" / "Lossless Scaling"
    source_dir.mkdir(parents=True)
    source = source_dir / "lsfg-vk.dll"
    source.write_bytes(b"MZnew payload")
    bottle = tmp_path / "Bottle"
    legacy = bottle / "lsfg-vk" / "Lossless.dll"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"MZlegacy payload")

    target = store_lsfg_vk_dll(str(source), str(bottle))

    expected = bottle / "lsfg-vk" / "lsfg-vk.dll"
    assert target == str(expected)
    assert expected.read_bytes() == b"MZnew payload"
    assert not legacy.exists()


def test_store_lsfg_vk_dll_migrates_in_place_from_legacy_bottle_copy(tmp_path):
    bottle = tmp_path / "Bottle"
    legacy = bottle / "lsfg-vk" / "Lossless.dll"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"MZlegacy payload")

    target = store_lsfg_vk_dll(str(legacy), str(bottle))

    expected = bottle / "lsfg-vk" / "lsfg-vk.dll"
    assert target == str(expected)
    assert expected.read_bytes() == b"MZlegacy payload"
    assert not legacy.exists()


def test_store_lsfg_vk_dll_preserves_symlinked_legacy_target(tmp_path):
    bottle = tmp_path / "Bottle"
    dll_dir = bottle / "lsfg-vk"
    dll_dir.mkdir(parents=True)
    legacy = dll_dir / "Lossless.dll"
    legacy.write_bytes(b"MZlegacy payload")
    target = dll_dir / "lsfg-vk.dll"
    target.symlink_to(legacy.name)

    returned = store_lsfg_vk_dll(str(target), str(bottle))

    assert returned == str(target)
    assert target.read_bytes() == b"MZlegacy payload"
    assert legacy.exists()


@pytest.mark.parametrize(
    ("name", "contents"),
    [
        ("Other.dll", b"MZpayload"),
        ("d3d11.dll", b"MZpayload"),
        ("LosslessScaling.dll", b"MZpayload"),
        ("lsfg-vk.dll.bak", b"MZpayload"),
        ("lsfg-vk.dll", b"not a PE file"),
        ("Lossless.dll", b"not a PE file"),
    ],
)
def test_store_lsfg_vk_dll_rejects_invalid_files(tmp_path, name, contents):
    source = tmp_path / name
    source.write_bytes(contents)
    bottle = tmp_path / "Bottle"

    with pytest.raises(ValueError):
        store_lsfg_vk_dll(str(source), str(bottle))

    assert not (bottle / "lsfg-vk").exists()


def test_remove_lsfg_vk_dll_removes_current_and_legacy_files(tmp_path):
    bottle = tmp_path / "Bottle"
    _create_dll(bottle, "lsfg-vk.dll", b"MZcurrent")
    _create_dll(bottle, "Lossless.dll", b"MZlegacy")

    remove_lsfg_vk_dll(str(bottle))

    assert not (bottle / "lsfg-vk").exists()


def test_remove_lsfg_vk_dll_removes_legacy_only_file(tmp_path):
    bottle = tmp_path / "Bottle"
    _create_dll(bottle, "Lossless.dll", b"MZlegacy")

    remove_lsfg_vk_dll(str(bottle))

    assert not (bottle / "lsfg-vk").exists()


def test_find_lsfg_vk_dll_path_reads_current_then_legacy_without_mutating(
    tmp_path,
):
    bottle = tmp_path / "Bottle"
    assert lsfgvk.find_lsfg_vk_dll_path(str(bottle)) == ""

    legacy = _create_dll(bottle, "Lossless.dll", b"MZlegacy")
    assert lsfgvk.find_lsfg_vk_dll_path(str(bottle)) == legacy
    assert (bottle / "lsfg-vk" / "Lossless.dll").exists()
    assert not (bottle / "lsfg-vk" / "lsfg-vk.dll").exists()

    current = _create_dll(bottle, "lsfg-vk.dll", b"MZcurrent")
    assert lsfgvk.find_lsfg_vk_dll_path(str(bottle)) == current


def test_lsfg_vk_v2_migrates_legacy_lossless_dll_on_launch(tmp_path):
    _create_dll(tmp_path, "Lossless.dll", b"MZlegacy")
    params = BottleParams(
        lsfg_vk=True,
        lsfg_vk_multiplier=3,
        lsfg_vk_flow_scale=0.7,
        lsfg_vk_performance_mode=True,
    )

    env = _apply(params, tmp_path, version=2)

    expected = tmp_path / "lsfg-vk" / "lsfg-vk.dll"
    assert expected.is_file()
    assert expected.read_bytes() == b"MZlegacy"
    assert not (tmp_path / "lsfg-vk" / "Lossless.dll").exists()
    assert env == {
        "DISABLE_LSFG": "1",
        "LSFGVK_ENV": "1",
        "LSFGVK_DLL_PATH": str(expected),
        "LSFGVK_MULTIPLIER": "3",
        "LSFGVK_FLOW_SCALE": "0.7",
        "LSFGVK_PERFORMANCE_MODE": "1",
    }


def test_lsfg_vk_v1_migrates_legacy_lossless_dll_on_launch(tmp_path):
    _create_dll(tmp_path, "Lossless.dll", b"MZlegacy")
    params = BottleParams(lsfg_vk=True)

    env = _apply(params, tmp_path, version=1)

    expected = tmp_path / "lsfg-vk" / "lsfg-vk.dll"
    assert expected.is_file()
    assert not (tmp_path / "lsfg-vk" / "Lossless.dll").exists()
    assert env["LSFG_DLL_PATH"] == str(expected)


def test_lsfg_vk_unavailable_layer_does_not_migrate_legacy_dll(tmp_path):
    _create_dll(tmp_path, "Lossless.dll", b"MZlegacy")
    params = BottleParams(lsfg_vk=True)

    env = _apply(params, tmp_path, version=0)

    assert (tmp_path / "lsfg-vk" / "Lossless.dll").exists()
    assert not (tmp_path / "lsfg-vk" / "lsfg-vk.dll").exists()
    assert env == {
        "DISABLE_LSFG": "1",
        "DISABLE_LSFGVK": "1",
    }


def test_resolve_lsfg_vk_dll_path_falls_back_when_migration_fails(
    tmp_path, monkeypatch
):
    legacy = _create_dll(tmp_path, "Lossless.dll", b"MZlegacy")
    monkeypatch.setattr(
        lsfgvk.os,
        "replace",
        lambda *_args: (_ for _ in ()).throw(OSError("read-only")),
    )

    assert lsfgvk.resolve_lsfg_vk_dll_path(str(tmp_path)) == legacy
