"""Core Manager tests"""

import contextlib
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from bottles.backend.managers import manager as manager_module
from bottles.backend.managers import steam as steam_module
from bottles.backend.managers.data import DataManager, UserDataKeys
from bottles.backend.managers.manager import Manager
from bottles.backend.managers.steam import SteamManager
from bottles.backend.models.config import BottleConfig
from bottles.backend.models.result import Result
from bottles.backend.utils.connection import ConnectionUtils
from bottles.backend.utils.gsettings_stub import GSettingsStub
from bottles.backend.utils.manager import ManagerUtils


@pytest.fixture(autouse=True)
def reset_manager_singleton():
    existing = Manager._instances.pop(Manager, None)
    if existing and getattr(existing, "playtime_tracker", None):
        with contextlib.suppress(Exception):
            existing.playtime_tracker.shutdown()

    yield

    existing = Manager._instances.pop(Manager, None)
    if existing and getattr(existing, "playtime_tracker", None):
        with contextlib.suppress(Exception):
            existing.playtime_tracker.shutdown()


def test_manager_is_singleton():
    assert Manager(is_cli=True) is Manager(
        is_cli=True
    ), "Manager should be singleton object"
    assert Manager(is_cli=True) is Manager(
        g_settings=GSettingsStub(), is_cli=True
    ), "Manager should be singleton even with different argument"


def test_manager_default_gsettings_stub():
    assert Manager().settings.get_boolean("anything") is False


def test_delete_sandboxed_bottle_does_not_restart_wine(
    mocker, monkeypatch, tmp_path
):
    bottles_path = tmp_path / "bottles"
    bottle_path = bottles_path / "Sandboxed"
    bottle_path.mkdir(parents=True)
    config = BottleConfig(
        Name="Sandboxed",
        Path="Sandboxed",
        Runner="soda-11.0-5",
        Environment="Gaming",
    )
    config.Parameters.sandbox = True

    monkeypatch.setattr(manager_module.Paths, "bottles", str(bottles_path))
    monkeypatch.setattr(
        manager_module.Paths, "applications", str(tmp_path / "applications")
    )
    wineboot = mocker.patch.object(manager_module, "WineBoot")
    wineserver = mocker.patch.object(manager_module, "WineServer").return_value
    library = mocker.patch.object(manager_module, "LibraryManager").return_value
    signal_send = mocker.patch.object(manager_module.SignalManager, "send")
    manager = object.__new__(Manager)
    manager.check_bottles = mocker.Mock()

    assert manager.delete_bottle(config) is True
    assert not bottle_path.exists()
    wineboot.assert_not_called()
    wineserver.force_kill.assert_called_once_with()
    wineserver.wait.assert_not_called()
    library.remove_bottle_entries.assert_called_once_with("Sandboxed")
    manager.check_bottles.assert_called_once_with(silent=True)
    signal_send.assert_not_called()


def test_check_runners_discovers_external_steam_proton(tmp_path, monkeypatch):
    runners = tmp_path / "runners"
    (runners / "soda-11.0").mkdir(parents=True)
    external = (
        tmp_path
        / ".local"
        / "share"
        / "Steam"
        / "compatibilitytools.d"
        / "GE-Proton10-4"
    )
    external.mkdir(parents=True)
    (external / "toolmanifest.vdf").write_text(
        '"manifest"\n{\n'
        '    "commandline" "/proton run"\n'
        '    "compatmanager_layer_name" "proton"\n'
        "}\n"
    )
    monkeypatch.setattr(manager_module.Paths, "runners", str(runners))
    monkeypatch.setattr(manager_module.shutil, "which", lambda _command: None)
    monkeypatch.setattr(ManagerUtils, "external_runner_paths", {})
    monkeypatch.setattr(steam_module, "STEAM_COMPATIBILITY_TOOL_PATHS", ())
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    manager = object.__new__(Manager)
    manager.steam_manager = SteamManager(check_only=True)

    assert manager.check_runners(install_latest=False)
    assert "GE-Proton10-4" in manager.runners_available
    assert manager.external_runners == {"GE-Proton10-4"}
    assert ManagerUtils.get_runner_path("GE-Proton10-4") == str(external)


