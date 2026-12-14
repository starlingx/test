"""Parsed Deployment of the reloader application."""

import json
from typing import Dict, List

from framework.exceptions.keyword_exception import KeywordException


class ReloaderDeploymentOutput:
    """The parts of the reloader Deployment that the application's packaging and configuration decide."""

    def __init__(self, deployment_json: str):
        """Parse the output of ``kubectl get deployment -o json``.

        Args:
            deployment_json (str): the JSON document of one Deployment.

        Raises:
            KeywordException: if the text is not a Deployment document with one container.
        """
        try:
            document = json.loads(deployment_json)
        except json.JSONDecodeError as error:
            raise KeywordException(f"The deployment output is not valid JSON: {error}") from error

        spec = document.get("spec", {})
        pod_spec = spec.get("template", {}).get("spec", {})
        containers = pod_spec.get("containers", [])
        if not containers:
            raise KeywordException("The deployment has no container")

        self.replicas = int(spec.get("replicas", 0))
        self.available_replicas = int(document.get("status", {}).get("availableReplicas", 0))
        self.args = [str(arg) for arg in containers[0].get("args", [])]
        self.image = str(containers[0].get("image", ""))
        self.node_selector = dict(pod_spec.get("nodeSelector", {}))
        self.tolerations = list(pod_spec.get("tolerations", []))
        self.image_pull_secret_names = [str(secret.get("name", "")) for secret in pod_spec.get("imagePullSecrets", [])]
        self.service_account_name = str(pod_spec.get("serviceAccountName", ""))

    def get_replicas(self) -> int:
        """Return the desired replica count.

        Returns:
            int: ``spec.replicas``.
        """
        return self.replicas

    def get_available_replicas(self) -> int:
        """Return the available replica count.

        Returns:
            int: ``status.availableReplicas``, 0 when absent.
        """
        return self.available_replicas

    def get_args(self) -> List[str]:
        """Return the arguments of the first container.

        Returns:
            List[str]: the container args.
        """
        return self.args

    def get_image(self) -> str:
        """Return the image reference of the first container.

        Returns:
            str: the image reference.
        """
        return self.image

    def get_node_selector(self) -> Dict[str, str]:
        """Return the node selector.

        Returns:
            Dict[str, str]: the node selector map.
        """
        return self.node_selector

    def get_image_pull_secret_names(self) -> List[str]:
        """Return the names of the image pull secrets.

        Returns:
            List[str]: the secret names.
        """
        return self.image_pull_secret_names

    def get_service_account_name(self) -> str:
        """Return the service account of the pod template.

        Returns:
            str: the service account name, empty when unset.
        """
        return self.service_account_name

    def has_toleration(self, key: str, effect: str) -> bool:
        """Return whether a toleration for the given taint key and effect exists.

        Args:
            key (str): the taint key.
            effect (str): the taint effect, for example NoSchedule.

        Returns:
            bool: True when a toleration with that key and effect is present.
        """
        return any(toleration.get("key") == key and toleration.get("effect") == effect for toleration in self.tolerations)

    def __str__(self) -> str:
        """Return the facts the checks read, for logging.

        Returns:
            str: image, replicas and available replicas.
        """
        return f"image={self.image}, replicas={self.replicas}, available={self.available_replicas}"
