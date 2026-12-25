from types import SimpleNamespace

import pytest

from bottles.backend.managers import dependency as dependency_module
from bottles.backend.managers.dependency import (
    FONT_REPLACEMENTS_KEY,
    FONTS_KEY,
    DependencyManager,
)
from bottles.backend.managers.manager import Manager
from bottles.backend.models.config import BottleConfig
from bottles.backend.models.result import Result
from bottles.backend.utils.manager import ManagerUtils
from bottles.backend.wine.reg import Reg, RegItem
from bottles.backend.wine.uninstaller import Uninstaller


def test_reinstall_records_manifest_uninstaller():
    config = BottleConfig(Name="Bottle", Installed_Dependencies=["dotnet40"])

    def update_config(config, key, value, scope=""):
        if scope:
            config[scope][key] = value
        else:
            config[key] = value

    dependency_manager = DependencyManager.__new__(DependencyManager)
    dependency_manager._DependencyManager__manager = SimpleNamespace(
        update_config=update_config,
        versioning_manager=SimpleNamespace(create_state=lambda **_kwargs: None),
        supported_dependencies={},
    )
    dependency_manager.get_dependency = lambda _name: {
        "Dependencies": [],
        "Steps": [],
        "Uninstaller": "Microsoft .NET Framework 4 Extended",
    }

    result = dependency_manager.install(config, ("dotnet40", {}))

    assert result.ok
    assert result.data["uninstaller"]
    assert config.Uninstallers == {
        "dotnet40": "Microsoft .NET Framework 4 Extended"
    }


def test_dependency_without_uninstaller_cannot_be_removed():
    config = BottleConfig(
        Name="Bottle",
        Installed_Dependencies=["arial32"],
        Uninstallers={"arial32": "NO_UNINSTALLER"},
    )
    manager = SimpleNamespace(update_config=lambda *_args, **_kwargs: None)

    result = Manager.remove_dependency(manager, config, ("arial32", {}))

    assert not result.ok
    assert config.Installed_Dependencies == ["arial32"]


def test_dependency_with_uninstaller_is_removed(monkeypatch):
    removed = []
    config = BottleConfig(
        Name="Bottle",
        Installed_Dependencies=["dotnet40"],
        Uninstallers={"dotnet40": "Microsoft .NET Framework 4 Extended"},
    )

    def update_config(config, key, value, scope="", remove=False):
        if scope and remove:
            del config[scope][key]

    monkeypatch.setattr(
        Uninstaller,
        "from_name",
        lambda _self, name: removed.append(name) or Result(True),
    )
    manager = SimpleNamespace(update_config=update_config)

    result = Manager.remove_dependency(manager, config, ("dotnet40", {}))

    assert result.ok
    assert removed == ["Microsoft .NET Framework 4 Extended"]
    assert config.Installed_Dependencies == []
    assert config.Uninstallers == {}


@pytest.mark.parametrize("plural", [False, True])
def test_reinstall_records_all_manifest_uninstallers(plural):
    config = BottleConfig(Name="Bottle", Installed_Dependencies=["runtime"])
    names = ["Runtime Extended", "Runtime Client"]
    def update_config(config, key, value, scope=""):
        if scope:
            config[scope][key] = value
        else:
            config[key] = value
    manager = DependencyManager.__new__(DependencyManager)
    manager._DependencyManager__manager = SimpleNamespace(
        update_config=update_config,
        versioning_manager=SimpleNamespace(create_state=lambda **_kwargs: None),
        supported_dependencies={},
    )
    manifest = {"Dependencies": [], "Steps": [], "Uninstaller": names}
    if plural:
        manifest.update(Uninstaller=names[0], Uninstallers=names)
    manager.get_dependency = lambda _name: manifest

    assert manager.install(config, ("runtime", {})).ok
    assert config.Uninstallers["runtime"] == names


