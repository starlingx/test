"""Keystone catalog service list output parsing."""

from typing import Dict, List

from keywords.openstack.resources.services.object.identity_service_object import IdentityServiceObject


class IdentityServiceListOutput:
    """Parses and provides access to a collection of IdentityServiceObjects."""

    def __init__(self, raw_services: List[Dict]) -> None:
        """Initialize IdentityServiceListOutput from raw service dicts.

        Args:
            raw_services (List[Dict]): Service dictionaries from the OpenStack SDK
                ``Service.to_dict()``.
        """
        self.services: List[IdentityServiceObject] = []
        for raw in raw_services:
            service = IdentityServiceObject()
            service.set_id(raw.get("id", ""))
            service.set_name(raw.get("name", ""))
            service.set_type(raw.get("type", ""))
            service.set_enabled(bool(raw.get("is_enabled", False)))
            self.services.append(service)

    def get_services(self) -> List[IdentityServiceObject]:
        """Get all service objects.

        Returns:
            List[IdentityServiceObject]: All services in this output.
        """
        return self.services

    def get_enabled_services(self) -> List[IdentityServiceObject]:
        """Get the enabled services.

        Returns:
            List[IdentityServiceObject]: Services whose enabled flag is set.
        """
        return [service for service in self.services if service.is_enabled()]

    def __str__(self) -> str:
        """Return string representation.

        Returns:
            str: Human-readable representation.
        """
        return f"IdentityServiceListOutput(count={len(self.services)})"
