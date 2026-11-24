class RunningPodSnapshotObject:
    """Running pods at one point in time, grouped by namespace and owner.

    Pod names change when a workload is respun, so pods are grouped by "<namespace>/<owner prefix>"
    (see RunningPodRecoveryKeywords.get_running_pod_snapshot) and the number of Running pods per group is kept.
    Two snapshots can then be compared to see which owners lost or gained Running pods.
    """

    def __init__(self, owner_counts: dict[str, int]):
        """Constructor.

        Args:
            owner_counts (dict[str, int]): Number of Running pods per "<namespace>/<owner prefix>".
        """
        self.owner_counts = owner_counts

    def get_owner_counts(self) -> dict[str, int]:
        """Get the number of Running pods per owner.

        Returns:
            dict[str, int]: Running pod count per "<namespace>/<owner prefix>".
        """
        return self.owner_counts

    def get_running_count(self) -> int:
        """Get the total number of Running pods.

        Returns:
            int: Total Running pods in the snapshot.
        """
        return sum(self.owner_counts.values())

    def get_missing_owners_versus(self, baseline: "RunningPodSnapshotObject") -> list[str]:
        """Get the owners that have fewer Running pods than in the baseline.

        Args:
            baseline (RunningPodSnapshotObject): Snapshot taken before the operation.

        Returns:
            list[str]: Descriptions such as "kube-system/coredns (baseline 2, now 1)".
        """
        missing_owners = []
        for owner, baseline_count in baseline.get_owner_counts().items():
            current_count = self.owner_counts.get(owner, 0)
            if current_count < baseline_count:
                missing_owners.append(f"{owner} (baseline {baseline_count}, now {current_count})")
        return missing_owners

    def get_added_owners_versus(self, baseline: "RunningPodSnapshotObject") -> list[str]:
        """Get the owners that have more Running pods than in the baseline.

        Args:
            baseline (RunningPodSnapshotObject): Snapshot taken before the operation.

        Returns:
            list[str]: Descriptions such as "default/new-app (baseline 0, now 1)".
        """
        added_owners = []
        baseline_counts = baseline.get_owner_counts()
        for owner, current_count in self.owner_counts.items():
            baseline_count = baseline_counts.get(owner, 0)
            if current_count > baseline_count:
                added_owners.append(f"{owner} (baseline {baseline_count}, now {current_count})")
        return added_owners

    def __str__(self) -> str:
        """Get a readable description of the snapshot.

        Returns:
            str: Total Running pods and number of owners.
        """
        return f"RunningPodSnapshotObject(running={self.get_running_count()}, owners={len(self.owner_counts)})"
