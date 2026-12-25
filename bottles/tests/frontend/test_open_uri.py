# ruff: noqa: E402

import os
from pathlib import Path
from types import SimpleNamespace

import gi
import pytest

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("GtkSource", "5")
gi.require_version("Xdp", "1.0")
gi.require_version("XdpGtk4", "1.0")

from gi.repository import Gio, GLib

resource_path = Path(
    os.environ.get("BOTTLES_TEST_RESOURCE", "/app/share/bottles/bottles.gresource")
)
Gio.resources_register(Gio.Resource.load(str(resource_path)))

from bottles.frontend import params

params.APP_ID = "com.usebottles.bottles"

from bottles.backend.models.result import Result
from bottles.frontend.windows import window
from bottles.frontend.windows.window import BottlesWindow


class PortalStub:
    directory_calls = []
    uri_calls = []
    sandboxed = True

    @classmethod
    def running_under_sandbox(cls):
        return cls.sandboxed

    def open_uri(self, *args):
        self.uri_calls.append(args)

    def open_directory(self, *args):
        self.directory_calls.append(args)


@pytest.mark.parametrize("missing", ["runners", "dxvk", "vkd3d", None])
def test_executable_picker_waits_for_first_run_setup(monkeypatch, mocker, tmp_path, missing):
    from bottles.frontend import main
    from bottles.frontend.windows import bottlepicker

    for name in ("runners", "dxvk", "vkd3d"):
        directory = tmp_path / name
        directory.mkdir()
        if name != missing:
            (directory / "fixture").mkdir()
        monkeypatch.setattr(main.Paths, name, str(directory))
    picker = mocker.patch.object(bottlepicker, "BottlePickerDialog")
    app = SimpleNamespace(do_activate=mocker.Mock())
    executable = "file:///run/user/1000/doc/fixture/setup.exe"

    assert main.Bottles._Bottles__show_bottle_picker(app, executable) == 0

    if missing:
        app.do_activate.assert_called_once_with()
        picker.assert_not_called()
    else:
        app.do_activate.assert_not_called()
        picker.assert_called_once_with(application=app, arg_exe=executable)
        picker.return_value.present.assert_called_once_with()


def test_show_uri_opens_file_uri_through_portal_in_flatpak(monkeypatch):
    uri = "file:///tmp/Test"
    parent = object()
    gtk_calls = []
    PortalStub.directory_calls = []
    PortalStub.uri_calls = []
    PortalStub.sandboxed = True

    monkeypatch.setenv("FLATPAK_ID", "com.usebottles.bottles")
    monkeypatch.setattr(window.Xdp, "Portal", PortalStub)
    monkeypatch.setattr(window.XdpGtk4, "parent_new_gtk", lambda _window: parent)
    monkeypatch.setattr(window.Gtk, "show_uri", lambda *args: gtk_calls.append(args))

    BottlesWindow.g_show_uri_handler.__wrapped__(SimpleNamespace(), Result(data=uri))

    assert len(PortalStub.uri_calls) == 1
    assert PortalStub.uri_calls[0][0] is parent
    assert PortalStub.uri_calls[0][1] == uri
    assert PortalStub.uri_calls[0][3:] == (None, None)
    assert not PortalStub.directory_calls
    assert not gtk_calls


def test_show_uri_opens_web_uri_through_portal_in_flatpak(monkeypatch):
    uri = "https://usebottles.com"
    parent = object()
    gtk_calls = []
    PortalStub.directory_calls = []
    PortalStub.uri_calls = []

    monkeypatch.setenv("FLATPAK_ID", "com.usebottles.bottles")
    monkeypatch.setattr(window.Xdp, "Portal", PortalStub)
    monkeypatch.setattr(window.XdpGtk4, "parent_new_gtk", lambda _window: parent)
    monkeypatch.setattr(window.Gtk, "show_uri", lambda *args: gtk_calls.append(args))

    BottlesWindow.g_show_uri_handler.__wrapped__(SimpleNamespace(), Result(data=uri))

    assert len(PortalStub.uri_calls) == 1
    assert PortalStub.uri_calls[0][0] is parent
    assert PortalStub.uri_calls[0][1] == uri
    assert PortalStub.uri_calls[0][3:] == (None, None)
    assert not PortalStub.directory_calls
    assert not gtk_calls


