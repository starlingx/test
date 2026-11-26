"""Keystone catalog endpoint list output parsing."""

from typing import Dict, List

from keywords.openstack.resources.services.object.identity_endpoint_object import IdentityEndpointObject


class IdentityEndpointListOutput:
    """Parses and provides access to a collection of IdentityEndpointObjects."""

    def __init__(self, raw_endpoints: List[Dict]) -> None:
        """Initialize IdentityEndpointListOutput from raw endpoint dicts.

        Args:
            raw_endpoints (List[Dict]): Endpoint dictionaries from the OpenStack SDK
                ``Endpoint.to_dict()``.
        """
        self.endpoints: List[IdentityEndpointObject] = []
        for raw in raw_endpoints:
            endpoint = IdentityEndpointObject()
            endpoint.set_id(raw.get("id", ""))
            endpoint.set_service_id(raw.get("service_id", ""))
            endpoint.set_interface(raw.get("interface", ""))
            endpoint.set_region_id(raw.get("region_id", ""))
            endpoint.set_url(raw.get("url", ""))
            endpoint.set_enabled(bool(raw.get("is_enabled", False)))
            self.endpoints.append(endpoint)

    def get_endpoints(self) -> List[IdentityEndpointObject]:
        """Get all endpoint objects.

        Returns:
            List[IdentityEndpointObject]: All endpoints in this output.
        """
        return self.endpoints

    def get_enabled_interfaces(self) -> List[str]:
        """Get the interfaces that have an enabled endpoint, sorted.

        Returns:
            List[str]: Sorted unique interfaces, e.g. ['admin', 'internal', 'public'].
        """
        return sorted({endpoint.get_interface() for endpoint in self.endpoints if endpoint.is_enabled()})

    def __str__(self) -> str:
        """Return string representation.

        Returns:
            str: Human-readable representation.
        """
        return f"IdentityEndpointListOutput(count={len(self.endpoints)})"
