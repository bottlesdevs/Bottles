import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from gi.repository import Gio

from bottles.backend.models.config import BottleConfig

resource_path = Path(os.environ.get("BOTTLES_TEST_RESOURCE", "/app/share/bottles/bottles.gresource"))
if not resource_path.exists():
    pytest.skip(
        "Bottle preferences tests require the Bottles Flatpak runtime",
        allow_module_level=True,
    )
Gio.resources_register(Gio.Resource.load(str(resource_path)))


def _make_view(config):
    return SimpleNamespace(config=config, switch_hdr=Mock())


@pytest.mark.parametrize("success", [False, True])
def test_bottle_notes_are_kept_when_saving_fails(success):
    from gi.repository import Gtk
    from bottles.backend.models.result import Result
    from bottles.frontend.views.bottle_preferences import PreferencesView

    config = BottleConfig(Name="Test")
    text = Gtk.TextView()
    notes = "Installation notes\nDo not discard this text."
    text.get_buffer().set_text(notes)
    button = Gtk.Button()
    manager = SimpleNamespace(update_config=Mock(return_value=Result(success, {"config": config})))
    view = SimpleNamespace(config=config, text_notes=text, btn_save_notes=button, manager=manager, window=SimpleNamespace(show_toast=Mock()))

    PreferencesView._PreferencesView__save_notes(view, button)

    manager.update_config.assert_called_once_with(config, key="Notes", value=notes)
    assert button.get_sensitive() is not success
    buffer = text.get_buffer()
    assert buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True) == notes
    assert view.window.show_toast.called is not success


@pytest.mark.parametrize("nvidia", (True, False))
@pytest.mark.parametrize("enabled", (True, False))
def test_nvapi_remains_manageable_after_gpu_change(monkeypatch, nvidia, enabled):
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    config = BottleConfig()
    config.Parameters.dxvk_nvapi = enabled
    view = SimpleNamespace(config=config, row_nvapi=Mock(), combo_nvapi=Mock())
    monkeypatch.setattr(bottle_preferences.GPUUtils, "is_gpu", lambda *_args: nvidia)

    PreferencesView._PreferencesView__update_nvapi_visibility(view)

    view.row_nvapi.set_visible.assert_called_once_with(nvidia or enabled)
    view.combo_nvapi.set_visible.assert_called_once_with(nvidia or enabled)


def test_flatpak_addons_use_the_current_runtime_branch():
    from bottles.frontend.views.bottle_preferences import FLATPAK_INSTALL_COMMANDS

    assert set(FLATPAK_INSTALL_COMMANDS) == {
        "gamescope",
        "hdr",
        "vkbasalt",
        "lsfg_vk",
        "mangohud",
        "obsvkc",
    }
    assert all("remote-add" not in command for command in FLATPAK_INSTALL_COMMANDS.values())
    assert all(command.endswith("//25.08") for command in FLATPAK_INSTALL_COMMANDS.values())
    assert (
        "org.freedesktop.Platform.VulkanLayer.OBSVkCapture"
        in FLATPAK_INSTALL_COMMANDS["obsvkc"]
    )


def test_active_hdr_remains_available_to_disable_on_x11(monkeypatch):
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    config = BottleConfig()
    config.Parameters.hdr = True
    view = _make_view(config)
    monkeypatch.setattr(
        bottle_preferences.DisplayUtils, "display_server_type", lambda: "x11"
    )

    PreferencesView._PreferencesView__update_hdr_sensitivity(view)

    view.switch_hdr.set_sensitive.assert_called_once_with(True)


def test_hdr_requires_wayland_or_gamescope_when_inactive(monkeypatch):
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    config = BottleConfig()
    view = _make_view(config)
    monkeypatch.setattr(bottle_preferences.VulkanUtils, "check_support", lambda: True)
    monkeypatch.setattr(
        bottle_preferences.DisplayUtils, "display_server_type", lambda: "wayland"
    )
    monkeypatch.setattr(bottle_preferences, "gamescope_available", "gamescope")

    PreferencesView._PreferencesView__update_hdr_sensitivity(view)
    view.switch_hdr.set_sensitive.assert_called_with(False)

    config.Parameters.wayland = True
    PreferencesView._PreferencesView__update_hdr_sensitivity(view)
    view.switch_hdr.set_sensitive.assert_called_with(True)

    config.Parameters.wayland = False
    config.Parameters.gamescope = True
    PreferencesView._PreferencesView__update_hdr_sensitivity(view)
    view.switch_hdr.set_sensitive.assert_called_with(True)


