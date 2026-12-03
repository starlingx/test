"""Keywords for dcmanager subcloud REST API operations."""

import json

from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.rest.cloud_rest_client import CloudRestClient
from keywords.cloud_platform.rest.get_rest_url_keywords import GetRestUrlKeywords


class GetSubcloudKeywords(BaseKeyword):
    """Keywords for dcmanager subcloud REST API operations."""

    def __init__(self):
        """Initialize GetSubcloudKeywords with the dcmanager base URL."""
        self.dc_base_url = GetRestUrlKeywords().get_dc_url()

    def has_install_values(self, subcloud_name: str) -> bool:
        """Check whether dcmanager has install values stored for a subcloud.

        The CLI does not show install values, so the REST API is used. Only the
        result is returned: the install values hold the BMC password.

        Args:
            subcloud_name (str): Name of the subcloud.

        Returns:
            bool: True if the subcloud has install values, False otherwise.
        """
        response = CloudRestClient().get(f"{self.dc_base_url}/v1.0/subclouds/{subcloud_name}")
        self.validate_success_status_code(response)
        data_install = response.get_json_content().get("data_install")
        if not data_install:
            return False
        return bool(json.loads(data_install))
