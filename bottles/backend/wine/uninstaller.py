import shlex
from typing import Optional

from bottles.backend.logger import Logger
from bottles.backend.models.result import Result
from bottles.backend.wine.wineprogram import WineProgram

logging = Logger()


class Uninstaller(WineProgram):
    program = "Wine Uninstaller"
    command = "uninstaller"

    @staticmethod
    def get_names(value):
        names = [value] if isinstance(value, str) else value
        if not isinstance(names, list) or not names or any(
            not isinstance(name, str)
            or not name.strip()
            or name == "NO_UNINSTALLER"
            for name in names
        ):
            return []
        return list(dict.fromkeys(names))

    @classmethod
    def get_dependency_names(cls, saved, metadata):
        return cls.get_names(saved) or cls.get_names(
            metadata.get("Uninstallers", metadata.get("Uninstaller"))
        )

    @classmethod
    def can_remove_dependency(cls, saved, metadata):
        return metadata.get("Category") == "Fonts" or bool(
            cls.get_dependency_names(saved, metadata)
        )

    def get_uuid(self, name: Optional[str] = None, *, exact: bool = False):
        res = self.launch(args="--list 2>&1", communicate=True, action_name="get_uuid")

        if name is None or not res.ready:
            return res

        matches = []
        for line in res.data.splitlines():
            uuid, separator, display_name = line.partition("|||")
            if not separator:
                continue
            candidate = display_name.strip().casefold()
            match = name.casefold() == candidate if exact else name.casefold() in candidate
            if match:
                matches.append(uuid.strip())
        matches.reverse()
        res.data = "\n".join(matches)
        return res

    def from_uuid(self, uuid: Optional[str] = None):
        args = ""

        if uuid not in [None, ""]:
            args = f"--remove {shlex.quote(uuid)}"

        return self.launch(args=args, communicate=True, action_name="from_uuid")

    def from_name(self, name: str, *, require_exact: bool = False):
        res = self.get_uuid(name, exact=True) if require_exact else self.get_uuid(name)
        if not res.ok:
            return res
        if not res.has_data:
            if require_exact:
                return Result(
                    False,
                    data={"missing": True},
                    message=f"No installed program matches {name}.",
                )
            """
            No UUID found, at this point it is safe to assume that the
            program is not installed
            ref: <https://github.com/bottlesdevs/Bottles/issues/2237>
            """
            return Result(True)
        uuid = res.data.strip()
        for _uuid in uuid.splitlines():
            result = self.from_uuid(_uuid)
            if not result.ok:
                return result
        return Result(True)
