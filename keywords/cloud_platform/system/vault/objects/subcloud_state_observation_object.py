class SubcloudStateObservationObject:
    """The states of a subcloud that its system controller reported at successive moments."""

    HEALTHY_STATE = "managed/online/complete/in-sync"

    def __init__(self):
        """Initialize an empty set of observations."""
        self.states: list[str] = []

    def add(self, management: str, availability: str, deploy_status: str, sync: str) -> None:
        """Record one observation of the subcloud.

        Args:
            management (str): The management state, for example "managed".
            availability (str): The availability, for example "online".
            deploy_status (str): The deploy status, for example "complete".
            sync (str): The sync status, for example "in-sync".
        """
        self.states.append(f"{management}/{availability}/{deploy_status}/{sync}")

    def get_count(self) -> int:
        """Get the number of observations.

        Returns:
            int: The number of recorded observations.
        """
        return len(self.states)

    def get_unhealthy_states(self) -> list[str]:
        """Get the distinct observed states that are not the healthy state.

        Returns:
            list[str]: The sorted states other than managed, online, complete and in-sync; empty if the subcloud was healthy every time.
        """
        return sorted({state for state in self.states if state != self.HEALTHY_STATE})