def test_gamescope_toggle_refreshes_hdr_sensitivity():
    from bottles.frontend.views.bottle_preferences import PreferencesView

    view = SimpleNamespace()
    view._PreferencesView__toggle_feature = Mock()
    view._PreferencesView__update_hdr_sensitivity = Mock()

    PreferencesView._PreferencesView__toggle_gamescope(view, None, True)

    view._PreferencesView__toggle_feature.assert_called_once_with(
        state=True, key="gamescope"
    )
    view._PreferencesView__update_hdr_sensitivity.assert_called_once_with()


def test_unchanged_sync_does_not_update_bottle(monkeypatch):
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    config = BottleConfig()
    config.Parameters.sync = "ntsync"
    view = SimpleNamespace(
        config=config,
        combo_sync=Mock(),
        manager=Mock(),
        queue=Mock(),
    )
    view.combo_sync.get_selected.return_value = 3
    run_async = Mock()
    monkeypatch.setattr(bottle_preferences, "RunAsync", run_async)

    PreferencesView._PreferencesView__set_sync_type(view)

    run_async.assert_not_called()
    view.manager.update_config.assert_not_called()
    view.combo_sync.set_sensitive.assert_not_called()
    view.queue.add_task.assert_not_called()


@pytest.mark.parametrize(
    ("sync", "missing", "visible"),
    (
        ("esync", True, True),
        ("esync", False, False),
        ("fsync", True, False),
    ),
)
def test_esync_warning_follows_sync_and_runner(monkeypatch, sync, missing, visible):
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    view = SimpleNamespace(config=BottleConfig(), _esync_warning=Mock())
    monkeypatch.setattr(
        bottle_preferences.WineCommand, "get_runner_info", lambda _config: ("wine", "")
    )
    monkeypatch.setattr(bottle_preferences, "is_esync_missing", lambda _runner: missing)

    PreferencesView._PreferencesView__update_sync_warning(view, sync)

    view._esync_warning.set_visible.assert_called_once_with(visible)


@pytest.mark.parametrize("error", (None, ValueError("winecfg failed")))
def test_windows_version_is_saved_only_after_winecfg_succeeds(monkeypatch, error):
    from gi.repository import Adw, GLib, Gtk

    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    Adw.init()
    config = BottleConfig(Windows="win10")
    combo = Adw.ComboRow(model=Gtk.StringList.new(["Windows 10", "Windows 11"]))
    combo.set_selected(0)
    view = SimpleNamespace(
        config=config,
        combo_windows=combo,
        windows_versions={"win10": "Windows 10", "win11": "Windows 11"},
        manager=Mock(),
        queue=Mock(),
        spinner_windows=Mock(),
    )
    view._PreferencesView__set_windows = lambda *_args: (
        PreferencesView._PreferencesView__set_windows(view)
    )
    combo.connect("notify::selected", view._PreferencesView__set_windows)
    run_async = Mock()
    monkeypatch.setattr(bottle_preferences, "RunAsync", run_async)
    monkeypatch.setattr(bottle_preferences, "RegKeys", Mock())

    def persist(**kwargs):
        config.Windows = kwargs["value"]
        return SimpleNamespace(data={"config": config})

    view.manager.update_config.side_effect = persist
    combo.set_selected(1)

    assert config.Windows == "win10"
    view.manager.update_config.assert_not_called()
    assert not combo.get_sensitive()
    callback = run_async.call_args.kwargs["callback"]
    callback(None, error)
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)

    if error:
        assert config.Windows == "win10"
        assert combo.get_selected() == 0
        view.manager.update_config.assert_not_called()
    else:
        assert config.Windows == "win11"
        assert combo.get_selected() == 1
        view.manager.update_config.assert_called_once_with(
            config=config, key="Windows", value="win11"
        )
    assert run_async.call_count == 1
    assert combo.get_sensitive()
    view.queue.end_task.assert_called_once_with()
    view.spinner_windows.stop.assert_called_once_with()


