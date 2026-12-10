import copy
import re
from typing import Any, Dict, Iterator, List

import yaml

from framework.exceptions.keyword_exception import KeywordException


class SxToDxMigrationFileGenerator:
    """Derives the files of the AIO-SX to AIO-DX migration from the standard AIO-DX files of a subcloud.

    This is not a keyword on purpose: the files hold secrets, and the keyword hook logs the arguments of every keyword.
    """

    NAMESPACE_KIND = "Namespace"
    HOST_KIND = "Host"
    SYSTEM_KIND = "System"
    REFERENCED_KINDS = ("Secret", "HostProfile")
    SECOND_CONTROLLER_NAME = "controller-1"
    FLOATING_MONITOR_FILESYSTEM = "ceph-float"

    @staticmethod
    def get_floating_oam_address(bootstrap_values: str) -> str:
        """Get the floating OAM address from the bootstrap values.

        Args:
            bootstrap_values (str): Content of the AIO-DX bootstrap values file.

        Returns:
            str: The external_oam_floating_address value.

        Raises:
            KeywordException: If the key is not in the file.
        """
        match = re.search(r"^external_oam_floating_address:\s*[\"']?([^\s\"'#]+)", bootstrap_values, flags=re.MULTILINE)
        if not match:
            raise KeywordException("The bootstrap values have no external_oam_floating_address, so the AIO-SX files cannot be generated.")
        return match.group(1)

    @classmethod
    def make_simplex_bootstrap_values(cls, bootstrap_values: str) -> str:
        """Make the AIO-SX bootstrap values from the AIO-DX ones.

        The system mode is simplex, controller-0 takes the floating OAM address as its OAM address, and there is no
        controller-1 address. Everything else, such as the registries, stays as it is.

        Args:
            bootstrap_values (str): Content of the AIO-DX bootstrap values file.

        Returns:
            str: Content of the AIO-SX bootstrap values file.

        Raises:
            KeywordException: If the file does not have exactly one duplex system_mode, external_oam_node_0_address and external_oam_node_1_address.
        """
        floating_address = cls.get_floating_oam_address(bootstrap_values)
        text, mode_changes = re.subn(r"^system_mode:\s*[\"']?duplex[\"']?[ \t]*(#.*)?$", "system_mode: simplex", bootstrap_values, flags=re.MULTILINE)
        text, node_0_changes = re.subn(r"^external_oam_node_0_address:.*$", f"external_oam_node_0_address: {floating_address}", text, flags=re.MULTILINE)
        text, node_1_changes = re.subn(r"^external_oam_node_1_address:.*(\n|$)", "", text, flags=re.MULTILINE)
        if (mode_changes, node_0_changes, node_1_changes) != (1, 1, 1):
            raise KeywordException("The bootstrap values do not describe an AIO-DX subcloud, so the AIO-SX version cannot be derived. " f"Lines found: 'system_mode: duplex' {mode_changes}, external_oam_node_0_address {node_0_changes}, external_oam_node_1_address {node_1_changes} (each must be 1).")
        return text

    @staticmethod
    def make_simplex_install_values(install_values: str, floating_address: str) -> str:
        """Make the AIO-SX install values from the AIO-DX ones.

        An AIO-SX controller-0 answers on the floating OAM address, while the AIO-DX install values use the unit address.
        The software_version line is removed, because the test deploys the subcloud at the release of the system
        controller, and dcmanager rejects a file that names another release (for example one left by an upgrade test).

        Args:
            install_values (str): Content of the AIO-DX install values file.
            floating_address (str): The floating OAM address of the subcloud.

        Returns:
            str: Content of the AIO-SX install values file.

        Raises:
            KeywordException: If the file does not have exactly one bootstrap_address.
        """
        text, changes = re.subn(r"^bootstrap_address:.*$", f"bootstrap_address: {floating_address}", install_values, flags=re.MULTILINE)
        if changes != 1:
            raise KeywordException(f"The install values must have exactly one bootstrap_address line, found {changes}.")
        return re.sub(r"^software_version:.*(\n|$)", "", text, flags=re.MULTILINE)

    @classmethod
    def make_simplex_deployment_config(cls, deployment_config: str) -> str:
        """Make the AIO-SX deployment config from the AIO-DX one.

        The controller-1 host is removed. The storage backends lose their replicationFactor, and the 'ceph-float'
        filesystem (the Rook-Ceph floating monitor) is removed, because an AIO-SX subcloud has neither.

        Args:
            deployment_config (str): Content of the AIO-DX deployment config file.

        Returns:
            str: Content of the AIO-SX deployment config file.

        Raises:
            KeywordException: If the deployment config does not describe controller-1.
        """
        resources = cls._load_resources(deployment_config)
        cls._get_controller_1_host(resources)
        simplex_resources = []
        for resource in copy.deepcopy(resources):
            if cls._is_controller_1_host(resource):
                continue
            if resource.get("kind") == cls.SYSTEM_KIND:
                storage = (resource.get("spec") or {}).get("storage") or {}
                for backend in storage.get("backends") or []:
                    backend.pop("replicationFactor", None)
                if "filesystems" in storage:
                    storage["filesystems"] = [filesystem for filesystem in storage["filesystems"] if filesystem.get("name") != cls.FLOATING_MONITOR_FILESYSTEM]
                    if not storage["filesystems"]:
                        del storage["filesystems"]
            simplex_resources.append(resource)
        return cls._dump_resources(simplex_resources)

    @classmethod
    def make_controller_1_deployment_config(cls, deployment_config: str) -> str:
        """Make the deployment config that only adds controller-1 from the AIO-DX one.

        It keeps the namespaces, the controller-1 host and the secrets and host profiles that the host refers to,
        directly or through another kept resource. The system, the networks, the license and controller-0 are left out,
        so applying it cannot change anything but controller-1.

        Args:
            deployment_config (str): Content of the AIO-DX deployment config file.

        Returns:
            str: Content of the deployment config file that only adds controller-1.

        Raises:
            KeywordException: If the deployment config does not describe controller-1.
        """
        resources = cls._load_resources(deployment_config)
        host = cls._get_controller_1_host(resources)
        candidates = {(resource["kind"], resource["metadata"]["name"]): resource for resource in resources if resource.get("kind") in cls.REFERENCED_KINDS}

        kept = {id(host)}
        pending = [host]
        while pending:
            for value in cls._iterate_strings(pending.pop()):
                for (_, name), resource in candidates.items():
                    if name == value and id(resource) not in kept:
                        kept.add(id(resource))
                        pending.append(resource)

        controller_1_resources = [copy.deepcopy(resource) for resource in resources if resource.get("kind") == cls.NAMESPACE_KIND or id(resource) in kept]
        return cls._dump_resources(controller_1_resources)

    @staticmethod
    def _load_resources(deployment_config: str) -> List[Dict[str, Any]]:
        """Load the resources of a deployment config.

        Args:
            deployment_config (str): Content of the deployment config file.

        Returns:
            List[Dict[str, Any]]: The YAML documents, in order.

        Raises:
            KeywordException: If the content is not valid YAML or a document is not a resource with a kind and a name.
        """
        try:
            resources = [document for document in yaml.safe_load_all(deployment_config) if document]
        except yaml.YAMLError as error:
            raise KeywordException(f"The deployment config is not valid YAML: {error}")
        for resource in resources:
            if not isinstance(resource, dict) or "kind" not in resource or not isinstance(resource.get("metadata"), dict) or "name" not in resource["metadata"]:
                raise KeywordException("Every document of the deployment config must be a resource with a kind and a metadata name.")
        return resources

    @staticmethod
    def _dump_resources(resources: List[Dict[str, Any]]) -> str:
        """Dump resources as a multi-document YAML file.

        Args:
            resources (List[Dict[str, Any]]): The resources.

        Returns:
            str: The YAML text.
        """
        return yaml.safe_dump_all(resources, sort_keys=False, width=1000, default_flow_style=False)

    @classmethod
    def _is_controller_1_host(cls, resource: Dict[str, Any]) -> bool:
        """Check whether a resource is the controller-1 host.

        Args:
            resource (Dict[str, Any]): A resource of the deployment config.

        Returns:
            bool: True for the Host named controller-1.
        """
        return resource.get("kind") == cls.HOST_KIND and resource["metadata"]["name"] == cls.SECOND_CONTROLLER_NAME

    @classmethod
    def _get_controller_1_host(cls, resources: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Get the controller-1 host.

        Args:
            resources (List[Dict[str, Any]]): The resources of the deployment config.

        Returns:
            Dict[str, Any]: The controller-1 Host resource.

        Raises:
            KeywordException: If there is no controller-1 host.
        """
        for resource in resources:
            if cls._is_controller_1_host(resource):
                return resource
        raise KeywordException(f"The deployment config has no Host named '{cls.SECOND_CONTROLLER_NAME}', so it does not describe an AIO-DX subcloud.")

    @classmethod
    def _iterate_strings(cls, value: Any) -> Iterator[str]:
        """Iterate over every string value nested in a resource, not including dictionary keys.

        Args:
            value (Any): A resource or part of it.

        Yields:
            str: Each string value.
        """
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for item in value.values():
                yield from cls._iterate_strings(item)
        elif isinstance(value, list):
            for item in value:
                yield from cls._iterate_strings(item)
