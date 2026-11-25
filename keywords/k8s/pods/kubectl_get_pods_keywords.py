"""Module for the 'kubectl get pods' keywords."""

import json
import time
from collections.abc import Callable
from shlex import quote

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.pods.object.kubectl_get_pods_output import KubectlGetPodsOutput
from keywords.k8s.pods.object.kubectl_pod_object import KubectlPodObject


class KubectlGetPodsKeywords(K8sBaseKeyword):
    """Class for 'kubectl get pods' keywords."""

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str = None):
        """
        Initialize the KubectlGetPodsKeywords class.

        Args:
            ssh_connection (SSHConnection): An SSH connection object to the target system.
            kubeconfig_path (str, optional): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def get_pods(self, namespace: str = None, label: str = None) -> KubectlGetPodsOutput:
        """Get the k8s pods that are available using '-o wide'.

        Args:
            namespace (str, optional): The namespace to search for pods. If None, it will search in all namespaces.
            label (str, optional): The label to search for pods.

        Returns:
            KubectlGetPodsOutput: An object containing the parsed output of the command.
        """
        arg_namespace = ""

        arg_all_namespaces = ""

        arg_label = ""

        if namespace:
            arg_namespace = f"-n {namespace}"
        else:
            arg_all_namespaces = "--all-namespaces"

        if label:
            arg_label = f"-l {label}"

        cmd = f"kubectl {arg_namespace} {arg_label} -o wide get pods {arg_all_namespaces}"

        kubectl_get_pods_output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        pods_list_output = KubectlGetPodsOutput(kubectl_get_pods_output)

        return pods_list_output

    def get_pods_json(self, namespace: str = None, label: str = None) -> KubectlGetPodsOutput:
        """Get pods using JSON output format.

        Provides richer data than table format, including container images.

        Args:
            namespace (str, optional): Namespace to search. If None, uses all namespaces.
            label (str, optional): Label selector; includes matching pods in every phase.

        Returns:
            KubectlGetPodsOutput: Parsed pod output with source="json".
        """
        ns_arg = f"-n {quote(namespace)}" if namespace else "--all-namespaces"
        label_arg = f" -l {quote(label)}" if label else ""
        cmd = f"kubectl get pods {ns_arg}{label_arg} -o json"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        return KubectlGetPodsOutput(output, source="json")

    def get_pods_no_validation(self, namespace: str = None) -> KubectlGetPodsOutput:
        """Get the k8s pods that are available using '-o wide'.

        Args:
            namespace (str, optional): The namespace to search for pods.
                If None, it will search in all namespaces.

        Returns:
            KubectlGetPodsOutput: An object containing the parsed output of the command.
        """
        # If namespace is None, search for all namespaces.
        if namespace:
            arg_namespace = f"-n {namespace}"
        else:
            arg_namespace = "--all-namespaces"

        kubectl_get_pods_output = self.ssh_connection.send(self.k8s_config.export(f"kubectl -o wide get pods {arg_namespace}"))
        rc = self.ssh_connection.get_return_code()
        if rc != 0:
            return None
        pods_list_output = KubectlGetPodsOutput(kubectl_get_pods_output)

        return pods_list_output

    def get_pods_json_no_validation(self, namespace: str = None) -> KubectlGetPodsOutput:
        """Get the k8s pods in JSON format without failing on a non-zero return code.

        JSON counterpart of :meth:`get_pods_no_validation`. Returns the parsed
        pods (with owner references and richer data than the table form), or
        None when the command fails (for example the kube-apiserver is
        transiently unavailable during a recovery window), so callers can poll
        without raising.

        Args:
            namespace (str, optional): The namespace to search for pods.
                If None, it will search in all namespaces.

        Returns:
            KubectlGetPodsOutput: Parsed pod output with source="json", or None
            if the command returned a non-zero exit code.
        """
        ns_arg = f"-n {namespace}" if namespace else "--all-namespaces"
        output = self.ssh_connection.send(self.k8s_config.export(f"kubectl get pods {ns_arg} -o json"))
        rc = self.ssh_connection.get_return_code()
        if rc != 0:
            return None
        return KubectlGetPodsOutput(output, source="json")

    def get_pods_all_namespaces(self) -> KubectlGetPodsOutput:
        """
        Get the k8s pods that are available using '-o wide' for all namespaces.

        Returns:
            KubectlGetPodsOutput: An object containing the parsed output of the command.
        """
        kubectl_get_pods_output = self.ssh_connection.send(self.k8s_config.export("kubectl -o wide get pods --all-namespaces"))
        self.validate_success_return_code(self.ssh_connection)
        pods_list_output = KubectlGetPodsOutput(kubectl_get_pods_output)

        return pods_list_output

    def get_running_pods(self, namespace: str = None, label: str = None) -> list[KubectlPodObject]:
        """
        Get the k8s pods that are in the Running status.

        Args:
            namespace (str, optional): The namespace to search for pods. If None, it will search in all namespaces.
            label (str, optional): The label to search for pods.

        Returns:
            list[KubectlPodObject]: The pods whose status is Running.
        """
        return self.get_pods(namespace=namespace, label=label).get_pods_with_status("Running")

    def get_unhealthy_pods(self) -> KubectlGetPodsOutput:
        """
        Get the k8s pods that are unhealthy.

        Returns:
            KubectlGetPodsOutput: An object containing the parsed output of the command.
        """
        field_selector = "status.phase!=Running,status.phase!=Succeeded"
        kubectl_get_pods_output = self.ssh_connection.send(self.k8s_config.export(f"kubectl get pods --all-namespaces --field-selector={field_selector}"))
        self.validate_success_return_code(self.ssh_connection)
        pods_list_output = KubectlGetPodsOutput(kubectl_get_pods_output)

        return pods_list_output

    def get_pods_with_retry(self, reader: Callable[[], KubectlGetPodsOutput] | None = None, timeout: int = 60, poll_interval: int = 10) -> KubectlGetPodsOutput:
        """
        Return a pod read, retrying the read itself when it fails transiently.

        A pod read is a single kubectl query whose return code the framework asserts with no retry.
        Immediately after 'software deploy activate' the platform re-applies its own applications:
        pods are being created and deleted, and the query has been observed to return non-zero in
        that window and then succeed unchanged moments later. Retrying the read distinguishes "the
        cluster was busy" from a genuine problem, which is the question the caller is asking.

        Only the read is retried, not an assertion: a successful read is returned immediately and
        the caller decides what it means. The window is short on purpose - a cluster that cannot
        list pods for a minute is a real problem worth reporting rather than waiting out.

        Args:
            reader (Callable[[], KubectlGetPodsOutput] | None): the read to perform, returning a KubectlGetPodsOutput. Defaults to
                get_unhealthy_pods, the read this retry was introduced for.
            timeout (int): seconds to keep retrying before giving up.
            poll_interval (int): seconds to wait between attempts.

        Returns:
            KubectlGetPodsOutput: the output object from the first successful read.

        Raises:
            KeywordException: when every attempt within the window fails.
        """
        if reader is None:
            reader = self.get_unhealthy_pods

        deadline = time.time() + timeout
        last_error = None
        while time.time() < deadline:
            try:
                return reader()
            except Exception as read_error:  # noqa: BLE001 - any read failure is worth one more try
                last_error = read_error
                get_logger().log_info(f"Reading the pod list failed ({read_error}); retrying in {poll_interval}s")
                time.sleep(poll_interval)

        raise KeywordException(f"Could not read the pod list: {last_error}")

    def wait_for_pod_max_age(self, pod_name: str, max_age: int, namespace: str = None, timeout: int = 600, check_interval: int = 20) -> bool:
        """
        Wait for the pod to be in a certain max_age.

        Args:
            pod_name (str): the pod name.
            max_age (int): the max age in minutes.
            namespace (str): the namespace.
            timeout (int): the timeout in seconds.
            check_interval (int): the interval between checks in seconds.

        Returns:
            bool: True if the pod's age became max_age.
        """
        end_time = time.time() + timeout

        while time.time() < end_time:
            pods_output = self.get_pods_no_validation(namespace)
            if not pods_output:
                time.sleep(check_interval)
                continue
            pod_age_in_minutes = pods_output.get_pod(pod_name).get_age_in_minutes()
            if pod_age_in_minutes == max_age:
                return True
            time.sleep(check_interval)

        raise Exception(f"The pod {pod_name} did not reach the age {max_age}")

    def wait_for_pod_status(self, pod_name: str, expected_status: str, namespace: str = None, timeout: int = 600) -> bool:
        """Wait timeout amount of time for the given pod to be in the given status.

        Args:
            pod_name (str): The pod name.
            expected_status (str): The expected status.
            namespace (str): The namespace.
            timeout (int): The timeout in seconds.

        Returns:
            bool: True if the pod is in the expected status.
        """
        return self.wait_for_pods_to_reach_status(expected_status=expected_status, pod_names=[pod_name], namespace=namespace, timeout=timeout)

    def wait_for_all_pods_status(self, expected_statuses: list[str], timeout: int = 600) -> bool:
        """
        Wait for all pods to be in the given status(s).

        Args:
            expected_statuses (list[str]): list of expected statuses ex. ['Completed' , 'Running']
            timeout (int): the amount of time in seconds to wait

        Returns:
            bool: True if all expected statuses are met
        """
        pod_status_timeout = time.time() + timeout

        while time.time() < pod_status_timeout:
            pods = self.get_pods_all_namespaces().get_pods()
            not_ready_pods = list(filter(lambda pod: pod.get_status() not in expected_statuses, pods))
            if len(not_ready_pods) == 0:
                return True
            time.sleep(5)

        raise KeywordException("All pods are not in the expected status")

    def wait_for_pods_to_reach_status(self, expected_status: str | list, pod_names: list = None, namespace: str = None, poll_interval: int = 10, timeout: int = 180) -> bool:
        """Wait for specified pods to reach expected status within timeout period.

        This function monitors pods in a given namespace and waits for them to reach
        one of the expected statuses. It can monitor specific pods by name or all pods
        in the namespace if no pod names are provided.

        Args:
            expected_status (str | list): Single status string or list of acceptable statuses
                                        (e.g., 'Running', ['Running', 'Completed']).
            pod_names (list, optional): List of specific pod names to monitor. If None,
                                      monitors all pods in the namespace. Defaults to None.
            namespace (str, optional): Kubernetes namespace to search in. If None, searches
                                     all namespaces. Defaults to None.
            poll_interval (int): Time in seconds between status checks. Defaults to 5.
            timeout (int): Maximum time in seconds to wait for pods to reach expected
                         status. Defaults to 180.

        Returns:
            bool: True if all specified pods reach expected status within timeout.

        Raises:
            KeywordException: If pods are not found within timeout or don't reach
                            expected status within timeout period.
        """
        pod_status_timeout = time.time() + timeout

        # Normalize expected_status to list for consistent processing
        if isinstance(expected_status, str):
            expected_statuses = [expected_status]
        else:
            expected_statuses = expected_status

        get_logger().log_info(f"Waiting for pods {pod_names} to reach {expected_statuses} status in namespace {namespace}")

        # Initialize pending pods - if no pod_names given, get all pods in namespace
        pending_pods = []
        if pod_names:
            pending_pods = list(pod_names)

        while time.time() < pod_status_timeout:
            if pod_names is None:
                all_pods = self.get_pods(namespace).get_pods()
                pending_pods = [pod.get_name() for pod in all_pods]

            pods_output = self.get_pods_no_validation(namespace)
            if not pods_output:
                time.sleep(poll_interval)
                continue
            pods = pods_output.get_pods()
            # Check each pending pod
            for pod_name in pending_pods[:]:
                # Find pods matching the prefix (or exact name if no pod_names specified)
                matching_pods = [p for p in pods if p.get_name().startswith(pod_name)]

                # If all matching pods are in expected status, remove from pending list
                if matching_pods and all(p.get_status() in expected_statuses for p in matching_pods):
                    get_logger().log_debug(f"Pod {pod_name} reached {expected_statuses} status")
                    pending_pods.remove(pod_name)

            # If no pending pods remain, all have reached expected status
            if not pending_pods:
                get_logger().log_info(f"All pods reached {expected_statuses} status or were cleaned up")
                return True
            else:
                get_logger().log_debug(f"Pods left to reach status: {pending_pods}")

            time.sleep(poll_interval)

        # Timeout reached - raise exception with pending pods
        raise KeywordException(f"Pods {list(pending_pods)} did not reach {expected_statuses} status within {timeout} seconds")

    def get_pod_labels(self, pod_name: str, namespace: str = None) -> dict:
        """Get pod labels using kubectl JSONPath output.

        Args:
            pod_name (str): Name of the pod.
            namespace (str, optional): Namespace of the pod.

        Returns:
            dict: Pod labels as key-value pairs.
        """
        cmd = f"kubectl get pod {pod_name} -o jsonpath='{{.metadata.labels}}'"
        if namespace:
            cmd += f" -n {namespace}"

        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)

        content = "\n".join(output) if isinstance(output, list) else output
        if not content.strip():
            return {}

        return json.loads(content)

    def wait_for_kubernetes_to_restart(self, timeout: int = 600, check_interval: int = 20) -> bool:
        """
        Wait for the Kubernetes API to go down, then wait for the kube-apiserver pod to be Running.

        Args:
            timeout (int): Maximum time to wait in seconds.
            check_interval (int): Time between checks in seconds.

        Returns:
            bool: True if Kubernetes restarted and kube-apiserver pod becomes Running.

        Raises:
            TimeoutError: If the Kubernetes API doesn't restart properly.
        """

        def is_kubernetes_up() -> bool:
            output = self.ssh_connection.send(self.k8s_config.export("kubectl get pods -A"))
            return "was refused - did you specify the right host or port?" not in output[0]

        validate_equals_with_retry(
            function_to_execute=is_kubernetes_up,
            expected_value=False,
            validation_description="Kubernetes is down for a restart",
            timeout=timeout,
            polling_sleep_time=check_interval,
        )

        validate_equals_with_retry(
            function_to_execute=is_kubernetes_up,
            expected_value=True,
            validation_description="Kubernetes is back up after the restart",
            timeout=timeout,
            polling_sleep_time=check_interval,
        )

        self.wait_for_pod_status(pod_name="kube-apiserver-controller-0", expected_status="Running", namespace="kube-system", timeout=timeout)

        return self.wait_for_pod_max_age(pod_name="kube-apiserver-controller-0", max_age=3, namespace="kube-system", timeout=timeout)

    def wait_for_kubernetes_api_available(self, timeout: int = 300) -> None:
        """Wait for the Kubernetes API to become available.

        Polls using get_pods_no_validation() which returns None when the API
        is unreachable (non-zero return code) without raising an exception.
        Useful in teardowns and post-unlock/swact scenarios where the API
        may be temporarily unavailable.

        Args:
            timeout (int): Maximum time to wait in seconds. Defaults to 300.

        Raises:
            TimeoutError: If the API does not become available within timeout.
        """

        def is_api_available() -> bool:
            return self.get_pods_no_validation() is not None

        validate_equals_with_retry(
            function_to_execute=is_api_available,
            expected_value=True,
            validation_description="Kubernetes API is available",
            timeout=timeout,
        )

    def is_kubernetes_api_available_within(self, timeout: int = 180, polling_interval: int = 15) -> bool:
        """Check whether the Kubernetes API becomes available within a time limit, without failing.

        Unlike wait_for_kubernetes_api_available, this returns False on timeout so the
        caller can choose a recovery action (for example a reboot) instead of failing.

        Args:
            timeout (int): Maximum time to wait in seconds. Defaults to 180.
            polling_interval (int): Time between checks in seconds. Defaults to 15.

        Returns:
            bool: True if the API answered within the timeout, False otherwise.
        """
        end_time = time.time() + timeout
        while True:
            if self.get_pods_no_validation() is not None:
                get_logger().log_info("Kubernetes API is available")
                return True
            if time.time() >= end_time:
                get_logger().log_info(f"Kubernetes API is still not available after {timeout} seconds")
                return False
            time.sleep(polling_interval)

    def wait_for_pods_to_be_deleted(self, namespace: str, pod_names: list = None, poll_interval: int = 10, timeout: int = 180) -> None:
        """Wait for pods to be deleted within timeout.

        If 'pod_names' is provided, waits for those specific pods (matched by name prefix) to be
        deleted from the namespace. If 'pod_names' is None, waits for ALL pods in the namespace to
        be deleted (i.e. the namespace becomes empty).

        Args:
            namespace (str): Kubernetes namespace to search in.
            pod_names (list, optional): List of specific pod names (prefixes) to wait for. If None,
                waits for the whole namespace to be empty. Defaults to None.
            poll_interval (int): Time in seconds between status checks. Defaults to 10.
            timeout (int): Maximum time in seconds to wait. Defaults to 180.

        Raises:
            TimeoutError: If pods still exist within timeout.
        """

        def are_pods_deleted() -> bool:
            if pod_names is None:
                output = self.ssh_connection.send(self.k8s_config.export(f"kubectl get pods -n {namespace}"))
                return f"No resources found in {namespace} namespace" in output[0]

            current_pod_names = [pod.get_name() for pod in self.get_pods(namespace).get_pods()]
            return not any(current.startswith(expected) for expected in pod_names for current in current_pod_names)

        validate_equals_with_retry(
            function_to_execute=are_pods_deleted,
            expected_value=True,
            validation_description=f"The pods {pod_names if pod_names else f'in namespace {namespace}'} were deleted",
            timeout=timeout,
            polling_sleep_time=poll_interval,
        )

    def get_pod_uid_by_label(self, label: str, namespace: str = "default") -> str:
        """
        Get the UID of a pod matching a label selector.

        Args:
            label (str): Label selector (e.g., 'kubevirt.io/vm=vm-cirros-2cpus').
            namespace (str): Namespace to search in. Defaults to 'default'.

        Returns:
            str: The UID of the first matching pod.

        Raises:
            KeywordException: If no pod matches the label selector.
        """
        cmd = f"kubectl get pod -l {label} -n {namespace} -o jsonpath='{{.items[0].metadata.uid}}'"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        uid = output[0].strip() if isinstance(output, list) and output else str(output).strip()
        if not uid:
            raise KeywordException(f"No pod found matching label {label} in namespace {namespace}")
        return uid

    def get_pod_uid_by_name(self, pod_name: str, namespace: str = "default") -> str:
        """Get the UID of a pod by its name.

        Args:
            pod_name (str): Name of the pod.
            namespace (str): Namespace to search in. Defaults to 'default'.

        Returns:
            str: The UID of the pod.

        Raises:
            KeywordException: If the pod is not found.
        """
        cmd = f"kubectl get pod {pod_name} -n {namespace} -o jsonpath='{{.metadata.uid}}'"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        uid = output[0].strip() if isinstance(output, list) and output else str(output).strip()
        if not uid:
            raise KeywordException(f"Pod {pod_name} not found in namespace {namespace}")
        return uid

    def get_pod_restart_count(self, pod_name: str, namespace: str, include_init: bool = False) -> int:
        """Get the container restart count for a single pod.

        Reads the restart count from the pod's JSON status via get_pods_json(),
        which correctly accounts for restarts. The table RESTARTS column is not
        used because parsing display text is fragile (e.g. "2 (5m ago)") and
        column position varies with output flags.

        By default only app (regular) containers are counted
        (status.containerStatuses) - the long-running workload, whose restart
        means "the workload crashed and was restarted" (steady-state
        instability). Init containers (status.initContainerStatuses) run once at
        pod startup and cannot restart again while the pod lives, so their count
        is startup history (image-pull retries, dependency waits), not
        steady-state stability - not usually what a running-pod stability check
        wants. Set include_init=True when startup retries or pod recreation are
        relevant.

        Precondition - the count is meaningful only once the pod's containers
        have started at least once. This reads the restart count as it exists
        now; it does NOT assert the pod is healthy. A pod whose containers have
        not started yet (Pending or ContainerCreating) has no containerStatuses
        and reports 0 - that 0 means "nothing has started", not "stable". Note
        this is distinct from a crashing pod: a CrashLoopBackOff pod HAS started
        (its phase is Running) and its climbing restart count is reported
        correctly - that is the signal a stability check wants, so such pods
        should be measured, not skipped. The only misleading case is the
        not-yet-started pod. When using the result as a baseline/after signal,
        ensure the containers have come up first (e.g. via a wait/ready keyword)
        so a not-yet-started 0 does not mask a later restart. Readiness is
        deliberately left out of this keyword to keep it single-purpose and
        composable with an explicit wait step.

        This value matches the RESTARTS column of 'kubectl get pods' (the count,
        without the "(Nm ago)" suffix), which is scoped to the CURRENT pod's
        lifetime and resets to 0 when the pod is recreated - a rollout, eviction,
        reschedule, or node drain replaces the pod object (new name/UID, AGE
        resets) and the count starts over. A baseline/after comparison is
        therefore only valid across the SAME pod object: if the pod may be
        recreated during the measured window, also compare pod identity (name or
        UID, e.g. via get_pod_uid_by_name), otherwise a recreation's reset to 0
        can read as fewer restarts and mask a pod replacement - a worse event
        than a container restart - as an apparent improvement.

        Args:
            pod_name (str): Name of the pod.
            namespace (str): Namespace the pod is in (required - no default, so
                the caller states intent and avoids a wrong-namespace miss).
            include_init (bool): Also add init-container restarts. Defaults to False.

        Returns:
            int: Restart count across the pod's app containers (plus init
                containers when include_init is True).

        Raises:
            KeywordException: If the pod is not found in the namespace.
        """
        return self.get_pods_json(namespace).get_pod(pod_name).get_total_restart_count(include_init)
