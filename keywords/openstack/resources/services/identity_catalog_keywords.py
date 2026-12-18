"""Keystone service catalog keywords via OpenStack SDK."""

from typing import Optional

from keywords.base_keyword import BaseKeyword
from keywords.openstack.connection.ace_openstack_connection import ACEOpenStackConnection
from keywords.openstack.resources.services.object.identity_endpoint_list_output import IdentityEndpointListOutput
from keywords.openstack.resources.services.object.identity_service_list_output import IdentityServiceListOutput


class IdentityCatalogKeywords(BaseKeyword):
    """Read the services and endpoints registered in the Keystone catalog."""

    def __init__(self, openstack_connection: ACEOpenStackConnection) -> None:
        """Initialize IdentityCatalogKeywords.

        Args:
            openstack_connection (ACEOpenStackConnection): ACE OpenStack connection wrapper.
        """
        self.openstack_connection = openstack_connection

    def list_services(self, service_type: Optional[str] = None) -> IdentityServiceListOutput:
        """List the services in the Keystone catalog.

        Args:
            service_type (Optional[str]): Only return services of this type
                (e.g. 'compute'). All services are returned when None.

        Returns:
            IdentityServiceListOutput: Parsed service collection.
        """
        query = {"type": service_type} if service_type else {}
        raw_services = [service.to_dict() for service in self.openstack_connection.get_identity().services(**query)]
        return IdentityServiceListOutput(raw_services)

    def list_endpoints(self, service_id: str) -> IdentityEndpointListOutput:
        """List the endpoints registered for one service.

        Args:
            service_id (str): ID of the service whose endpoints are listed.

        Returns:
            IdentityEndpointListOutput: Parsed endpoint collection.
        """
        raw_endpoints = [endpoint.to_dict() for endpoint in self.openstack_connection.get_identity().endpoints(service_id=service_id)]
        return IdentityEndpointListOutput(raw_endpoints)

    def __str__(self) -> str:
        """Return string representation.

        Returns:
            str: Human-readable representation.
        """
        return "IdentityCatalogKeywords()"
