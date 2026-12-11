"""Object class for KubeClusterObject."""

from typing import Optional


class KubeClusterObject:
    """Represents one entry of the sysinv /kube_clusters REST API response."""

    def __init__(self):
        """Initialize KubeClusterObject."""
        self.cluster_name: Optional[str] = None
        self.cluster_version: Optional[str] = None
        self.cluster_api_endpoint: Optional[str] = None
        self.cluster_ca_cert: Optional[str] = None
        self.admin_client_cert: Optional[str] = None
        self.admin_client_key: Optional[str] = None
        self.admin_user: Optional[str] = None
        self.admin_token: Optional[str] = None

    def set_cluster_name(self, cluster_name: Optional[str]) -> None:
        """Set cluster name.

        Args:
            cluster_name (Optional[str]): The cluster name.
        """
        self.cluster_name = cluster_name

    def get_cluster_name(self) -> Optional[str]:
        """Get cluster name.

        Returns:
            Optional[str]: The cluster name.
        """
        return self.cluster_name

    def set_cluster_version(self, cluster_version: Optional[str]) -> None:
        """Set cluster version.

        Args:
            cluster_version (Optional[str]): The Kubernetes version.
        """
        self.cluster_version = cluster_version

    def get_cluster_version(self) -> Optional[str]:
        """Get cluster version.

        Returns:
            Optional[str]: The Kubernetes version.
        """
        return self.cluster_version

    def set_cluster_api_endpoint(self, cluster_api_endpoint: Optional[str]) -> None:
        """Set cluster API endpoint.

        Args:
            cluster_api_endpoint (Optional[str]): The Kubernetes API endpoint URL.
        """
        self.cluster_api_endpoint = cluster_api_endpoint

    def get_cluster_api_endpoint(self) -> Optional[str]:
        """Get cluster API endpoint.

        Returns:
            Optional[str]: The Kubernetes API endpoint URL.
        """
        return self.cluster_api_endpoint

    def set_cluster_ca_cert(self, cluster_ca_cert: Optional[str]) -> None:
        """Set cluster CA certificate.

        Args:
            cluster_ca_cert (Optional[str]): The cluster CA certificate (PEM).
        """
        self.cluster_ca_cert = cluster_ca_cert

    def get_cluster_ca_cert(self) -> Optional[str]:
        """Get cluster CA certificate.

        Returns:
            Optional[str]: The cluster CA certificate (PEM).
        """
        return self.cluster_ca_cert

    def set_admin_client_cert(self, admin_client_cert: Optional[str]) -> None:
        """Set admin client certificate.

        Args:
            admin_client_cert (Optional[str]): The admin client certificate (PEM).
        """
        self.admin_client_cert = admin_client_cert

    def get_admin_client_cert(self) -> Optional[str]:
        """Get admin client certificate.

        Returns:
            Optional[str]: The admin client certificate (PEM).
        """
        return self.admin_client_cert

    def set_admin_client_key(self, admin_client_key: Optional[str]) -> None:
        """Set admin client private key.

        Args:
            admin_client_key (Optional[str]): The admin client private key (PEM).
        """
        self.admin_client_key = admin_client_key

    def get_admin_client_key(self) -> Optional[str]:
        """Get admin client private key.

        Returns:
            Optional[str]: The admin client private key (PEM).
        """
        return self.admin_client_key

    def set_admin_user(self, admin_user: Optional[str]) -> None:
        """Set admin user.

        Args:
            admin_user (Optional[str]): The Kubernetes admin user name.
        """
        self.admin_user = admin_user

    def get_admin_user(self) -> Optional[str]:
        """Get admin user.

        Returns:
            Optional[str]: The Kubernetes admin user name.
        """
        return self.admin_user

    def set_admin_token(self, admin_token: Optional[str]) -> None:
        """Set admin token.

        Args:
            admin_token (Optional[str]): The Kubernetes admin token, None when not issued.
        """
        self.admin_token = admin_token

    def get_admin_token(self) -> Optional[str]:
        """Get admin token.

        Returns:
            Optional[str]: The Kubernetes admin token, None when not issued.
        """
        return self.admin_token

    def __str__(self) -> str:
        """Return a human-readable summary that leaves out certificates, keys and tokens.

        Returns:
            str: Summary of the cluster.
        """
        return f"KubeClusterObject(cluster_name='{self.cluster_name}', cluster_version='{self.cluster_version}', cluster_api_endpoint='{self.cluster_api_endpoint}', admin_user='{self.admin_user}')"