@pytest.mark.parametrize("fail_at", [None, 0, 1])
def test_dependency_removal_keeps_state_until_all_uninstallers_finish(monkeypatch, fail_at):
    names = ["Runtime Extended", "Runtime Client"]
    config = BottleConfig(Name="Bottle", Installed_Dependencies=["runtime"], Uninstallers={"runtime": names})
    removed = []
    def uninstall(_self, name):
        removed.append(name)
        assert config.Installed_Dependencies == ["runtime"]
        return Result(names.index(name) != fail_at)
    monkeypatch.setattr(Uninstaller, "from_name", uninstall)
    def update_config(config, key, value, scope="", remove=False):
        if scope and remove:
            del config[scope][key]
    manager = SimpleNamespace(update_config=update_config)

    result = Manager.remove_dependency(manager, config, ("runtime", {}))

    assert result.ok is (fail_at is None)
    assert removed == names[:2 if fail_at is None else fail_at + 1]
    assert config.Installed_Dependencies == ([] if fail_at is None else ["runtime"])
    assert config.Uninstallers == ({} if fail_at is None else {"runtime": names})


@pytest.mark.parametrize("registered", [False, True])
def test_dependency_removal_uses_catalog_uninstaller_for_older_install(monkeypatch, registered):
    name = "Microsoft .NET Framework 4.8.1"
    config = BottleConfig(
        Name="Bottle",
        Installed_Dependencies=["dotnet481"],
        Uninstallers={"dotnet481": "NO_UNINSTALLER"},
    )
    removed = []
    listing = f"{{sdk}}|||{name} SDK\n"
    if registered:
        listing += f"{{dotnet}}|||{name}\n"
    monkeypatch.setattr(Uninstaller, "launch", lambda *_args, **_kwargs: Result(True, data=listing))
    monkeypatch.setattr(
        Uninstaller,
        "from_uuid",
        lambda _self, uuid: removed.append(uuid) or Result(True),
    )
    manager = SimpleNamespace(update_config=lambda *_args, **_kwargs: None)

    result = Manager.remove_dependency(manager, config, ("dotnet481", {"Uninstaller": name}))

    assert result.ok is registered
    assert removed == (["{dotnet}"] if registered else [])
    assert config.Installed_Dependencies == ([] if registered else ["dotnet481"])


@pytest.mark.parametrize("installed", [[], ["x86"], ["x86", "x64"]])
def test_catalog_uninstallers_skip_architectures_that_are_not_installed(monkeypatch, installed):
    names = {arch: f"Microsoft Visual C++ 2013 Redistributable ({arch})" for arch in ("x86", "x64")}
    config = BottleConfig(
        Name="Bottle",
        Installed_Dependencies=["vcredist2013"],
        Uninstallers={"vcredist2013": "NO_UNINSTALLER"},
    )
    removed = []
    listing = "".join(f"{{{arch}}}|||{names[arch]}\n" for arch in installed)
    monkeypatch.setattr(Uninstaller, "launch", lambda *_args, **_kwargs: Result(True, data=listing))
    monkeypatch.setattr(
        Uninstaller,
        "from_uuid",
        lambda _self, uuid: removed.append(uuid) or Result(True),
    )
    manager = SimpleNamespace(update_config=lambda *_args, **_kwargs: None)

    result = Manager.remove_dependency(
        manager, config, ("vcredist2013", {"Uninstallers": list(names.values())})
    )

    assert result.ok is bool(installed)
    assert removed == [f"{{{arch}}}" for arch in installed]
    assert config.Installed_Dependencies == ([] if installed else ["vcredist2013"])


FONT_MANIFESTS = {
    "allfonts": {"Dependencies": ["arial32", "lucon"], "Steps": []},
    "arial32": {
        "Steps": [
            {"action": "install_cab_fonts", "fonts": ["Arial.TTF"]},
            {"action": "register_font", "name": "Arial", "file": "Arial.TTF"},
        ]
    },
    "lucon": {
        "Steps": [
            {"action": "install_fonts", "fonts": ["lucon.ttf"]},
            {"action": "register_font", "name": "Lucida Console", "file": "lucon.ttf"},
            {"action": "replace_font", "font": "Unifont", "replace": ["Arial Unicode MS"]},
        ]
    },
    "unifont": {
        "Steps": [
            {"action": "install_fonts", "fonts": ["unifont.ttf"]},
            {"action": "replace_font", "font": "Unifont", "replace": ["Arial Unicode MS"]},
        ]
    },
}