def test_managed_runner_takes_precedence_over_steam_copy(tmp_path, monkeypatch):
    runners = tmp_path / "runners"
    managed = runners / "GE-Proton10-4"
    managed.mkdir(parents=True)
    external = tmp_path / "Steam" / "compatibilitytools.d" / "GE-Proton10-4"
    external.mkdir(parents=True)
    monkeypatch.setattr(manager_module.Paths, "runners", str(runners))
    monkeypatch.setattr(manager_module.shutil, "which", lambda _command: None)
    monkeypatch.setattr(ManagerUtils, "external_runner_paths", {})
    manager = object.__new__(Manager)
    manager.steam_manager = SimpleNamespace(
        list_compatibility_tools=lambda: {"GE-Proton10-4": str(external)}
    )

    assert manager.check_runners(install_latest=False)
    assert manager.external_runners == set()
    assert ManagerUtils.get_runner_path("GE-Proton10-4") == str(managed)


def test_managed_proton_runner_satisfies_runner_setup_check():
    manager = object.__new__(Manager)
    manager.runners_available = ["GE-Proton10-4", "sys-wine-11.0"]

    assert manager.get_managed_wine_runners() == ["GE-Proton10-4"]


def test_manager_cli_checks_connection_when_online(mocker):
    check_connection = mocker.patch.object(
        ConnectionUtils,
        "check_connection",
        autospec=True,
        return_value=True,
    )

    Manager(is_cli=True)
    check_connection.assert_called_once()


def test_manager_forced_offline_setting_skips_connection_check(mocker):
    class ForcedOfflineSettings(GSettingsStub):
        @staticmethod
        def get_boolean(key: str) -> bool:
            if key == "force-offline":
                return True
            return GSettingsStub.get_boolean(key)

    class EmptyChecksResult:
        data = {}

    check_connection = mocker.patch.object(
        ConnectionUtils,
        "check_connection",
        autospec=True,
        return_value=True,
    )
    checks = mocker.patch.object(
        Manager,
        "checks",
        autospec=True,
        return_value=EmptyChecksResult(),
    )

    manager = Manager(g_settings=ForcedOfflineSettings(), is_cli=False)

    assert manager.utils_conn.force_offline is True
    check_connection.assert_not_called()
    checks.assert_called_once()


def test_check_runners_ignores_failed_system_wine(mocker):
    run = mocker.patch.object(manager_module.subprocess, "run")
    run.return_value.returncode = 126
    run.return_value.stdout = b""
    mocker.patch.object(manager_module.shutil, "which", return_value="/app/bin/wine")
    mocker.patch.object(manager_module, "glob", return_value=[])
    manager = object.__new__(Manager)
    manager.steam_manager = SimpleNamespace(list_compatibility_tools=lambda: {})

    assert manager.check_runners(install_latest=False) is True
    assert manager.runners_available == []


def test_check_runners_ignores_unexecutable_system_wine(mocker):
    mocker.patch.object(
        manager_module.subprocess,
        "run",
        side_effect=OSError(8, "Exec format error"),
    )
    mocker.patch.object(manager_module.shutil, "which", return_value="/app/bin/wine")
    mocker.patch.object(manager_module, "glob", return_value=[])
    manager = object.__new__(Manager)
    manager.steam_manager = SimpleNamespace(list_compatibility_tools=lambda: {})

    assert manager.check_runners(install_latest=False) is True
    assert manager.runners_available == []


def test_check_runners_adds_usable_system_wine(mocker):
    run = mocker.patch.object(manager_module.subprocess, "run")
    run.return_value.returncode = 0
    run.return_value.stdout = b"wine-11.0\n"
    mocker.patch.object(manager_module.shutil, "which", return_value="/app/bin/wine")
    mocker.patch.object(manager_module, "glob", return_value=[])
    manager = object.__new__(Manager)
    manager.steam_manager = SimpleNamespace(list_compatibility_tools=lambda: {})

    assert manager.check_runners(install_latest=False) is True
    assert manager.runners_available == ["sys-wine-11.0"]
    run.assert_called_once_with(
        ["/app/bin/wine", "--version"],
        stdout=manager_module.subprocess.PIPE,
        stderr=manager_module.subprocess.PIPE,
    )


