# lsfgvk.py
#
# Copyright 2026 Bottles Developers
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, in version 3 of the License.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

import contextlib
import os
import shutil
import tempfile

LSFG_VK_DLL_NAME = "lsfg-vk.dll"
LEGACY_LSFG_VK_DLL_NAME = "Lossless.dll"
LSFG_VK_DLL_NAMES = (LSFG_VK_DLL_NAME, LEGACY_LSFG_VK_DLL_NAME)
ALLOWED_LSFG_VK_DLL_NAMES = frozenset(name.casefold() for name in LSFG_VK_DLL_NAMES)


def get_lsfg_vk_dll_path(bottle_path):
    return os.path.join(bottle_path, "lsfg-vk", LSFG_VK_DLL_NAME)


def find_lsfg_vk_dll_path(bottle_path):
    for name in LSFG_VK_DLL_NAMES:
        path = os.path.join(bottle_path, "lsfg-vk", name)
        if os.path.isfile(path):
            return path
    return ""


def resolve_lsfg_vk_dll_path(bottle_path):
    target = get_lsfg_vk_dll_path(bottle_path)
    if os.path.isfile(target):
        return target

    legacy = os.path.join(bottle_path, "lsfg-vk", LEGACY_LSFG_VK_DLL_NAME)
    if not os.path.isfile(legacy):
        return target

    try:
        os.replace(legacy, target)
    except OSError:
        return legacy

    return target


def _remove_stale_legacy_dll(legacy, target):
    if not os.path.lexists(legacy):
        return
    try:
        if (
            os.path.exists(target)
            and os.path.exists(legacy)
            and os.path.samefile(legacy, target)
        ):
            return
    except OSError:
        pass
    with contextlib.suppress(FileNotFoundError):
        os.remove(legacy)


def store_lsfg_vk_dll(source, bottle_path):
    if os.path.basename(source).casefold() not in ALLOWED_LSFG_VK_DLL_NAMES:
        raise ValueError("Unexpected DLL name")

    with open(source, "rb") as file:
        if file.read(2) != b"MZ":
            raise ValueError("Invalid DLL")

    target = get_lsfg_vk_dll_path(bottle_path)
    target_dir = os.path.dirname(target)
    os.makedirs(target_dir, exist_ok=True)
    legacy = os.path.join(target_dir, LEGACY_LSFG_VK_DLL_NAME)
    if os.path.exists(target) and os.path.samefile(source, target):
        _remove_stale_legacy_dll(legacy, target)
        return target

    fd, temporary = tempfile.mkstemp(dir=target_dir, prefix=".lsfg-vk-", suffix=".dll")
    os.close(fd)
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise

    _remove_stale_legacy_dll(legacy, target)
    return target


def remove_lsfg_vk_dll(bottle_path):
    target_dir = os.path.join(bottle_path, "lsfg-vk")
    for name in LSFG_VK_DLL_NAMES:
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(target_dir, name))
    with contextlib.suppress(OSError):
        os.rmdir(target_dir)
