"""Keywords for GetKubeClustersKeywords."""

from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.rest.cloud_rest_client import CloudRestClient
from keywords.cloud_platform.rest.configuration.kube_clusters.objects.kube_cluster_output import KubeClusterOutput
from keywords.cloud_platform.rest.get_rest_url_keywords import GetRestUrlKeywords


class GetKubeClustersKeywords(BaseKeyword):
    """Keywords for /kube_clusters REST API operations."""

    def __init__(self):
        """Initialize GetKubeClustersKeywords with configuration URL."""
        self.base_url = GetRestUrlKeywords().get_configuration_url()

    def get_kube_clusters(self) -> KubeClusterOutput:
        """Get Kubernetes clusters from the sysinv REST API.

        Returns:
            KubeClusterOutput: Parsed output.
        """
        response = CloudRestClient().get(f"{self.base_url}/kube_clusters")
        self.validate_success_status_code(response)
        return KubeClusterOutput(response)
