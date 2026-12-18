"""Nova instance actions (server events) of one server."""

from typing import List

from keywords.openstack.resources.servers.object.server_event_object import ServerEventObject

# Actions that change the host a server runs on, or rebuild its disk.
MOVE_ACTIONS = ["evacuate", "migrate", "live-migration", "resize", "rebuild"]


class ServerEventListOutput:
    """Nova instance actions of one server, oldest first.

    To find what happened to a server after some point (e.g. a failure), take
    the start time of its newest action before that point with
    get_latest_start_time(), then read the actions after it with the *_after
    methods. Both times come from Nova, so no clock comparison is needed.
    """

    def __init__(self, raw_actions: List[dict]) -> None:
        """Parse the actions.

        Args:
            raw_actions (List[dict]): Instance actions as SDK dicts, with
                'action', 'request_id', 'user_id', 'project_id', 'start_time'
                and 'message' keys.
        """
        self.events: List[ServerEventObject] = []
        for raw in raw_actions:
            event = ServerEventObject()
            event.set_action(raw.get("action"))
            event.set_request_id(raw.get("request_id"))
            event.set_user_id(raw.get("user_id"))
            event.set_project_id(raw.get("project_id"))
            event.set_start_time(raw.get("start_time") or "")
            event.set_message(raw.get("message"))
            self.events.append(event)
        self.events.sort(key=lambda event: event.get_start_time())

    def get_events(self) -> List[ServerEventObject]:
        """Get every action, oldest first.

        Returns:
            List[ServerEventObject]: Actions.
        """
        return self.events

    def get_latest_start_time(self) -> str:
        """Get the start time of the newest action.

        Returns:
            str: ISO time as Nova returns it, or '' when the server has no action.
        """
        return self.events[-1].get_start_time() if self.events else ""

    def get_events_after(self, start_time: str) -> List[ServerEventObject]:
        """Get the actions that started after a time.

        Args:
            start_time (str): ISO time in Nova's format, normally from get_latest_start_time().

        Returns:
            List[ServerEventObject]: Actions strictly after the time, oldest first.
        """
        return [event for event in self.events if event.get_start_time() > start_time]

    def get_action_names_after(self, start_time: str) -> List[str]:
        """Get the names of the actions that started after a time.

        Args:
            start_time (str): ISO time in Nova's format.

        Returns:
            List[str]: Action names, oldest first, e.g. ['stop', 'start'].
        """
        return [event.get_action() for event in self.get_events_after(start_time)]

    def get_user_ids_after(self, start_time: str) -> List[str]:
        """Get the user of each action after a time, oldest first.

        Args:
            start_time (str): ISO time in Nova's format.

        Returns:
            List[str]: Keystone user IDs; None for an action Nova issued itself.
        """
        return [event.get_user_id() for event in self.get_events_after(start_time)]

    def get_move_events_after(self, start_time: str) -> List[ServerEventObject]:
        """Get the actions after a time that moved or rebuilt the server.

        Args:
            start_time (str): ISO time in Nova's format.

        Returns:
            List[ServerEventObject]: Evacuate, migrate, live-migration, resize and rebuild actions.
        """
        return [event for event in self.get_events_after(start_time) if event.get_action() in MOVE_ACTIONS]

    def get_events_by_action(self, action: str) -> List[ServerEventObject]:
        """Get the actions with one name.

        Args:
            action (str): Action name, e.g. 'evacuate'.

        Returns:
            List[ServerEventObject]: Matching actions, oldest first.
        """
        return [event for event in self.events if event.get_action() == action]

    def is_action_present(self, action: str) -> bool:
        """Check whether the server has an action with this name.

        Args:
            action (str): Action name.

        Returns:
            bool: True if at least one action has this name.
        """
        return len(self.get_events_by_action(action)) > 0

    def __str__(self) -> str:
        """Return the actions, one per line.

        Returns:
            str: Actions, oldest first.
        """
        return "ServerEventListOutput[\n  " + "\n  ".join(str(event) for event in self.events) + "\n]"
