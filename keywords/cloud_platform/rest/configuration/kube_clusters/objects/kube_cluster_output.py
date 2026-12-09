"""Output class for KubeClusterOutput."""

from typing import List

from framework.rest.rest_response import RestResponse
from keywords.cloud_platform.rest.configuration.kube_clusters.objects.kube_cluster_object import KubeClusterObject


class KubeClusterOutput:
    """Parses the sysinv /kube_clusters REST API response into KubeClusterObject list."""

    def __init__(self, response: RestResponse):
        """Initialize KubeClusterOutput from REST response.

        Args:
            response (RestResponse): The REST response.
        """
        self.kube_clusters: List[KubeClusterObject] = []
        for item in response.get_json_content().get("kube_clusters", []):
            kube_cluster = KubeClusterObject()
            kube_cluster.set_cluster_name(item.get("cluster_name"))
            kube_cluster.set_cluster_version(item.get("cluster_version"))
            kube_cluster.set_cluster_api_endpoint(item.get("cluster_api_endpoint"))
            kube_cluster.set_cluster_ca_cert(item.get("cluster_ca_cert"))
            kube_cluster.set_admin_client_cert(item.get("admin_client_cert"))
            kube_cluster.set_admin_client_key(item.get("admin_client_key"))
            kube_cluster.set_admin_user(item.get("admin_user"))
            kube_cluster.set_admin_token(item.get("admin_token"))
            self.kube_clusters.append(kube_cluster)

    def get_kube_clusters(self) -> List[KubeClusterObject]:
        """Get all Kubernetes clusters.

        Returns:
            List[KubeClusterObject]: List of KubeClusterObject instances.
        """
        return self.kube_clusters

    def is_kube_cluster(self, cluster_name: str) -> bool:
        """Check whether a Kubernetes cluster exists.

        Args:
            cluster_name (str): The cluster name.

        Returns:
            bool: True if a cluster with that name exists.
        """
        return any(kube_cluster.get_cluster_name() == cluster_name for kube_cluster in self.kube_clusters)

    def get_kube_cluster_by_name(self, cluster_name: str) -> KubeClusterObject:
        """Get a Kubernetes cluster by name.

        Args:
            cluster_name (str): The cluster name.

        Returns:
            KubeClusterObject: The matching cluster.

        Raises:
            ValueError: If no cluster has that name.
        """
        for kube_cluster in self.kube_clusters:
            if kube_cluster.get_cluster_name() == cluster_name:
                return kube_cluster
        raise ValueError(f"Kubernetes cluster '{cluster_name}' not found. Available: {[kube_cluster.get_cluster_name() for kube_cluster in self.kube_clusters]}")
