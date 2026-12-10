"""Parser for 'etcdctl endpoint health -w json'."""

import json
from typing import List

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.system.kubernetes.object.etcd_endpoint_health_object import EtcdEndpointHealthObject


class EtcdEndpointHealthOutput:
    """Parsed etcd endpoint health."""

    def __init__(self, etcdctl_output: List[str]) -> None:
        """Constructor.

        Args:
            etcdctl_output (List[str]): Output lines of the command.

        Raises:
            KeywordException: If no JSON result is present.
        """
        json_lines = [line.strip() for line in etcdctl_output if line.strip().startswith("[") and '"endpoint"' in line]
        if not json_lines:
            raise KeywordException(f"No etcd endpoint health in output: {etcdctl_output}")
        results = json.loads(json_lines[-1])
        self.endpoints = [EtcdEndpointHealthObject(result["endpoint"], result["health"]) for result in results]

    def get_endpoints(self) -> List[EtcdEndpointHealthObject]:
        """Getter for all endpoint results.

        Returns:
            List[EtcdEndpointHealthObject]: All results.
        """
        return self.endpoints

    def get_healthy_count(self) -> int:
        """Count the healthy endpoints.

        Returns:
            int: Number of healthy endpoints.
        """
        return len([endpoint for endpoint in self.endpoints if endpoint.is_healthy()])