@pytest.mark.parametrize(
    ("runner", "supported"),
    [
        ("soda-11.0-4", False),
        ("soda-11.0-5", True),
        ("soda-12.0-1", True),
        ("protosoda-11.0-1", False),
        ("wine-ge-8-26", False),
    ],
)
def test_adaptive_launch_requires_soda(runner, supported):
    from bottles.frontend.views.bottle_preferences import PreferencesView

    config = BottleConfig(Runner=runner)
    view = SimpleNamespace(
        config=config,
        switch_adaptive_launch=Mock(),
        row_adaptive_launch=Mock(),
        _adaptive_launch_warning=Mock(),
        switch_eagle_tracing=Mock(),
        row_eagle_tracing=Mock(),
        _PreferencesView__toggle_feature_cb=Mock(),
    )

    PreferencesView._PreferencesView__update_adaptive_launch_support(view)

    view.switch_adaptive_launch.set_sensitive.assert_called_once_with(supported)
    message = (
        ""
        if supported
        else "Soda 11.0-5 or newer is required to enable Adaptive Launch."
    )
    view.switch_adaptive_launch.set_tooltip_text.assert_called_once_with(message)
    view.row_adaptive_launch.set_tooltip_text.assert_called_once_with(message)
    view._adaptive_launch_warning.set_visible.assert_called_once_with(not supported)


def test_open_eagle_logs_keeps_window_alive_when_directory_is_unwritable(monkeypatch):
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    def denied(*args, **kwargs):
        raise PermissionError("log directory is not writable")

    monkeypatch.setattr(
        bottle_preferences.ManagerUtils, "get_bottle_path", lambda _config: "/home/test/bottle"
    )
    monkeypatch.setattr(bottle_preferences.os, "makedirs", denied)
    opened = Mock()
    monkeypatch.setattr(bottle_preferences.ManagerUtils, "open_filemanager", opened)
    view = SimpleNamespace(config=Mock(), window=SimpleNamespace(show_toast=Mock()))
    PreferencesView._PreferencesView__open_eagle_logs(view, None)
    view.window.show_toast.assert_called_once()
    opened.assert_not_called()


def _make_graphics_view(config):
    from bottles.frontend.views.bottle_preferences import PreferencesView

    view = SimpleNamespace(
        config=config,
        manager=Mock(
            dxvk_available=["dxvk-old", "dxvk-new"],
            vkd3d_available=["vkd3d-old", "vkd3d-new"],
        ),
        combo_dxvk=Mock(),
        combo_vkd3d=Mock(),
        spinner_dxvk=Mock(),
        spinner_vkd3d=Mock(),
        queue=Mock(),
    )
    view._PreferencesView__set_dxvk = Mock()
    view._PreferencesView__set_vkd3d = Mock()
    view._PreferencesView__set_graphics_status = lambda *args: (
        PreferencesView._PreferencesView__set_graphics_status(view, *args)
    )
    view.set_dxvk_status = lambda **kwargs: (
        PreferencesView.set_dxvk_status.__wrapped__(view, **kwargs)
    )
    view.set_vkd3d_status = lambda **kwargs: (
        PreferencesView.set_vkd3d_status.__wrapped__(view, **kwargs)
    )
    return view


@pytest.mark.parametrize("component", ["dxvk", "vkd3d"])
def test_graphics_removal_does_not_save_while_pending(monkeypatch, component):
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    config = BottleConfig(DXVK="dxvk-old", VKD3D="vkd3d-old")
    setattr(config.Parameters, component, True)
    view = _make_graphics_view(config)
    getattr(view, f"combo_{component}").get_selected.return_value = 0
    jobs = []
    monkeypatch.setattr(
        bottle_preferences, "RunAsync", lambda **kwargs: jobs.append(kwargs)
    )

    getattr(PreferencesView, f"_PreferencesView__set_{component}")(view)

    assert getattr(config.Parameters, component)
    view.manager.update_config.assert_not_called()
    view.combo_dxvk.set_sensitive.assert_called_once_with(False)
    view.combo_vkd3d.set_sensitive.assert_called_once_with(False)
    assert len(jobs) == 1 and jobs[0]["enabled"] is False


