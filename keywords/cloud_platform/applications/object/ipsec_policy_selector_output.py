"""Selectors of one Service as seen in each place the operator publishes them."""

import re

from keywords.cloud_platform.applications.object.ipsec_policy_configuration_output import IPsecPolicyConfigurationOutput

ENDPOINT_SELECTOR = re.compile(r"(?P<address>[^\[\s]+)\[(?P<protocol>tcp|udp)/(?P<port>\d+)\]")


class IPsecPolicySelectorOutput:
    """Hold what the ConfigMap, the generated file and the loaded connections say about one Service."""

    def __init__(self, service_name: str, configuration: IPsecPolicyConfigurationOutput, configuration_text: str, loaded_text: str):
        """Capture one node's readings for one Service.

        Args:
            service_name (str): Name of the Service the policy selects.
            configuration (IPsecPolicyConfigurationOutput): Per-node ConfigMap content.
            configuration_text (str): Generated swanctl configuration file on the node.
            loaded_text (str): Output of the loaded connections listing on the node.
        """
        self.service_name = service_name
        self.configuration_text = configuration_text
        self.loaded_text = loaded_text
        self.children = {}
        for connection in configuration.get_connections():
            for name, child in (connection.get("Children") or {}).items():
                if re.fullmatch(rf"(tcp|udp)_{re.escape(service_name)}_(egress|ingress)", name):
                    self.children[name] = child

    def get_configmap_child_names(self) -> list[str]:
        """Return the ConfigMap child names generated for the Service.

        Returns:
            list[str]: Sorted child names, empty when the Service has none.
        """
        return sorted(self.children)

    def get_configmap_endpoints(self) -> list[str]:
        """Return the exact endpoint selectors of the Service in the ConfigMap.

        Pod subnet selectors carry no port, so only endpoint selectors match.

        Returns:
            list[str]: Sorted unique selectors such as 10.1.2.3[tcp/18080].
        """
        selectors = {selector for child in self.children.values() for key in ("LocalTrafficSelectors", "RemoteTrafficSelectors") for selector in child.get(key) or [] if ENDPOINT_SELECTOR.fullmatch(selector)}
        return sorted(selectors)

    def has_child_in_file(self) -> bool:
        """Tell whether the generated configuration file has a child of the Service.

        Returns:
            bool: True when a child of the Service is present.
        """
        return f"_{self.service_name}_" in self.configuration_text

    def has_child_loaded(self) -> bool:
        """Tell whether the loaded connections have a child of the Service.

        Returns:
            bool: True when a child of the Service is loaded.
        """
        return f"_{self.service_name}_" in self.loaded_text

    def has_endpoint_in_file(self, selector: str) -> bool:
        """Tell whether the generated configuration file selects an endpoint.

        Args:
            selector (str): Endpoint selector such as 10.1.2.3[tcp/18080].

        Returns:
            bool: True when the endpoint is present.
        """
        return self._contains(self.configuration_text, selector)

    def has_endpoint_loaded(self, selector: str) -> bool:
        """Tell whether the loaded connections select an endpoint.

        Args:
            selector (str): Endpoint selector such as 10.1.2.3[tcp/18080].

        Returns:
            bool: True when the endpoint is present.
        """
        return self._contains(self.loaded_text, selector)

    @staticmethod
    def _contains(text: str, selector: str) -> bool:
        """Find an endpoint selector with or without a host prefix length.

        Args:
            text (str): Text to search.
            selector (str): Endpoint selector such as 10.1.2.3[tcp/18080].

        Returns:
            bool: True when the selector is present.
        """
        # ponytail: the file and the loaded listing are matched as text, the ConfigMap is parsed exactly.
        match = ENDPOINT_SELECTOR.fullmatch(selector)
        address, rest = match.group("address"), selector[len(match.group("address")) :]
        return re.search(rf"(?<![0-9a-fA-F:.]){re.escape(address)}(?:/\d+)?{re.escape(rest)}", text) is not None

    def __str__(self) -> str:
        """Describe the readings for logs.

        Returns:
            str: Child names, endpoint selectors and file/loaded presence.
        """
        return f"service {self.service_name}: configmap children {self.get_configmap_child_names()}, endpoints {self.get_configmap_endpoints()}, child in file {self.has_child_in_file()}, child loaded {self.has_child_loaded()}"
