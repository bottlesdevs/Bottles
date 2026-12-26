# component.py
#
# Copyright 2025 mirkobrombin <brombin94@gmail.com>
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
#

import os
import shutil
import sys
import time
from contextlib import suppress
from threading import Event
from typing import Optional

import requests

from bottles.backend.logger import Logger
from bottles.backend.models.result import Result
from bottles.backend.state import Status, TaskStreamUpdateHandler
from bottles.backend.utils.file import FileUtils

logging = Logger()

TRANSIENT_HTTP_ERRORS = (408, 429, 500, 502, 503, 504)


class DownloadCancelled(Exception):
    """Raised when a download operation is cancelled."""


class Downloader:
    """
    Download a resource from a given URL. It shows and update a progress
    bar while downloading but can also be used to update external progress
    bars using the func parameter.
    """

    def __init__(
        self,
        url: str,
        file: str,
        update_func: Optional[TaskStreamUpdateHandler] = None,
        cancel_event: Optional[Event] = None,
    ):
        self.start_time = None
        self.url = url
        self.file = file
        self.update_func = update_func
        self.cancel_event = cancel_event

    def download(self) -> Result:
        """Start the download."""
        for attempt in range(3):
            result = self._download()
            if result.ok or result.message == "cancelled":
                return result
            if self.cancel_event and self.cancel_event.is_set():
                if self.update_func:
                    self.update_func(status=Status.CANCELLED)
                return Result(False, message="cancelled")
            if not (result.data or {}).get("retryable") or attempt == 2:
                return result
            logging.warning(f"Download interrupted, retrying ({attempt + 2}/3): {self.url}")
            if self.cancel_event:
                self.cancel_event.wait(attempt + 1)
            else:
                time.sleep(attempt + 1)

    def _download(self) -> Result:
        partial_file = f"{self.file}.part"
        response = None
        try:
            if self.cancel_event and self.cancel_event.is_set():
                raise DownloadCancelled
            with open(partial_file, "wb") as file:
                self.start_time = time.time()
                headers = {
                    "User-Agent": "curl/7.79.1"
                }  # we fake the user-agent to avoid 403 errors on some servers
                response = requests.get(
                    self.url,
                    stream=True,
                    headers=headers,
                    timeout=(10, 60),
                )
                response.raise_for_status()
                try:
                    lengths = {
                        int(value.strip())
                        for value in response.headers.get("content-length", "0").split(",")
                    }
                    total_size = max(0, lengths.pop()) if len(lengths) == 1 else 0
                except (ValueError, AttributeError):
                    total_size = 0
                received_size = 0

                for data in response.iter_content(64 * 1024):
                    if self.cancel_event and self.cancel_event.is_set():
                        raise DownloadCancelled
                    received_size += len(data)
                    file.write(data)
                    if self.update_func and total_size != 0:
                        self.update_func(received_size, total_size)
                        self.__progress(received_size, total_size)
                if self.cancel_event and self.cancel_event.is_set():
                    raise DownloadCancelled
                if self.update_func and total_size == 0:
                    self.update_func(1, 1)
                    self.__progress(1, 1)
            os.replace(partial_file, self.file)
        except DownloadCancelled:
            if self.update_func:
                self.update_func(status=Status.CANCELLED)
            with suppress(FileNotFoundError):
                os.remove(partial_file)
            return Result(False, message="cancelled")
        except requests.exceptions.SSLError:
            with suppress(OSError):
                os.remove(partial_file)
            logging.error(
                "Download failed due to a SSL error. "
                "Your system may have a wrong date/time or wrong certificates."
            )
            return Result(False, message="Download failed due to a SSL error.")
        except (requests.exceptions.RequestException, OSError) as error:
            with suppress(OSError):
                os.remove(partial_file)
            logging.error(f"Failed to download [{self.url}]: {error}")
            return Result(
                False, message="Download failed! Check your internet connection.",
                data={"retryable": isinstance(error, (
                    requests.exceptions.Timeout,
                    requests.exceptions.ConnectionError,
                    requests.exceptions.ChunkedEncodingError,
                )) or (
                    isinstance(error, requests.exceptions.HTTPError)
                    and error.response is not None
                    and error.response.status_code in TRANSIENT_HTTP_ERRORS
                )},
            )
        finally:
            if response is not None:
                response.close()

        return Result(True)

    def __progress(self, received_size, total_size):
        """Update the progress bar."""
        percent = int(received_size * 100 / total_size)
        done_str = FileUtils.get_human_size(received_size)
        total_str = FileUtils.get_human_size(total_size)
        speed_str = FileUtils.get_human_size(
            received_size / (time.time() - self.start_time)
        )
        name = self.file.split("/")[-1]
        c_close, c_complete, c_incomplete = "\033[0m", "\033[92m", "\033[90m"
        divider = 2
        full_text_size = len(
            f"\r{c_complete}{name} (100%) "
            f"{'━' * int(100 / divider)} "
            f"({total_str}/{total_str} - 100MB)"
        )
        while shutil.get_terminal_size().columns < full_text_size:
            divider = divider + 1
            full_text_size = len(
                f"\r{c_complete}{name} (100%) "
                f"{'━' * int(100 / divider)} "
                f"({total_str}/{total_str} - 100MB)"
            )
            if divider > 10:
                break

        text = (
            f"\r{c_incomplete if percent < 100 else c_complete}{name} ({percent}%) "
            f"{'━' * int(percent / divider)} "
            f"({done_str}/{total_str} - {speed_str})"
        )

        if sys.stdout.encoding == "utf-8":
            print(text, end="")
        else:
            # usually means user is using legacy encoding
            # which cannot cover unicode codepoint,
            # so we need replace '━' with '-'
            print(text.replace("━", "-"), end="")

        if percent == 100:
            print(f"{c_close}\n")