@pytest.mark.parametrize("component", ["dxvk", "vkd3d"])
def test_graphics_failure_restores_selector(component):
    from bottles.backend.models.result import Result

    config = BottleConfig(DXVK="dxvk-old", VKD3D="vkd3d-old")
    setattr(config.Parameters, component, True)
    view = _make_graphics_view(config)

    getattr(view, f"set_{component}_status")(status=Result(False, message="failed"))

    getattr(view, f"combo_{component}").set_selected.assert_called_once_with(1)
    getattr(view, f"combo_{component}").handler_block_by_func.assert_called_once()
    getattr(view, f"combo_{component}").handler_unblock_by_func.assert_called_once()
    assert getattr(config.Parameters, component)
    view.queue.end_task.assert_called_once()


def test_graphics_success_updates_both_selectors():
    from bottles.backend.models.result import Result

    view = _make_graphics_view(BottleConfig())
    updated = BottleConfig(DXVK="dxvk-new", VKD3D="vkd3d-new")
    updated.Parameters.dxvk = True
    updated.Parameters.vkd3d = True

    view.set_vkd3d_status(status=Result(True, data={"config": updated}))

    assert view.config is updated
    view.combo_dxvk.set_selected.assert_called_once_with(2)
    view.combo_vkd3d.set_selected.assert_called_once_with(2)
    view.queue.end_task.assert_called_once()


def test_runner_switch_finishes_without_a_steam_runtime_handler(monkeypatch):
    from gi.repository import Gtk

    from bottles.backend.models.result import Result
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    config = BottleConfig(Runner="soda-11.0-10")
    config.Parameters.use_steam_runtime = True
    view = SimpleNamespace(
        config=config,
        manager=SimpleNamespace(runners_available=[config.Runner]),
        combo_runner=Mock(),
        switch_nvapi=Mock(),
        combo_d7vk=Mock(),
        combo_dxvk=Mock(),
        combo_nvapi=Mock(),
        combo_vkd3d=Mock(),
        spinner_runner=Mock(),
        queue=Mock(),
        details=Mock(),
        switch_steam_runtime=Gtk.Switch(),
        _steam_runtime_handler=None,
        _PreferencesView__update_adaptive_launch_support=Mock(),
        _PreferencesView__update_sync_warning=Mock(),
    )
    view.combo_runner.get_selected.return_value = 0
    view._PreferencesView__set_steam_runtime_switch = (
        PreferencesView._PreferencesView__set_steam_runtime_switch.__get__(view)
    )
    monkeypatch.setattr(bottle_preferences.GtkUtils, "run_in_main_loop", lambda fn: fn)
    monkeypatch.setattr(
        bottle_preferences,
        "RunAsync",
        lambda _func, callback, **_kwargs: callback(Result(True, data={"config": config})),
    )

    PreferencesView._PreferencesView__set_runner(view)

    assert view.switch_steam_runtime.get_active()
    view.spinner_runner.stop.assert_called_once()
    view.combo_runner.set_sensitive.assert_called_with(True)
    view.queue.end_task.assert_called_once()


@pytest.mark.parametrize(
    ("environment", "hide", "override", "visible"),
    [
        ("Application", False, None, False),
        ("Application", True, True, True),
        ("Custom", True, None, False),
        ("Custom", False, None, True),
        ("Gaming", True, None, True),
        ("Gaming", True, False, False),
        ("Steam", True, None, True),
    ],
)
def test_gaming_settings_visibility(environment, hide, override, visible):
    from bottles.frontend.views.bottle_preferences import PreferencesView

    rows = (
        "combo_d7vk", "combo_vkd3d", "combo_latencyflex", "row_vkbasalt",
        "row_lsfg_vk", "row_gamescope", "spin_frame_rate_limit",
        "row_mangohud", "row_gamemode", "row_vmtouch", "row_steam_runtime",
    )
    view = SimpleNamespace(
        config=BottleConfig(Environment=environment, Show_Gaming_Settings=override),
        hide_gaming_settings=hide,
        switch_gaming_settings=Mock(),
        combo_dxvk=Mock(),
        _PreferencesView__toggle_gaming_settings=Mock(),
        _PreferencesView__update_nvapi_visibility=Mock(),
        **{name: Mock() for name in rows},
    )

    PreferencesView._PreferencesView__update_gaming_visibility(view)

    view.switch_gaming_settings.set_active.assert_called_once_with(visible)
    for name in rows:
        getattr(view, name).set_visible.assert_called_once_with(visible)
    view.combo_dxvk.set_visible.assert_called_once_with(visible and environment != "Steam")