@pytest.mark.parametrize("registry_ok", [True, False])
@pytest.mark.parametrize("name,installed,kept_files,kept_dependencies,values", [
    ("arial32", ["arial32", "lucon"], ["lucon.ttf", "unifont.ttf"], ["lucon"],
     [(FONTS_KEY, "Arial")]),
    ("lucon", ["lucon"], ["Arial.TTF", "unifont.ttf"], [],
     [(FONT_REPLACEMENTS_KEY, "Arial Unicode MS"), (FONTS_KEY, "Lucida Console")]),
    ("lucon", ["lucon", "unifont"], ["Arial.TTF", "unifont.ttf"], ["unifont"],
     [(FONTS_KEY, "Lucida Console")]),
    ("allfonts", ["arial32", "lucon", "allfonts", "unifont"], ["unifont.ttf"], ["unifont"],
     [(FONTS_KEY, "Arial"), (FONTS_KEY, "Lucida Console")]),
])
def test_fonts_are_removed_with_their_registry_values(
    monkeypatch, tmp_path, registry_ok, name, installed, kept_files, kept_dependencies, values
):
    fonts = tmp_path / "drive_c" / "windows" / "Fonts"
    fonts.mkdir(parents=True)
    for file in ("Arial.TTF", "lucon.ttf", "unifont.ttf"):
        (fonts / file).touch()
    config = BottleConfig(
        Name="Bottle",
        Installed_Dependencies=list(installed),
        Uninstallers={font: "NO_UNINSTALLER" for font in installed},
    )
    metadata = {"Category": "Fonts"}
    unregistered = []
    monkeypatch.setattr(ManagerUtils, "get_bottle_path", lambda _config: str(tmp_path))
    monkeypatch.setattr(dependency_module, "Reg", lambda _config: SimpleNamespace(
        bulk_add=lambda items: unregistered.extend(items) or Result(registry_ok)
    ))

    def update_config(config, key, value, scope="", remove=False):
        if scope and remove:
            del config[scope][key]

    dependency_manager = DependencyManager.__new__(DependencyManager)
    dependency_manager._DependencyManager__manager = SimpleNamespace(
        supported_dependencies={font: metadata for font in FONT_MANIFESTS}
    )
    dependency_manager.get_dependency = FONT_MANIFESTS.get
    manager = SimpleNamespace(
        update_config=update_config, dependency_manager=dependency_manager
    )

    result = Manager.remove_dependency(manager, config, (name, metadata))

    assert result.ok is registry_ok
    assert sorted((item.key, item.value) for item in unregistered) == sorted(values)
    assert all(item.data is None for item in unregistered)
    if registry_ok:
        assert sorted(file.name for file in fonts.iterdir()) == sorted(kept_files)
        assert config.Installed_Dependencies == kept_dependencies
        assert list(config.Uninstallers) == kept_dependencies
    else:
        assert len(list(fonts.iterdir())) == 3
        assert config.Installed_Dependencies == installed


def test_registry_import_can_delete_values(monkeypatch, tmp_path):
    imported = []

    def launch(_self, args, **_kwargs):
        with open(args[1], encoding="utf-16") as file:
            imported.append(file.read())
        return Result(True)

    monkeypatch.setattr("bottles.backend.wine.reg.Paths.temp", str(tmp_path))
    monkeypatch.setattr(
        "bottles.backend.wine.reg.WineDbg",
        lambda _config: SimpleNamespace(wait_for_process=lambda _name: None),
    )
    monkeypatch.setattr(Reg, "launch", launch)

    result = Reg(BottleConfig(Name="Bottle")).bulk_add(
        [RegItem(key=FONTS_KEY, value="ＭＳ 明朝", value_type="", data=None)]
    )

    assert result.ok
    assert f"[{FONTS_KEY}]\n\"ＭＳ 明朝\"=-\n" in imported[0]