def test_manager_rejects_file_as_custom_bottles_path(monkeypatch, tmp_path):
    custom_path = tmp_path / "custom-path"
    custom_path.write_text("")
    default_path = tmp_path / "bottles"

    for name in (
        "runners",
        "runtimes",
        "winebridge",
        "d7vk",
        "dxvk",
        "vkd3d",
        "nvapi",
        "templates",
        "temp",
        "latencyflex",
    ):
        monkeypatch.setattr(manager_module.Paths, name, str(tmp_path / name))
    monkeypatch.setattr(manager_module.Paths, "bottles", str(default_path))
    monkeypatch.setattr(
        DataManager,
        "get",
        lambda _self, key, default=None: (
            str(custom_path) if key == UserDataKeys.CustomBottlesPath else default
        ),
    )

    manager = Manager(check_connection=False, is_cli=True)
    manager.check_app_dirs()

    assert manager_module.Paths.bottles == str(default_path)
    assert default_path.is_dir()


@pytest.mark.parametrize(
    ("environment", "runners", "expected"),
    [
        ("Gaming", ["soda-11.0-1", "sys-wine-11.0"], "sys-wine-11.0"),
        ("Gaming", ["soda-11.0-1"], "sys-wine-10.20"),
        (
            "Gaming",
            ["soda-11.0-1", "sys-wine-11.0", "sys-wine-current"],
            "sys-wine-10.20",
        ),
        ("Steam", ["soda-11.0-1", "sys-wine-11.0"], "sys-wine-10.20"),
    ],
)
def test_check_bottles_updates_versioned_system_runner(
    mocker, monkeypatch, tmp_path, environment, runners, expected
):
    bottles_path = tmp_path / "bottles"
    bottle_path = bottles_path / "Test"
    bottle_path.mkdir(parents=True)
    config_path = bottle_path / "bottle.yml"
    BottleConfig(
        Name="Test",
        Path="Test",
        Runner="sys-wine-10.20",
        Environment=environment,
        session_arguments="--from-desktop",
        run_in_terminal=True,
    ).dump(str(config_path))

    manager = object.__new__(Manager)
    manager.runners_available = runners
    manager.settings = GSettingsStub()
    manager.is_cli = True
    manager.steam_manager = mocker.Mock(is_steam_supported=False)
    wineboot = mocker.patch.object(manager_module, "WineBoot")
    wineserver = mocker.patch.object(manager_module, "WineServer")
    apply_rules = mocker.patch.object(manager_module.RegistryRuleManager, "apply_rules")
    monkeypatch.setattr(manager_module.Paths, "bottles", str(bottles_path))

    manager.check_bottles(silent=True)

    assert manager.local_bottles["Test"].Runner == expected
    assert manager.local_bottles["Test"].session_arguments == ""
    assert manager.local_bottles["Test"].run_in_terminal is False
    persisted = BottleConfig.load(str(config_path)).data
    assert persisted.Runner == expected
    assert persisted.session_arguments == "--from-desktop"
    assert persisted.run_in_terminal is True
    wineboot.assert_not_called()
    wineserver.assert_not_called()
    apply_rules.assert_not_called()


@pytest.mark.parametrize("external_drive", (True, False))
def test_loaded_prefix_keeps_user_files_after_account_change(monkeypatch, tmp_path, external_drive):
    bottles = tmp_path / "bottles"
    prefix = bottles / "Portable"
    prefix.mkdir(parents=True)
    drive = tmp_path / "external-drive" if external_drive else prefix / "drive_c"
    profile = drive / "users/source-user"
    profile.mkdir(parents=True)
    if external_drive:
        (prefix / "drive_c").symlink_to(drive)
    (profile / "document.txt").write_text("existing document")
    BottleConfig(Name="Portable", Path="Portable", Runner="runner").dump(
        str(prefix / "bottle.yml")
    )
    manager = object.__new__(Manager)
    manager.runners_available = ["runner"]
    manager.settings = GSettingsStub()
    manager.is_cli = True
    monkeypatch.setattr(manager_module.Paths, "bottles", str(bottles))
    monkeypatch.setenv("USER", "destination-user")

    manager.check_bottles(silent=True)

    users = prefix / "drive_c/users"
    if external_drive:
        assert not (users / "destination-user").exists()
        assert not (users / "steamuser").exists()
    else:
        assert (users / "destination-user").is_symlink()
        assert (users / "destination-user/document.txt").read_text() == "existing document"
        assert (users / "steamuser/document.txt").read_text() == "existing document"
    assert profile.is_dir() and not profile.is_symlink()