@pytest.mark.parametrize("uri, target", [
    ("file:///home/test/.local/share/bottles/runners/soda", "/home/test/.local/share/bottles/runners/soda"),
    ("file:///home/test/Folder%20%231", "/home/test/Folder #1"),
    ("file://LOCALHOST/home/test/Folder%20%231", "/home/test/Folder #1"),
    ("file://server.invalid/share/Folder%20%231", "file://server.invalid/share/Folder%20%231"),
    ("file://server.invalid/share", "file://server.invalid/share"),
])
def test_show_file_uri_uses_cpak_broker(monkeypatch, mocker, uri, target):
    gtk_calls = []
    subprocess_new = mocker.patch.object(window.Gio.Subprocess, "new")

    monkeypatch.delenv("FLATPAK_ID", raising=False)
    monkeypatch.setattr(window, "is_cpak", lambda: True)
    monkeypatch.setattr(window.Gtk, "show_uri", lambda *args: gtk_calls.append(args))

    BottlesWindow.g_show_uri_handler.__wrapped__(SimpleNamespace(), Result(data=uri))

    subprocess_new.assert_called_once_with(
        ["xdg-open", target],
        window.Gio.SubprocessFlags.NONE,
    )
    assert not gtk_calls


def test_show_web_uri_keeps_gtk_handler_in_cpak(monkeypatch, mocker):
    uri = "https://usebottles.com"
    gtk_calls = []
    subprocess_new = mocker.patch.object(window.Gio.Subprocess, "new")
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    monkeypatch.setattr(window, "is_cpak", lambda: True)
    monkeypatch.setattr(window.Gtk, "show_uri", lambda *args: gtk_calls.append(args))

    BottlesWindow.g_show_uri_handler.__wrapped__(SimpleNamespace(), Result(data=uri))

    subprocess_new.assert_not_called()
    assert len(gtk_calls) == 1
    assert gtk_calls[0][1] == uri


def test_show_uri_keeps_native_handler_in_other_sandboxes(monkeypatch):
    uri = "https://usebottles.com"
    gtk_calls = []
    PortalStub.directory_calls = []
    PortalStub.uri_calls = []
    PortalStub.sandboxed = True

    monkeypatch.delenv("FLATPAK_ID", raising=False)
    monkeypatch.setattr(window, "is_cpak", lambda: False)
    monkeypatch.setattr(window.Xdp, "Portal", PortalStub)
    monkeypatch.setattr(window.Gtk, "show_uri", lambda *args: gtk_calls.append(args))

    BottlesWindow.g_show_uri_handler.__wrapped__(SimpleNamespace(), Result(data=uri))

    assert len(gtk_calls) == 1
    assert gtk_calls[0][1] == uri
    assert not PortalStub.directory_calls
    assert not PortalStub.uri_calls


def test_show_uri_keeps_native_handler_outside_sandbox(monkeypatch):
    uri = "https://usebottles.com"
    gtk_calls = []
    PortalStub.directory_calls = []
    PortalStub.uri_calls = []
    PortalStub.sandboxed = False

    monkeypatch.delenv("FLATPAK_ID", raising=False)
    monkeypatch.setattr(window, "is_cpak", lambda: False)
    monkeypatch.setattr(window.Xdp, "Portal", PortalStub)
    monkeypatch.setattr(window.Gtk, "show_uri", lambda *args: gtk_calls.append(args))

    BottlesWindow.g_show_uri_handler.__wrapped__(SimpleNamespace(), Result(data=uri))

    assert len(gtk_calls) == 1
    assert gtk_calls[0][1] == uri
    assert not PortalStub.directory_calls
    assert not PortalStub.uri_calls


