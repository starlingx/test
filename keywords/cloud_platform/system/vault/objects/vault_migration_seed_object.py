class VaultMigrationSeedObject:
    """The known data that a migration test stores in Vault and expects to find in OpenBao."""

    def __init__(self):
        """Initialize the seed with fixed, non-sensitive test data."""
        self.secrets = {
            "migtest/alpha": {"username": "pvtest", "value": "alpha-value-1"},
            "migtest/beta": {"label": "second", "value": "beta-value-2"},
            "migtest/nested/gamma": {"value": "gamma-value-3"},
        }
        self.policy_name = "migtest-policy"
        self.policy_body = 'path "secret/data/migtest/*" { capabilities = ["read"] }'
        self.role_name = "migtest-role"
        self.service_account = "migtest"
        self.service_account_namespace = "pvtest"
        self.kubernetes_host = "https://kubernetes.default.svc:443"

    def get_seed_commands(self, cli: str, kv_mount: str, auth_method: str, policy_file: str) -> list[str]:
        """Build the CLI commands that store the seed data, in the order they must run.

        Args:
            cli (str): The CLI name, "vault" or "bao".
            kv_mount (str): The KV v2 mount path to create.
            auth_method (str): The Kubernetes auth method path.
            policy_file (str): Path of the file that holds the policy body in the server pod.

        Returns:
            list[str]: The commands. None of them contains a single quote or a shell redirection.
        """
        commands = [f"{cli} secrets enable -path={kv_mount} kv-v2"]
        for path, data in self.secrets.items():
            pairs = " ".join(f"{key}={value}" for key, value in data.items())
            commands.append(f"{cli} kv put {kv_mount}/{path} {pairs}")
        commands.append(f"{cli} policy write {self.policy_name} {policy_file}")
        commands.append(f"{cli} auth enable {auth_method}")
        commands.append(f"{cli} write auth/{auth_method}/config kubernetes_host={self.kubernetes_host}")
        commands.append(f"{cli} write auth/{auth_method}/role/{self.role_name} bound_service_account_names={self.service_account} bound_service_account_namespaces={self.service_account_namespace} policies={self.policy_name} ttl=24h")
        return commands

    def get_secrets(self) -> dict[str, dict[str, str]]:
        """Get the secrets, keyed by their path under the KV mount.

        Returns:
            dict[str, dict[str, str]]: The secret data for each path.
        """
        return self.secrets

    def get_policy_name(self) -> str:
        """Get the policy name.

        Returns:
            str: The policy name.
        """
        return self.policy_name

    def get_policy_body(self) -> str:
        """Get the policy body.

        Returns:
            str: The policy in HCL.
        """
        return self.policy_body

    def get_role_name(self) -> str:
        """Get the Kubernetes auth role name.

        Returns:
            str: The role name.
        """
        return self.role_name

    def get_service_account(self) -> str:
        """Get the service account the role is bound to.

        Returns:
            str: The service account name.
        """
        return self.service_account

    def get_service_account_namespace(self) -> str:
        """Get the namespace of the service account the role is bound to.

        Returns:
            str: The namespace.
        """
        return self.service_account_namespace

    def get_kubernetes_host(self) -> str:
        """Get the Kubernetes API address stored in the Kubernetes auth config.

        Returns:
            str: The Kubernetes API address.
        """
        return self.kubernetes_host
