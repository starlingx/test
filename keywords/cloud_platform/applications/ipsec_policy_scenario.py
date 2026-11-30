"""One owned traffic scenario with its recovery callbacks."""

from collections.abc import Callable

from keywords.cloud_platform.applications.ipsec_policy_traffic_keywords import IPsecPolicyTrafficKeywords


class IPsecPolicyScenario:
    """Hold a traffic fixture together with the cleanup it must run."""

    def __init__(self, traffic: IPsecPolicyTrafficKeywords):
        """Create a scenario for one traffic fixture.

        Args:
            traffic (IPsecPolicyTrafficKeywords): Fixture keywords owning this scenario's resources.
        """
        self.traffic = traffic
        self.pending_cleanup = []

    def get_traffic(self) -> IPsecPolicyTrafficKeywords:
        """Return the fixture keywords.

        Returns:
            IPsecPolicyTrafficKeywords: Fixture keywords owning this scenario's resources.
        """
        return self.traffic

    def get_pending_cleanup(self) -> list[Callable[[], None]]:
        """Return the live list of cleanup callbacks, oldest first.

        Returns:
            list[Callable[[], None]]: Callbacks still to run.
        """
        return self.pending_cleanup

    def __str__(self) -> str:
        """Describe the scenario for logs.

        Returns:
            str: Run identity and the number of cleanup steps still pending.
        """
        return f"scenario {self.traffic.get_state_keywords().get_run_id()} with {len(self.pending_cleanup)} pending cleanup steps"
