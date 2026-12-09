class VaultMigrationDataObject:
    """What a secret store holds that the migration must carry over: mounts, policies, auth methods, secrets and a Kubernetes auth role."""

    def __init__(self, mounts: list[str], policies: list[str], auth_methods: list[str], policy_body: str, secrets: dict[str, dict[str, str]], role: dict[str, list[str]], kubernetes_host: str):
        """Initialize the data object.

        Args:
            mounts (list[str]): The secret engine mount paths.
            policies (list[str]): The policy names.
            auth_methods (list[str]): The auth method paths.
            policy_body (str): The body of the seeded policy.
            secrets (dict[str, dict[str, str]]): The seeded secrets, keyed by path.
            role (dict[str, list[str]]): The seeded Kubernetes auth role: service accounts, namespaces and policies.
            kubernetes_host (str): The Kubernetes API address in the Kubernetes auth config.
        """
        self.mounts = sorted(mounts)
        self.policies = sorted(policies)
        self.auth_methods = sorted(auth_methods)
        self.policy_body = policy_body.strip()
        self.secrets = secrets
        self.role = role
        self.kubernetes_host = kubernetes_host

    def get_mounts(self) -> list[str]:
        """Get the secret engine mount paths.

        Returns:
            list[str]: The sorted mount paths.
        """
        return self.mounts

    def get_policies(self) -> list[str]:
        """Get the policy names.

        Returns:
            list[str]: The sorted policy names.
        """
        return self.policies

    def get_secrets(self) -> dict[str, dict[str, str]]:
        """Get the seeded secrets that were read.

        Returns:
            dict[str, dict[str, str]]: The secret data, keyed by path.
        """
        return self.secrets

    def get_differences_from(self, migrated: "VaultMigrationDataObject") -> list[str]:
        """List what this data has that the migrated data lacks or holds differently.

        The migrated store may hold more than this one, for example built-in policies,
        so only what this data has is checked. The descriptions name the item, never a value.

        Args:
            migrated (VaultMigrationDataObject): The data read from the migrated store.

        Returns:
            list[str]: One description per item that is missing or different; empty when everything was carried over.
        """
        differences = [f"mount {mount} is missing" for mount in self.mounts if mount not in migrated.mounts]
        differences += [f"policy {policy} is missing" for policy in self.policies if policy not in migrated.policies]
        differences += [f"auth method {method} is missing" for method in self.auth_methods if method not in migrated.auth_methods]
        if self.policy_body != migrated.policy_body:
            differences.append("the seeded policy body differs")
        for path, data in self.secrets.items():
            if path not in migrated.secrets:
                differences.append(f"secret {path} is missing")
            elif migrated.secrets[path] != data:
                differences.append(f"secret {path} differs")
        if self.role != migrated.role:
            differences.append("the Kubernetes auth role differs")
        if self.kubernetes_host != migrated.kubernetes_host:
            differences.append("the Kubernetes auth config differs")
        return differences
