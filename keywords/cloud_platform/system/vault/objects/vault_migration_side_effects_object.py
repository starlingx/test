class VaultMigrationSideEffectsObject:
    """Snapshot of what a Vault to OpenBao migration run leaves in the cluster."""

    def __init__(self, migrator_pod_names: list[str], openbao_namespace_present: bool, openbao_pvc_names: list[str], vault_pvcs: list[tuple[str, str, str]]):
        """Initialize the snapshot.

        Args:
            migrator_pod_names (list[str]): Names of the migrator pods found in any namespace.
            openbao_namespace_present (bool): Whether the OpenBao namespace exists.
            openbao_pvc_names (list[str]): Names of the PVCs in the OpenBao namespace.
            vault_pvcs (list[tuple[str, str, str]]): The Vault PVCs as sorted (name, status, volume) tuples.
        """
        self.migrator_pod_names = migrator_pod_names
        self.openbao_namespace_present = openbao_namespace_present
        self.openbao_pvc_names = openbao_pvc_names
        self.vault_pvcs = vault_pvcs

    def get_migrator_pod_names(self) -> list[str]:
        """Get the migrator pod names.

        Returns:
            list[str]: Names of the migrator pods found in any namespace.
        """
        return self.migrator_pod_names

    def is_openbao_namespace_present(self) -> bool:
        """Check whether the OpenBao namespace exists.

        Returns:
            bool: True if the OpenBao namespace exists.
        """
        return self.openbao_namespace_present

    def get_openbao_pvc_names(self) -> list[str]:
        """Get the names of the PVCs in the OpenBao namespace.

        Returns:
            list[str]: The PVC names.
        """
        return self.openbao_pvc_names

    def get_vault_pvcs(self) -> list[tuple[str, str, str]]:
        """Get the Vault PVCs.

        Returns:
            list[tuple[str, str, str]]: Sorted (name, status, volume) tuples, one per Vault PVC.
        """
        return self.vault_pvcs
