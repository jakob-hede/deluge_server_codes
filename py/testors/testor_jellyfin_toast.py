#!/usr/bin/env python3
"""Reaches the live Jellyfin and may put a real message on its open clients: a testor, run by hand, never as part of the tests.

With no argument it does what the hook does and nothing more: the real JellyfinCommunicator's own notify_clients_refresh,
through its own _request and header, and says whether the toast was sent as the hook sends it.
With --probe it asks Jellyfin around the hook instead: the version, two header forms on GET /Sessions, every session's
capabilities, and a test message to each session that reports remote control or lists DisplayMessage.
The API key goes into a request's headers and nowhere else: a form is printed by its name, a call by its HTTP status.
"""
import argparse
import logging
import re
from enum import Enum

import import_helpor  # noqa NEEDED!!!
import requests

from executin.jellyfin_communicator import JellyfinCommunicator


class LineRecordor(logging.Handler):
    """Records every line the communicator's loggor is given, so the notified count is read without touching it."""

    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


class Testor:
    class AuthForm(Enum):
        LEGACY = 'X-Emby-Token, the legacy token header'
        MEDIABROWSER = 'Authorization: MediaBrowser Token="<key>"'

    # the hook's method fixes the text around these two: "'<library>' library has been refreshed due to '<title>'"
    hook_library_name: str = 'testor_jellyfin_toast.py'
    hook_title: str = 'a test, no library was refreshed'
    notified_line = re.compile(r'^Notified (\d+)/(\d+) controllable client sessions$')

    probe_header: str = 'testor'
    probe_text: str = 'A test message from testor_jellyfin_toast.py; no library was refreshed.'

    def __init__(self, argv: list[str] | None = None):
        super().__init__()
        parser = argparse.ArgumentParser(prog='testor_jellyfin_toast.py', description=__doc__.splitlines()[0])
        parser.add_argument('--probe', action='store_true',
                            help='ask Jellyfin around the hook: two header forms, every session, a test message')
        self._parsed_args = parser.parse_args(argv)
        self.communicator = JellyfinCommunicator()
        self.server_url: str = self.communicator.server_url

    @property
    def is_probe(self) -> bool:
        return self._parsed_args.probe

    def executize(self) -> None:
        print('Testor.executize...')
        print(f'server: {self.server_url}')
        if self.is_probe:
            self.probize()
        else:
            self.hookize()

    # --- the default: the hook's own call

    def hookize(self) -> None:
        print(f'mode: the hook\'s own call, notify_clients_refresh({self.hook_library_name!r}, {self.hook_title!r})')
        recordor = LineRecordor()
        self.communicator.logger.addHandler(recordor)
        is_returned = False
        try:
            self.communicator.notify_clients_refresh(self.hook_library_name, self.hook_title)
            is_returned = True
            print('notify_clients_refresh returned')
        except Exception as exc:
            print(f'notify_clients_refresh raised {type(exc).__name__}: {exc}')
            print(f'refresh_library would swallow this as: toast skipped: {type(exc).__name__}: {exc}')
        finally:
            self.communicator.logger.removeHandler(recordor)
        notified = 0
        for line in recordor.lines:
            match = self.notified_line.match(line)
            if match:
                notified = int(match.group(1))
                print(f'notified, from the communicator\'s own line: {match.group(1)}/{match.group(2)}')
        print('TOAST SENT AS THE HOOK SENDS IT' if is_returned and notified >= 1 else 'TOAST NOT SENT')

    # --- --probe: around the hook

    def headers(self, form: 'Testor.AuthForm') -> dict[str, str]:
        # built per call and handed to requests alone, so no printed value ever holds the key
        api_key = self.communicator.api_key
        if form is Testor.AuthForm.LEGACY:
            return {'X-Emby-Token': api_key}
        return {'Authorization': f'MediaBrowser Token="{api_key}"'}

    def request(self, method: str, path: str, form: 'Testor.AuthForm | None' = None,
                json: dict | None = None) -> requests.Response:
        headers = self.headers(form) if form is not None else {}
        return requests.request(method, f'{self.server_url}{path}', headers=headers, json=json, timeout=30)

    @staticmethod
    def supported_commands(session: dict) -> list[str]:
        # SupportedCommands sits on the session itself and inside its Capabilities, as the server version has it
        capabilities = session.get('Capabilities') or {}
        return [*(session.get('SupportedCommands') or []), *(capabilities.get('SupportedCommands') or [])]

    def versionize(self) -> None:
        try:
            response = self.request('GET', '/System/Info/Public')
            version = response.json().get('Version') if response.ok else None
            print(f'GET /System/Info/Public, no key: HTTP {response.status_code}  version {version!r}')
        except Exception as exc:
            print(f'GET /System/Info/Public, no key: failed, {type(exc).__name__}: {exc}')

    def sessionize(self) -> tuple['Testor.AuthForm | None', list[dict]]:
        # both forms tried, each printing its name and status; the first that answers 200 reads the sessions
        answering_form: Testor.AuthForm | None = None
        sessions: list[dict] = []
        for form in Testor.AuthForm:
            try:
                response = self.request('GET', '/Sessions', form)
                print(f'GET /Sessions with {form.value}: HTTP {response.status_code}')
                if response.status_code == 200 and answering_form is None:
                    sessions = response.json()
                    answering_form = form
            except Exception as exc:
                print(f'GET /Sessions with {form.value}: failed, {type(exc).__name__}: {exc}')
        return answering_form, sessions

    def messagize(self, form: 'Testor.AuthForm', index: int, session_id: str) -> bool:
        try:
            response = self.request('POST', f'/Sessions/{session_id}/Message', form,
                                    json={'Header': self.probe_header, 'Text': self.probe_text})
            if response.ok:
                print(f'POST /Sessions/<session {index}>/Message: HTTP {response.status_code}, accepted')
                return True
            print(f'POST /Sessions/<session {index}>/Message: HTTP {response.status_code}, refused: '
                  f'{response.text.strip()!r}')
        except Exception as exc:
            print(f'POST /Sessions/<session {index}>/Message: failed, {type(exc).__name__}: {exc}')
        return False

    def probize(self) -> None:
        print('mode: --probe, around the hook')
        self.versionize()
        form, sessions = self.sessionize()
        if form is None:
            print('no form answered 200: no session read, no message sent')
            print('messages accepted: 0/0')
            return
        print(f'sessions, read with {form.value}: {len(sessions)}')
        # a session could take a message if it reports remote control, which the communicator asks, or lists DisplayMessage
        takers: list[tuple[int, str]] = []
        for index, session in enumerate(sessions, start=1):
            is_remote = bool(session.get('SupportsRemoteControl', False))
            is_display = 'DisplayMessage' in self.supported_commands(session)
            print(f'session {index}: client {session.get("Client")!r}  device {session.get("DeviceName")!r}  '
                  f'SupportsRemoteControl {is_remote}  DisplayMessage {is_display}')
            session_id = session.get('Id')
            if (is_remote or is_display) and session_id:
                takers.append((index, session_id))
        accepted = sum(self.messagize(form, index, session_id) for index, session_id in takers)
        print(f'messages accepted: {accepted}/{len(takers)}')


def main():
    testor = Testor()
    testor.executize()


if __name__ == '__main__':
    main()
