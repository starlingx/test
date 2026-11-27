"""Nova instance action (server event) keywords via OpenStack SDK."""

from keywords.base_keyword import BaseKeyword
from keywords.openstack.connection.ace_openstack_connection import ACEOpenStackConnection
from keywords.openstack.resources.servers.object.server_event_list_output import ServerEventListOutput


class ServerEventKeywords(BaseKeyword):
    """Read the Nova instance actions of a server ('openstack server event list')."""

    def __init__(self, openstack_connection: ACEOpenStackConnection) -> None:
        """Initialize ServerEventKeywords.

        Args:
            openstack_connection (ACEOpenStackConnection): ACE OpenStack connection wrapper.
        """
        self.openstack_connection = openstack_connection

    def list_server_events(self, server_id: str) -> ServerEventListOutput:
        """List the instance actions of a server.

        Args:
            server_id (str): Server ID.

        Returns:
            ServerEventListOutput: The actions, oldest first.
        """
        raw_actions = [action.to_dict() for action in self.openstack_connection.get_compute().server_actions(server_id)]
        return ServerEventListOutput(raw_actions)

    def __str__(self) -> str:
        """Return string representation.

        Returns:
            str: Human-readable representation.
        """
        return "ServerEventKeywords()"