def test_full_backup_import_preserves_files_for_another_account(monkeypatch, tmp_path):
    from bottles.backend.managers import backup
    from bottles.backend.managers.backup import BackupManager

    source = tmp_path / "source"
    prefix = source / "Portable"
    profile = prefix / "drive_c/users/source-user"
    profile.mkdir(parents=True)
    (profile / "document.txt").write_text("existing document")
    config = BottleConfig(Name="Portable", Path="Portable", Runner="runner", Notes="Keep these installation notes.")
    config.dump(str(prefix / "bottle.yml"))
    archive = tmp_path / "portable.tar.gz"
    monkeypatch.setattr(manager_module.Paths, "bottles", str(source))
    assert BackupManager.export_backup(config, "full", str(archive)).ok

    destination = tmp_path / "destination"
    destination.mkdir()
    manager = object.__new__(Manager)
    manager.runners_available = ["runner"]
    manager.settings = GSettingsStub()
    manager.is_cli = True
    monkeypatch.setattr(backup, "Manager", lambda: manager)
    monkeypatch.setattr(manager_module.Paths, "bottles", str(destination))
    monkeypatch.setenv("USER", "destination-user")

    assert BackupManager.import_backup("full", str(archive)).ok

    users = destination / "Portable/drive_c/users"
    assert (users / "destination-user/document.txt").read_text() == "existing document"
    assert (users / "source-user/document.txt").read_text() == "existing document"
    assert not (profile.parent / "destination-user").exists()
    restored = BottleConfig.load(str(destination / "Portable/bottle.yml"))
    assert restored.ok
    assert restored.data.Notes == config.Notes


