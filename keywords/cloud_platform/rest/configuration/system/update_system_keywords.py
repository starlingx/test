"""Keywords for updating the system through the configuration REST API."""

from framework.rest.rest_response import RestResponse
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.rest.cloud_rest_client import CloudRestClient
from keywords.cloud_platform.rest.get_rest_url_keywords import GetRestUrlKeywords


class UpdateSystemKeywords(BaseKeyword):
    """Keywords for the PATCH /isystems requests."""

    def __init__(self) -> None:
        """Initialize with the configuration URL."""
        self.configuration_base_url = GetRestUrlKeywords().get_configuration_url()

    def patch_system_mode(self, system_uuid: str, system_mode: str) -> RestResponse:
        """Request a system mode change.

        The status code is not validated so that callers can check a rejection.

        Args:
            system_uuid (str): UUID of the system.
            system_mode (str): Requested system mode.

        Returns:
            RestResponse: The response from the PATCH request.
        """
        patch = [{"op": "replace", "path": "/system_mode", "value": system_mode}]
        return CloudRestClient().patch(f"{self.configuration_base_url}/isystems/{system_uuid}", data=patch)