def test_show_local_uri_keeps_window_alive_when_launcher_is_missing(monkeypatch, mocker):
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    monkeypatch.setattr(window, "is_cpak", lambda: True)
    mocker.patch.object(
        window.Gio.Subprocess, "new", side_effect=GLib.Error("xdg-open unavailable")
    )
    toast = mocker.Mock()
    BottlesWindow.g_show_uri_handler.__wrapped__(
        SimpleNamespace(show_toast=toast), Result(data="file:///home/test/logs/runs")
    )
    toast.assert_called_once()


def test_show_local_uri_reports_failed_launcher(monkeypatch, mocker):
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    monkeypatch.setattr(window, "is_cpak", lambda: True)
    process = mocker.Mock()
    mocker.patch.object(window.Gio.Subprocess, "new", return_value=process)
    process.wait_check_finish.side_effect = GLib.Error("launcher exited with status 1")
    toast = mocker.Mock()
    BottlesWindow.g_show_uri_handler.__wrapped__(
        SimpleNamespace(show_toast=toast), Result(data="file:///home/test/logs/runs")
    )
    process.wait_check_async.assert_called_once()
    callback = process.wait_check_async.call_args.args[1]
    callback(process, object())
    toast.assert_called_once()


def test_show_local_uri_handles_real_launcher_failure(monkeypatch):
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    monkeypatch.setattr(window, "is_cpak", lambda: True)
    launch = window.Gio.Subprocess.new
    monkeypatch.setattr(
        window.Gio.Subprocess, "new", lambda _argv, flags: launch(["/bin/false"], flags)
    )
    loop = GLib.MainLoop()
    messages = []

    def show_toast(message):
        messages.append(message)
        loop.quit()

    timer = GLib.timeout_add_seconds(5, lambda: loop.quit() or False)
    try:
        BottlesWindow.g_show_uri_handler.__wrapped__(
            SimpleNamespace(show_toast=show_toast), Result(data="file:///home/test/logs/runs")
        )
        loop.run()
    finally:
        GLib.source_remove(timer)
    assert len(messages) == 1


@pytest.mark.parametrize("uri", [False, True])
@pytest.mark.parametrize("override,flags", [(None, []), ("off", ["--no-sandbox"])])
def test_bottle_picker_launches_through_the_sandbox_guard(monkeypatch, uri, override, flags):
    from bottles.frontend.windows import bottlepicker

    portal_path = "/run/user/1000/doc/document-id/My Game.exe"
    launched_path = "/bottle/.bottles_staged/My Game.exe"
    config = SimpleNamespace(Name="Bottle")
    guarded = []
    commands = []

    def guard(_parent, bottle, path, on_launch):
        guarded.append((bottle, path))
        on_launch(override, launched_path)

    monkeypatch.setattr(bottlepicker, "guard_sandbox_launch", guard)
    monkeypatch.setattr(bottlepicker.subprocess, "Popen", commands.append)
    picker = SimpleNamespace(
        arg_exe="file://" + portal_path.replace(" ", "%20") if uri else portal_path,
        list_bottles=SimpleNamespace(
            get_selected_row=lambda: SimpleNamespace(config=config)
        ),
        destroy=lambda: None,
    )

    bottlepicker.BottlePickerDialog._BottlePickerDialog__select(picker)

    assert guarded == [(config, portal_path)]
    assert commands == [
        ["bottles-cli", "run", "-b", '"Bottle"', "-e", f'"{launched_path}"', *flags]
    ]


def test_bottle_picker_stays_open_when_the_launch_is_cancelled(monkeypatch):
    from bottles.frontend.windows import bottlepicker

    monkeypatch.setattr(bottlepicker, "guard_sandbox_launch", lambda *_args: None)
    destroyed = []
    picker = SimpleNamespace(
        arg_exe="/run/user/1000/doc/document-id/Game.exe",
        list_bottles=SimpleNamespace(
            get_selected_row=lambda: SimpleNamespace(config=SimpleNamespace(Name="Bottle"))
        ),
        destroy=lambda: destroyed.append(True),
    )

    bottlepicker.BottlePickerDialog._BottlePickerDialog__select(picker)

    assert destroyed == []