def test_get_programs_preserves_per_program_runtime_options(monkeypatch):
    class Settings:
        @staticmethod
        def get_boolean(_key):
            return False

    class WindowsPath:
        @staticmethod
        def is_windows(_path):
            return False

    class WindowsSteam:
        is_steam_supported = False

    manager = object.__new__(Manager)
    manager._programs_cache = {}
    manager.settings = Settings()
    config = BottleConfig(
        Name="Test",
        External_Programs={
            "program-id": {
                "id": "program-id",
                "name": "Example",
                "executable": "example.exe",
                "path": "/games/example.exe",
                "environment": {"DXVK_HUD": "fps"},
                "arguments": "--safe-mode",
                "arguments_enabled": False,
                "d7vk": False,
                "discrete_gpu": True,
                "fsr": True,
                "gamemode": True,
                "latencyflex": False,
                "sync": "esync",
                "hide_console": True,
                "file_extensions": [".txt", ".json"],
                "automatic_backup": {
                    "enabled": True,
                    "destination": "/backups",
                    "paths": ["%BOTTLE_PATH%/save.dat"],
                    "keep": 3,
                },
            }
        },
    )

    monkeypatch.setattr(manager_module, "glob", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(manager_module, "WinePath", lambda _config: WindowsPath())
    monkeypatch.setattr(
        manager_module.ManagerUtils, "get_bottle_path", lambda _config: "/bottle"
    )
    monkeypatch.setattr(
        manager_module, "SteamManager", lambda *_args, **_kwargs: WindowsSteam()
    )

    program = Manager.get_programs(manager, config)[0]

    assert program["environment"] == {"DXVK_HUD": "fps"}
    assert program["arguments"] == "--safe-mode"
    assert program["arguments_enabled"] is False
    assert program["d7vk"] is False
    assert program["discrete_gpu"] is True
    assert program["fsr"] is True
    assert program["gamemode"] is True
    assert program["latencyflex"] is False
    assert program["sync"] == "esync"
    assert program["hide_console"] is True
    assert program["file_extensions"] == [".txt", ".json"]
    assert program["automatic_backup"] == {
        "enabled": True,
        "destination": "/backups",
        "paths": ["%BOTTLE_PATH%/save.dat"],
        "keep": 3,
    }


@pytest.mark.parametrize(
    ("arguments_enabled", "expected_names"),
    [
        (True, ["Renamed Game"]),
        (False, ["Renamed Game", "Original Folder Name"]),
    ],
)
def test_get_programs_deduplicates_renamed_epic_game(
    monkeypatch, arguments_enabled, expected_names
):
    class Settings:
        @staticmethod
        def get_boolean(key):
            return key == "epic-games"

    class WindowsPath:
        @staticmethod
        def is_windows(_path):
            return True

    class WindowsSteam:
        is_steam_supported = False

    path = (
        "C:\\Program Files (x86)\\Epic Games\\Launcher\\Portal\\Binaries\\Win32\\"
        "EpicGamesLauncher.exe"
    )
    arguments = "-opengl -com.epicgames.launcher://apps/game?action=launch"
    manager = object.__new__(Manager)
    manager._programs_cache = {}
    manager.settings = Settings()
    config = BottleConfig(
        Name="Test",
        External_Programs={
            "game-id": {
                "id": "game-id",
                "name": "Renamed Game",
                "executable": "EpicGamesLauncher.exe",
                "path": path,
                "folder": "C:\\Program Files (x86)\\Epic Games\\Launcher",
                "arguments": arguments,
                "arguments_enabled": arguments_enabled,
            }
        },
    )
    discovered = {
        "id": "discovered-id",
        "name": "Original Folder Name",
        "executable": "EpicGamesLauncher.exe",
        "path": path,
        "folder": "C:\\Program Files (x86)\\Epic Games\\Launcher",
        "arguments": arguments,
    }

    monkeypatch.setattr(manager_module, "glob", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(manager_module, "WinePath", lambda _config: WindowsPath())
    monkeypatch.setattr(
        manager_module.ManagerUtils, "get_bottle_path", lambda _config: "/bottle"
    )
    monkeypatch.setattr(
        manager_module.ManagerUtils,
        "get_exe_parent_dir",
        lambda *_args: "C:\\Program Files (x86)\\Epic Games\\Launcher",
    )
    monkeypatch.setattr(
        manager_module, "SteamManager", lambda *_args, **_kwargs: WindowsSteam()
    )
    monkeypatch.setattr(
        manager_module.EpicGamesStoreManager,
        "is_epic_supported",
        lambda _config: True,
    )
    monkeypatch.setattr(
        manager_module.EpicGamesStoreManager,
        "get_installed_games",
        lambda _config: [discovered],
    )

    programs = Manager.get_programs(manager, config)

    assert [program["name"] for program in programs] == expected_names


def test_create_bottle_checks_every_essential_component_before_retry():
    manager = object.__new__(Manager)
    manager.runners_available = []
    manager.dxvk_available = []
    manager.vkd3d_available = []
    manager.nvapi_available = ["nvapi"]
    manager.latencyflex_available = ["latencyflex"]
    calls = []

    def make_available(name, values):
        def check():
            calls.append(name)
            values.append(name)
            return True

        return check

    manager.check_runners = make_available("runner", manager.runners_available)
    manager.check_dxvk = make_available("dxvk", manager.dxvk_available)
    manager.check_vkd3d = make_available("vkd3d", manager.vkd3d_available)
    manager.organize_components = lambda: None
    cancelled = Event()
    cancelled.set()

    result = manager.create_bottle(
        name="Test",
        environment="application",
        cancel_event=cancelled,
    )

    assert not result.ok
    assert calls == ["runner", "dxvk", "vkd3d"]


@pytest.mark.parametrize("available", [False, True])
@pytest.mark.parametrize("existing_config", [False, True])
def test_gaming_creation_detects_sync_without_overwriting_saved_settings(
    monkeypatch, mocker, tmp_path, available, existing_config
):
    manager = object.__new__(Manager)
    for name in ("runners", "dxvk", "vkd3d", "nvapi", "latencyflex"):
        setattr(manager, f"{name}_available", ["fixture"])
    manager.d7vk_available = []
    manager.supported_dependencies = {}
    manager.settings = GSettingsStub()
    cancelled = Event()
    manager.install_dll_component = lambda *_args, **_kwargs: cancelled.set()
    monkeypatch.setattr(manager_module.Paths, "bottles", str(tmp_path))
    monkeypatch.setattr(manager_module.FileUtils, "chattr_f", lambda _path: None)
    monkeypatch.setattr(manager_module.FileUtils, "wait_for_files", lambda *_a, **_k: True)
    monkeypatch.setattr(manager_module.WineUtils, "ensure_user_profile_alias", lambda _p: True)
    monkeypatch.setattr(manager_module.WineUtils, "unlink_user_profile_links", lambda _p: True)
    monkeypatch.setattr(manager_module.TemplateManager, "get_env_template", lambda _e: None)
    mocker.patch.object(manager_module, "Reg")
    mocker.patch.object(manager_module, "RegKeys")
    boot = mocker.patch.object(manager_module, "WineBoot").return_value
    boot.init.return_value = manager_module.Result(True)
    server = mocker.patch.object(manager_module, "WineServer").return_value
    server.is_alive.return_value = False
    monkeypatch.setattr(
        manager_module.WineCommand, "get_runner_info",
        lambda _config: ("/runner/bin/wine", ""),
    )
    check = mocker.patch.object(manager_module, "is_ntsync_available", return_value=available)
    config = BottleConfig() if existing_config else None
    if config is not None:
        config.Parameters.sync = "esync"
        config.Parameters.dxvk = config.Parameters.vkd3d = True

    result = manager.create_bottle(
        name="Gaming", environment="gaming", runner="fixture",
        cancel_event=cancelled, configuration=config,
    )

    assert not result.ok
    expected = "esync" if existing_config else ("ntsync" if available else "fsync")
    assert result.data["config"].Parameters.sync == expected
    assert manager_module.Samples.environments["gaming"]["Parameters"]["sync"] == "ntsync"
    if existing_config:
        check.assert_not_called()
        assert config.Parameters.sync == "esync"
    else:
        check.assert_called_once_with("/runner/bin/wine")


def test_create_bottle_rejects_win32_for_wow64_only_runner(tmp_path, monkeypatch):
    runner = tmp_path / "runner"
    ntdll = runner / "lib/wine/x86_64-unix/ntdll.so"
    ntdll.parent.mkdir(parents=True)
    ntdll.touch()
    monkeypatch.setattr(ManagerUtils, "get_runner_path", lambda *_args: str(runner))
    manager = object.__new__(Manager)
    manager.runners_available = ["runner"]
    manager.dxvk_available = ["dxvk"]
    manager.vkd3d_available = ["vkd3d"]
    manager.nvapi_available = ["nvapi"]
    manager.latencyflex_available = ["latencyflex"]
    manager.d7vk_available = []
    messages = []

    result = manager.create_bottle(
        name="Test", environment="application", runner="runner",
        arch="win32", path=str(tmp_path), fn_logger=messages.append,
    )

    assert not result.ok
    assert "32-bit prefix" in result.message
    assert result.message in messages
    assert not (tmp_path / "Test").exists()


class ComponentUpdateSettings:
    def __init__(self, show_updates=True, release_candidate=False):
        self.show_updates = show_updates
        self.release_candidate = release_candidate

    def get_boolean(self, key: str) -> bool:
        return {
            "show-component-updates": self.show_updates,
            "release-candidate": self.release_candidate,
        }[key]


def test_component_updates_can_be_disabled_globally(mocker):
    manager = object.__new__(Manager)
    manager.settings = ComponentUpdateSettings(show_updates=False)
    manager._Manager__collect_runner_update = mocker.Mock()
    manager._Manager__collect_winebridge_update = mocker.Mock()
    config = BottleConfig()

    assert Manager.get_component_updates(manager, config) == []
    manager._Manager__collect_runner_update.assert_not_called()
    manager._Manager__collect_winebridge_update.assert_not_called()


def test_component_update_checks_are_enabled_by_default():
    manager = object.__new__(Manager)
    manager.settings = ComponentUpdateSettings()
    manager.supported_wine_runners = {"soda-11.0-1": {}}
    manager.supported_proton_runners = {}
    config = BottleConfig(Runner="soda-10.0-1")

    assert Manager.get_component_updates(manager, config) == [
        {
            "id": "runner",
            "title": "Runner",
            "current": "soda-10.0-1",
            "latest": "soda-11.0-1",
            "component_type": "runner",
        }
    ]


def test_custom_runner_is_not_compared_with_an_unrelated_family():
    manager = object.__new__(Manager)
    manager.settings = GSettingsStub()
    manager.supported_wine_runners = {"wine-ge-proton8-27-lol": {}}
    manager.supported_proton_runners = {}

    assert manager._Manager__latest_runner_for("wine-10.19-staging-tkg-amd64") == (
        None,
        "",
    )


def _make_update_manager(release_candidate: bool) -> Manager:
    manager = object.__new__(Manager)
    manager.settings = ComponentUpdateSettings(release_candidate=release_candidate)
    manager.supported_wine_runners = {}
    manager.supported_proton_runners = {}
    manager.supported_d7vk = {}
    manager.supported_dxvk = {}
    manager.supported_vkd3d = {}
    manager.supported_nvapi = {}
    manager.supported_latencyflex = {}
    manager.supported_winebridge = {}
    manager.winebridge_available = []
    return manager


@pytest.mark.parametrize("prerelease_channel", ["rc", "unstable"])
@pytest.mark.parametrize(
    ("release_candidate", "expected"),
    [(False, "dxvk-2.7.1"), (True, "dxvk-3.0-1")],
)
def test_component_updates_respect_release_channel(
    prerelease_channel, release_candidate, expected
):
    manager = _make_update_manager(release_candidate)
    manager.supported_dxvk = {
        "dxvk-3.0-1": {"Channel": prerelease_channel},
        "dxvk-2.7.1": {"Channel": "stable"},
    }
    config = BottleConfig(DXVK="dxvk-2.6.2")
    config.Parameters.dxvk = True

    updates = Manager.get_component_updates(manager, config)

    assert {update["id"]: update["latest"] for update in updates} == {"dxvk": expected}


def test_d7vk_updates_are_reported():
    manager = _make_update_manager(False)
    manager.supported_d7vk = {
        "d7vk-v2.0": {"Channel": "stable"},
        "d7vk-v1.0": {"Channel": "stable"},
    }
    config = BottleConfig(D7VK="d7vk-v1.0")
    config.Parameters.d7vk = True

    updates = Manager.get_component_updates(manager, config)

    assert {update["id"]: update["latest"] for update in updates} == {
        "d7vk": "d7vk-v2.0"
    }


def test_check_d7vk_clears_stale_available_versions():
    manager = object.__new__(Manager)
    manager.d7vk_available = ["d7vk-v1.0"]
    manager._Manager__check_component = lambda *_args: []

    assert Manager.check_d7vk(manager, False)
    assert manager.d7vk_available == []


@pytest.mark.parametrize(
    ("release_candidate", "expected"),
    [(False, "soda-9.0-2"), (True, "soda-10.0-1")],
)
def test_runner_updates_respect_release_channel(release_candidate, expected):
    manager = _make_update_manager(release_candidate)
    manager.supported_wine_runners = {
        "soda-10.0-1": {"Channel": "unstable"},
        "soda-9.0-2": {"Channel": "stable"},
    }
    config = BottleConfig(Runner="soda-9.0-1")

    updates = Manager.get_component_updates(manager, config)

    assert {update["id"]: update["latest"] for update in updates} == {
        "runner": expected
    }


def test_get_programs_can_refresh_cached_results(monkeypatch):
    class Settings:
        @staticmethod
        def get_boolean(_key):
            return False

    class WindowsPath:
        @staticmethod
        def is_windows(_path):
            return False

    class WindowsSteam:
        is_steam_supported = False

    cached = [{"name": "Cached program"}]
    manager = object.__new__(Manager)
    manager._programs_cache = {"/bottle": cached}
    manager.settings = Settings()
    config = BottleConfig(Name="Test")

    monkeypatch.setattr(manager_module, "glob", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(manager_module, "WinePath", lambda _config: WindowsPath())
    monkeypatch.setattr(
        manager_module.ManagerUtils, "get_bottle_path", lambda _config: "/bottle"
    )
    monkeypatch.setattr(
        manager_module, "SteamManager", lambda *_args, **_kwargs: WindowsSteam()
    )

    assert Manager.get_programs(manager, config) is cached
    assert Manager.get_programs(manager, config, force_update=True) == []


@pytest.mark.parametrize("target_available", [True, False])
def test_custom_prefix_without_placeholder_uses_its_current_config(monkeypatch, tmp_path, target_available):
    bottles = tmp_path / "bottles"
    local = bottles / "Imported"
    local.mkdir(parents=True)
    target = tmp_path / "external" / "Imported"
    stale = BottleConfig(Name="Imported", Path=str(target), Custom_Path=True, Runner="old-runner")
    stale.dump(str(local / "bottle.yml"))
    local_before = (local / "bottle.yml").read_bytes()
    if target_available:
        target.mkdir(parents=True)
        current = stale.copy()
        current.Runner = "new-runner"
        current.Environment_Variables = {"KEEP_SETTING": "yes"}
        current.dump(str(target / "bottle.yml"))
        target_before = (target / "bottle.yml").read_bytes()
    manager = object.__new__(Manager)
    manager.runners_available = ["new-runner"]
    manager.settings = GSettingsStub()
    manager.is_cli = True
    monkeypatch.setattr(manager_module.Paths, "bottles", str(bottles))

    manager.check_bottles(silent=True)

    assert (local / "bottle.yml").read_bytes() == local_before
    if target_available:
        config = manager.local_bottles["Imported"]
        assert config.Runner == "new-runner"
        assert config.Environment_Variables == {"KEEP_SETTING": "yes"}
        assert (target / "bottle.yml").read_bytes() == target_before
        manager.check_bottles(silent=True)
        assert manager.local_bottles["Imported"].Runner == "new-runner"
    else:
        assert manager.local_bottles == {}
        assert not target.exists()


def test_prefix_creation_reports_wineboot_failure_before_waiting(monkeypatch, tmp_path):
    from bottles.backend.models.result import Result

    bottles = tmp_path / "bottles"
    bottles.mkdir()
    manager = object.__new__(Manager)
    for attribute in ("runners_available", "dxvk_available", "vkd3d_available", "nvapi_available", "latencyflex_available"):
        setattr(manager, attribute, ["fixture"])
    manager.d7vk_available = []
    monkeypatch.setattr(manager_module.Paths, "bottles", str(bottles))
    monkeypatch.setattr(manager_module.FileUtils, "chattr_f", lambda path: None)
    monkeypatch.setattr(manager_module.WineUtils, "ensure_user_profile_alias", lambda path: True)
    monkeypatch.setattr(manager_module, "WineBoot", lambda config: SimpleNamespace(
        init=lambda: Result(False, message="Command exited with status 23."),
    ))
    def unexpected_wait(*args, **kwargs):
        raise AssertionError("Waited for prefix files after wineboot failed")
    monkeypatch.setattr(manager_module.FileUtils, "wait_for_files", unexpected_wait)
    monkeypatch.setattr(manager_module.logging, "error", lambda *args, **kwargs: None)
    messages = []

    result = manager.create_bottle(
        name="Test", environment="custom", runner="fixture", arch="win64",
        configuration=BottleConfig(), fn_logger=messages.append,
    )

    assert not result.ok
    assert "status 23" in result.message
    assert result.message in messages


@pytest.mark.parametrize("session_id,finished", [(7, True), (-2, True), (-1, False), (0, False)])
def test_finished_signal_cleans_up_in_memory_sessions(mocker, session_id, finished):
    manager = object.__new__(Manager)
    manager._launch_to_session = {"launch": session_id}
    manager.playtime_finish = mocker.Mock()
    manager._get_payload_config = lambda _payload: None
    payload = SimpleNamespace(launch_id="launch", status="success", ended_at=5)

    manager._on_program_finished(manager_module.Result(True, data=payload))

    assert not manager._launch_to_session
    if finished:
        manager.playtime_finish.assert_called_once_with(session_id, status="success", ended_at=5)
    else:
        manager.playtime_finish.assert_not_called()


def test_check_bottles_keeps_duplicate_names(monkeypatch, tmp_path):
    for directory in ("Game", "Game_backup", "Game_old"):
        path = tmp_path / directory
        path.mkdir()
        assert BottleConfig(Name="Game", Path=directory).dump(path / "bottle.yml").ok

    manager = object.__new__(Manager)
    manager.runners_available = []
    manager.settings = GSettingsStub()
    manager.is_cli = True
    monkeypatch.setattr(manager_module.Paths, "bottles", str(tmp_path))

    manager.check_bottles(silent=True)

    assert {config.Path for config in manager.local_bottles.values()} == {
        "Game", "Game_backup", "Game_old"
    }
    assert manager.local_bottles["Game"].Path == "Game_old"


def test_apply_bottle_template_preserves_settings_and_installed_dependencies(mocker):
    manager = object.__new__(Manager)
    manager.supported_dependencies = {
        name: {} for name in manager_module.Samples.environments["application"]["Installed_Dependencies"]
    }
    manager.dependency_manager = mocker.Mock()
    manager.dependency_manager.install.return_value = Result(True)
    manager.update_config = mocker.Mock(return_value=Result(True))
    config = BottleConfig(
        Environment="Custom", Runner="custom-runner", Installed_Dependencies=["mono"]
    )
    settings = config.Parameters.copy()

    assert manager.apply_bottle_template(config, "application").ok

    assert config.Runner == "custom-runner"
    assert config.Parameters == settings
    assert [call.args[1][0] for call in manager.dependency_manager.install.call_args_list] == [
        name for name in manager.supported_dependencies if name != "mono"
    ]
    manager.update_config.assert_called_once_with(config, "Environment", "Application")