def test_arabic_is_available_for_bottles():
    from bottles.backend.utils.manager import ManagerUtils

    index = ManagerUtils.get_languages(from_locale="ar_SA", get_index=True)
    assert ManagerUtils.get_languages()[index] == "Arabic"
    assert ManagerUtils.get_languages(from_index=index)[0] == "ar_SA"


def test_gaming_settings_switch_updates_and_saves_the_bottle(monkeypatch, tmp_path):
    from bottles.backend.models.result import Result
    from bottles.frontend.params import APP_ID
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    monkeypatch.setattr(bottle_preferences, "is_cpak", lambda: True)
    monkeypatch.setattr(bottle_preferences.RuntimeManager, "get_runtimes", lambda *_: [])
    monkeypatch.setattr(bottle_preferences.GPUUtils, "is_gpu", lambda *_: False)
    monkeypatch.setattr(bottle_preferences.VulkanUtils, "check_support", lambda: True)
    settings = Gio.Settings.new(APP_ID)
    path = tmp_path / "bottle.yml"

    def update(config, key, value):
        config[key] = value
        assert config.dump(path).ok
        return Result(True, data={"config": config})

    details = SimpleNamespace(
        queue=None,
        window=SimpleNamespace(
            manager=SimpleNamespace(update_config=update),
            settings=settings,
        ),
    )
    view = PreferencesView(details, BottleConfig(Name="Test", Environment="Custom"))
    assert view.combo_latencyflex.get_visible()
    settings.set_boolean("hide-gaming-settings", True)
    assert not view.combo_latencyflex.get_visible()

    view.switch_gaming_settings.set_active(True)
    assert view.combo_latencyflex.get_visible()
    assert BottleConfig.load(path).data.Show_Gaming_Settings is True
    assert view.combo_language.get_visible()
    settings.reset("hide-gaming-settings")


def test_arabic_wine_locale_replaces_inherited_host_locale(monkeypatch, tmp_path):
    from bottles.backend.wine import winecommand

    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    monkeypatch.setattr(winecommand.GPUUtils, "get_gpu", lambda _self: {
        "prime": {"discrete": None, "integrated": None}, "vendors": {},
    })
    monkeypatch.setattr(winecommand.DisplayUtils, "check_nvidia_device", lambda: None)
    config = BottleConfig(Name="Test", Path=str(tmp_path), Custom_Path=True,
                          Language="ar_SA", Runner="sys-wine")
    config.Parameters.use_runtime = False
    config.Parameters.use_eac_runtime = False
    config.Parameters.use_be_runtime = False
    command = object.__new__(winecommand.WineCommand)
    command.config = config
    command.runner = "wine"
    command.terminal = False
    command.minimal = True

    assert command.get_env()["LC_ALL"] == "ar_SA.UTF-8"
    assert command.get_env({"LC_ALL": "fr_FR.UTF-8"})["LC_ALL"] == "fr_FR.UTF-8"


@pytest.mark.parametrize(
    ("available", "device_available", "message"),
    [
        (True, True, None),
        (False, False, "ntsync-autoload"),
        (False, True, "runner has no NTsync support"),
    ],
)
def test_ntsync_warning_explains_fsync_fallback(
    monkeypatch, available, device_available, message
):
    from bottles.frontend.views import bottle_preferences
    from bottles.frontend.views.bottle_preferences import PreferencesView

    monkeypatch.setattr(
        bottle_preferences.WineCommand, "get_runner_info", lambda _config: ("wine", "")
    )
    monkeypatch.setattr(
        bottle_preferences, "is_ntsync_available",
        lambda runner=None: available if runner else device_available,
    )
    indicator = Mock()
    view = SimpleNamespace(
        config=BottleConfig(),
        combo_sync=Mock(),
        _esync_warning=Mock(),
        _PreferencesView__add_unavailable_indicator=Mock(return_value=indicator),
    )

    PreferencesView._PreferencesView__update_sync_warning(view, "ntsync")

    add = view._PreferencesView__add_unavailable_indicator
    if message is None:
        add.assert_not_called()
    else:
        text = add.call_args.args[2]
        assert message in text
        assert "fall back to Fsync" in text
        PreferencesView._PreferencesView__update_sync_warning(view, "fsync")
        indicator.set_visible.assert_called_once_with(False)
