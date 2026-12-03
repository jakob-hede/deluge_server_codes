import requests

from executin.commons import Commons
from executin.logge import DelugapiTorrentorLoggor
from salaisuudet.secrets import Secretor


class JellyfinCommunicator:
    def __init__(self):
        self.logger = DelugapiTorrentorLoggor()
        self.app_name = Secretor.jellyfin_app_name
        self.api_key = Secretor.jellyfin_api_key

        # the live box's Jellyfin unless the container's environment names another, read by Commons
        self.server_url = Commons.singleton.jellyfin_url

        self.logger.exclaim(f"JellyfinCommunicator initialized with app name '{self.app_name}'")

    def _request(self, method: str, path: str, params: dict | None = None, json: dict | None = None) -> requests.Response:
        url = f"{self.server_url}{path}"
        # Jellyfin 12 refuses the legacy token headers, X-Emby-Token among them; Authorization's MediaBrowser form is the one it answers
        headers = {"Authorization": f'MediaBrowser Token="{self.api_key}"'}
        response = requests.request(method, url, headers=headers, params=params, json=json, timeout=30)
        response.raise_for_status()
        return response

    def refresh_library(self, library_name: str, title: str = '') -> None:
        self.logger.exclaim(f"Refreshing Jellyfin library '{library_name}'...")
        library_id = self.fetch_library_name_to_id(library_name)
        self.logger.info(f"Library name '{library_name}' corresponds to library ID '{library_id}'")
        # default mode, since in Jellyfin 10.11 its merge takes the nfo's title for a new item, where a full refresh without replaceAllMetadata keeps the folder name
        self._request("POST", f"/Items/{library_id}/Refresh", params={
            "metadataRefreshMode": "Default",
            "imageRefreshMode": "Default",
            "replaceAllMetadata": "false",
            "replaceAllImages": "false",
        })
        self.logger.info(f"Jellyfin library '{library_name}' refresh triggered successfully")
        # the toast is a courtesy to whoever watches Jellyfin, not the refresh: its failure is logged, never raised
        try:
            self.notify_clients_refresh(library_name, title)
        except Exception as exc:
            self.logger.warning(f"toast skipped: {type(exc).__name__}: {exc}")

    def report_media_deleted(self, path: str) -> None:
        """Tell Jellyfin a path in a library is gone; never the item delete endpoint, which deletes the files too."""
        self._request("POST", "/Library/Media/Updated", json={
            "Updates": [{"Path": path, "UpdateType": "Deleted"}],
        })
        self.logger.info(f"Jellyfin told of media deleted: '{path}'")

    def notify_clients_refresh(self, library_name: str, title: str = '') -> None:
        """Send a toast message to all active Jellyfin sessions."""
        response = self._request("GET", "/Sessions")
        sessions = response.json()
        controllable = [s for s in sessions if s.get("SupportsRemoteControl", False)]
        self.logger.debug(f"Found {len(controllable)}/{len(sessions)} controllable sessions")
        notified = 0
        for session in controllable:
            session_id = session["Id"]
            try:
                txt = f"'{library_name}' library has been refreshed"
                if title:
                    txt += f" due to '{title}'"
                self._request("POST", f"/Sessions/{session_id}/Message", json={
                    "Header": "Library Updated",
                    "Text": f'{txt}',
                })
                notified += 1
                self.logger.remark(f"Sent toast to session #{notified}  '{session_id}'")
                self.logger.debug(f"info: {session}")
            except requests.HTTPError:
                self.logger.debug(f"Could not notify session '{session_id}', skipping")
        self.logger.info(f"Notified {notified}/{len(controllable)} controllable client sessions")

    def fetch_library_name_to_id(self, library_name: str) -> str:
        self.logger.exclaim(f"Fetching Jellyfin library ID for '{library_name}'")
        response = self._request("GET", "/Library/VirtualFolders")
        for folder in response.json():
            if folder["Name"] == library_name:
                library_id = folder["ItemId"]
                self.logger.info(f"Found library '{library_name}' with ID '{library_id}'")
                return library_id
        raise ValueError(f"Jellyfin library '{library_name}' not found")
