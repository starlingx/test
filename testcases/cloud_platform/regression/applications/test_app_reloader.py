"""Regression tests for the reloader platform application: install shape, reload, cleanup.

The tests validate whichever build of the application is in the helm directory, installed with the
normal upload and apply. They are independent: each one installs the application when it is absent,
registers its own cleanup before installing, and removes the application at its end if it installed it.
"""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than_or_equal, validate_list_contains
from keywords.cloud_platform.applications.reloader.object.reloader_cluster_state_output import CLASS_CLUSTER_ROLE_BINDINGS, CLASS_CLUSTER_ROLES, CLASS_NAMESPACES
from keywords.cloud_platform.applications.reloader.reloader_cluster_state_keywords import ReloaderClusterStateKeywords
from keywords.cloud_platform.applications.reloader.reloader_helm_package_keywords import ReloaderHelmPackageKeywords
from keywords.cloud_platform.applications.reloader.reloader_lifecycle_keywords import ReloaderLifecycleKeywords
from keywords.cloud_platform.applications.reloader.reloader_state_keywords import ReloaderStateKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.upgrade.reloader_restart_keywords import ReloaderRestartKeywords
from keywords.k8s.auth.kubectl_auth_keywords import KubectlAuthKeywords
from keywords.k8s.clusterrole.kubectl_create_clusterrole_keywords import KubectlCreateClusterRoleKeywords
from keywords.k8s.clusterrolebinding.kubectl_create_clusterrolebinding_keywords import KubectlCreateClusterRoleBindingKeywords
from keywords.k8s.lease.kubectl_get_lease_keywords import KubectlGetLeaseKeywords
from keywords.k8s.namespace.kubectl_delete_namespace_keywords import KubectlDeleteNamespaceKeywords
from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords
from keywords.k8s.node.kubectl_nodes_keywords import KubectlNodesKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.secret.kubectl_get_secret_keywords import KubectlGetSecretsKeywords

APP_NAME = ReloaderLifecycleKeywords.APP_NAME
APP_NAMESPACE = ReloaderStateKeywords.NAMESPACE
REGISTRY_PREFIX = "registry.local:9001/"
PULL_SECRET_NAME = "default-registry-key"
CONTROL_PLANE_KEY = "node-role.kubernetes.io/control-plane"
MASTER_KEY = "node-role.kubernetes.io/master"
# Bounds of poll loops. Assumptions, none measured for this application.
LEASE_POLL_TIMEOUT_SECONDS = 120
LEASE_POLL_INTERVAL_SECONDS = 5
CONTROL_HOLD_SECONDS = 60
CLUSTER_SETTLE_TIMEOUT_SECONDS = 120
CLUSTER_SETTLE_INTERVAL_SECONDS = 20


@mark.p1
def test_reloader_installed_app_has_expected_shape(request: FixtureRequest) -> None:
    """Verify the installed reloader application has the shape our packaging and configuration promise.

    Setup: take the alarm baseline, then upload and apply the application when it is absent. The case
    fails with a BLOCKED message when the installed version is not the tarball under test.

    Test Steps:
        - Read the tarball's image
        - Read the Deployment and the pods
        - Verify the running image matches the tarball and replicas match the controllers
        - Verify placement on control-plane nodes
        - Verify the pull secret and the image pull
        - Verify the arguments: cluster-wide watch, no reload-all, default strategy, HA only on DX
        - Verify the RBAC of the service account
        - DX: verify a Lease in the application namespace gets a holder
        - Verify no new application alarm and no denied call in the pod logs

    The checks read configuration and rights. They cannot show that Reloader acts: only the reload
    test proves that.

    Args:
        request (FixtureRequest): the pytest request.
    """
    reloader_run = ReloaderLifecycleKeywords.start_run(request)
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    package = ReloaderHelmPackageKeywords(ssh_connection)
    state = ReloaderStateKeywords(ssh_connection)

    get_logger().log_setup_step("Take the alarm baseline and install the application when it is absent")
    alarms_before = state.get_alarm_keys()
    tarball_path = ReloaderLifecycleKeywords(ssh_connection).ensure_installed(reloader_run)

    get_logger().log_test_case_step("Read the tarball's image")
    overrides = package.get_static_overrides(tarball_path)
    get_logger().log_info(f"Tarball {tarball_path}, image {overrides}")

    get_logger().log_test_case_step("Read the Deployment and the pods")
    deployment = state.get_deployment()
    get_logger().log_info(f"Deployment: {deployment}")
    pods = KubectlGetPodsKeywords(ssh_connection).get_pods_json(APP_NAMESPACE).get_pods()
    controller_count = state.get_provisioned_controller_count()
    is_duplex = len(SystemHostListKeywords(ssh_connection).get_controllers()) > 1

    get_logger().log_test_case_step("Verify the running image matches the tarball and replicas match the controllers")
    expected_image_suffix = f"{overrides.get_image_repository()}:{overrides.get_image_tag()}"
    validate_equals(deployment.get_image().removeprefix(REGISTRY_PREFIX).endswith(expected_image_suffix), True, f"the Deployment image '{deployment.get_image()}' must end with '{expected_image_suffix}'")
    for pod in pods:
        validate_equals(all(image.removeprefix(REGISTRY_PREFIX).endswith(expected_image_suffix) for image in pod.get_images()), True, f"the image of pod {pod.get_name()} must end with '{expected_image_suffix}'")
    validate_equals(deployment.get_replicas(), controller_count, "the replicas must equal the number of provisioned controllers")
    validate_equals(deployment.get_available_replicas(), deployment.get_replicas(), "all replicas must be available")
    validate_greater_than_or_equal(deployment.get_available_replicas(), 1, "at least one replica must be available")
    validate_equals(all(pod.is_ready() for pod in pods), True, "all reloader pods must be Ready")

    get_logger().log_test_case_step("Verify placement on control-plane nodes")
    validate_list_contains(CONTROL_PLANE_KEY, list(deployment.get_node_selector().keys()), "the nodeSelector must hold the control-plane key")
    for key in (CONTROL_PLANE_KEY, MASTER_KEY):
        validate_equals(deployment.has_toleration(key, "NoSchedule"), True, f"a NoSchedule toleration for {key} must exist")
    for pod in pods:
        validate_list_contains(CONTROL_PLANE_KEY, KubectlNodesKeywords(ssh_connection).get_node_labels(pod.get_node()).get_keys(), f"the node of pod {pod.get_name()} must carry the control-plane label")

    get_logger().log_test_case_step("Verify the pull secret and the image pull")
    validate_list_contains(PULL_SECRET_NAME, deployment.get_image_pull_secret_names(), "imagePullSecrets must name the platform registry secret")
    validate_list_contains(PULL_SECRET_NAME, KubectlGetSecretsKeywords(ssh_connection).get_secret_names(APP_NAMESPACE), "the pull secret must exist in the application namespace")
    validate_equals(deployment.get_image().startswith(REGISTRY_PREFIX), True, "the image must come from the local registry")
    pull_failures = {"Failed", "ErrImagePull", "ImagePullBackOff"}.intersection(state.get_event_reasons())
    validate_equals(sorted(pull_failures), [], "no pod event may report a failed image pull")

    get_logger().log_test_case_step("Verify the arguments: cluster-wide watch, no reload-all, default strategy, HA only on DX")
    arguments = deployment.get_args()
    for forbidden_flag in ("--namespace-selector", "--namespaces-to-ignore", "--auto-reload-all", "--reload-strategy"):
        validate_equals([argument for argument in arguments if argument.startswith(forbidden_flag)], [], f"the arguments must not contain {forbidden_flag}")
    for argument in arguments:
        if argument.startswith("--resources-to-ignore"):
            validate_equals(any(resource in argument.lower() for resource in ("secrets", "configmaps")), False, "--resources-to-ignore must not list secrets or configmaps")
    if is_duplex:
        validate_list_contains("--enable-ha=true", arguments, "on DX the arguments must enable HA")
    else:
        validate_equals([argument for argument in arguments if argument.startswith("--enable-ha")], [], "on SX the arguments must not enable HA")

    get_logger().log_test_case_step("Verify the RBAC of the service account")
    service_account_user = state.get_service_account_user(deployment)
    auth = KubectlAuthKeywords(ssh_connection)
    for resource in ("secrets", "configmaps"):
        for verb in ("get", "list", "watch"):
            validate_equals(auth.can_i(verb, resource, as_user=service_account_user).is_allowed(), True, f"the service account must be allowed to {verb} {resource} across all namespaces")
    for resource in ("deployments.apps", "statefulsets.apps", "daemonsets.apps"):
        for verb in ("update", "patch"):
            validate_equals(auth.can_i(verb, resource, as_user=service_account_user).is_allowed(), True, f"the service account must be allowed to {verb} {resource}")
    validate_equals(auth.can_i("create", "events", as_user=service_account_user).is_allowed(), True, "the service account must be allowed to create events")
    if is_duplex:
        get_logger().log_test_case_step("DX: verify a Lease in the application namespace gets a holder")
        for verb in ("get", "update"):
            validate_equals(auth.can_i(verb, "leases.coordination.k8s.io", namespace=APP_NAMESPACE, as_user=service_account_user).is_allowed(), True, f"the service account must be allowed to {verb} leases in the application namespace")
        validate_equals_with_retry(lambda: len(KubectlGetLeaseKeywords(ssh_connection).get_leases(APP_NAMESPACE).get_lease_holders()) > 0, True, "a Lease in the application namespace must have a holder", timeout=LEASE_POLL_TIMEOUT_SECONDS, polling_sleep_time=LEASE_POLL_INTERVAL_SECONDS)

    get_logger().log_test_case_step("Verify no new application alarm and no denied call in the pod logs")
    new_alarms = ReloaderStateKeywords.find_new_reloader_alarms(alarms_before, state.get_alarm_keys())
    validate_equals(sorted(new_alarms), [], "no new application alarm may be raised")
    denied_lines = ReloaderStateKeywords.find_forbidden_lines(state.get_log_lines())
    validate_equals(denied_lines, [], "no pod log line may report a denied call on leases, secrets or configmaps")


@mark.p1
def test_reloader_reloads_configmap_and_secret(request: FixtureRequest) -> None:
    """Verify Reloader rolls an annotated workload when its ConfigMap or Secret changes, and leaves an unannotated one alone.

    Setup: install the application when it is absent.

    Test Steps:
        - Change the watched ConfigMap and Secret in turn and require the reload: an annotated probe, and
          an unannotated control, both reading their values through envFrom; a new pod that reads the new
          value after each change; the control unmoved and ready for a bounded time after the changes,
          and its pod still holding the value it started with

    One probe watches both the ConfigMap and the Secret, and the two changes are applied one after
    the other, so the Secret path is only exercised by the second change. The control is read for
    60 s after the last change, compared with its state before any change.

    Args:
        request (FixtureRequest): the pytest request.
    """
    reloader_run = ReloaderLifecycleKeywords.start_run(request)
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    get_logger().log_setup_step("Install the application when it is absent")
    ReloaderLifecycleKeywords(ssh_connection).ensure_installed(reloader_run)

    get_logger().log_test_case_step("Change the watched ConfigMap and Secret in turn and require the reload")
    ReloaderRestartKeywords(ssh_connection).validate_reload_delivers(request, "core", control_hold_seconds=CONTROL_HOLD_SECONDS)


@mark.p1
def test_reloader_remove_and_delete_leave_nothing_behind(request: FixtureRequest) -> None:
    """Verify removing and deleting the reloader application leaves no object of ours and removes no object of others.

    The classes checked are the namespaces, the default-registry-key secrets, the ClusterRoles, the
    ClusterRoleBindings, the CRDs, the Flux helm repositories and releases, and the pods of the application namespace.

    The case FAILS with a BLOCKED message when the application existed before the run: it exists to remove it, and
    removing an application the lab owner installed needs the owner's authorisation. It also
    FAILS with a BLOCKED message when objects of the application are on the lab before the install.

    Setup: take the baseline of the cluster objects while the application is absent, then install it,
    fingerprint the tarball in the helm directory and capture again.

    Test Steps:
        - Remove the application and verify what the removal took
        - Delete the application and verify the namespace and every captured class
        - Compare the cluster with the baseline, in both directions: an object of those classes that appeared with the install must be gone, and every baseline object must remain
        - Verify the tarball in the helm directory is untouched

    Args:
        request (FixtureRequest): the pytest request.
    """
    reloader_run = ReloaderLifecycleKeywords.start_run(request)
    if reloader_run.did_exist_before():
        ReloaderLifecycleKeywords.fail_blocked("the application existed before the run; removing it needs the lab owner's authorisation")

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    lifecycle = ReloaderLifecycleKeywords(ssh_connection)
    app_list = SystemApplicationListKeywords(ssh_connection)
    remover = SystemApplicationRemoveKeywords(ssh_connection)
    cluster = ReloaderClusterStateKeywords(ssh_connection)

    get_logger().log_setup_step("Take the baseline while the application is absent")
    KubectlGetNamespacesKeywords(ssh_connection).wait_for_namespace_deleted(APP_NAMESPACE, timeout=ReloaderLifecycleKeywords.NAMESPACE_GONE_TIMEOUT_SECONDS, interval=ReloaderLifecycleKeywords.NAMESPACE_GONE_INTERVAL_SECONDS)
    baseline = cluster.capture()
    residue_at_start = baseline.find_leaks()
    if residue_at_start:
        ReloaderLifecycleKeywords.fail_blocked(f"the lab is not clean at start: {residue_at_start}")

    def clean_up_leftovers() -> None:
        """Remove the application when it is still there, then delete exactly the objects of ours that remain."""
        if app_list.is_app_present(APP_NAME):
            get_logger().log_teardown_step("Remove and delete the application left by this case")
            remover.cleanup_app_if_present(APP_NAME)
        reloader_run.set_installed_by_run(False)
        remaining = cluster.capture()
        leftovers_of_ours = remaining.find_leaks()
        if not leftovers_of_ours:
            return
        # The leftovers are the finding: log them before anything is deleted, then delete only these names.
        get_logger().log_error(f"Objects of the application remain after the cleanup: {leftovers_of_ours}")
        if APP_NAMESPACE in remaining.get_items(CLASS_NAMESPACES):
            KubectlDeleteNamespaceKeywords(ssh_connection).cleanup_namespace(APP_NAMESPACE)
        for binding_name in leftovers_of_ours.get(CLASS_CLUSTER_ROLE_BINDINGS, set()):
            KubectlCreateClusterRoleBindingKeywords(ssh_connection).delete_clusterrolebinding(binding_name)
        for role_name in leftovers_of_ours.get(CLASS_CLUSTER_ROLES, set()):
            KubectlCreateClusterRoleKeywords(ssh_connection).delete_clusterrole(role_name)

    request.addfinalizer(clean_up_leftovers)

    get_logger().log_setup_step("Install the application and fingerprint the tarball")
    tarball_path = lifecycle.ensure_installed(reloader_run)
    package = ReloaderHelmPackageKeywords(ssh_connection)
    tarball_fingerprint = package.get_checksum_and_size(tarball_path)
    installed = cluster.capture()

    get_logger().log_test_case_step("Remove the application and verify what the removal took")
    lifecycle.remove()
    after_remove = cluster.capture()
    validate_equals(after_remove.get_namespace_pods(), [], "no pod may remain in the application namespace after the remove")
    validate_equals(after_remove.find_remaining_after_remove(), {}, "no pull secret, ClusterRole, ClusterRoleBinding or Flux release named after the application may remain after the remove")

    get_logger().log_test_case_step("Delete the application and verify the namespace and every captured class")
    lifecycle.delete()
    reloader_run.set_installed_by_run(False)
    validate_equals(app_list.is_app_present(APP_NAME), False, "no row of the application may remain in the application list after the delete")
    namespace_gone = KubectlGetNamespacesKeywords(ssh_connection).wait_for_namespace_deleted(APP_NAMESPACE, timeout=ReloaderLifecycleKeywords.NAMESPACE_GONE_TIMEOUT_SECONDS, interval=ReloaderLifecycleKeywords.NAMESPACE_GONE_INTERVAL_SECONDS)
    validate_equals(namespace_gone, True, "the application namespace must be gone after the delete")
    validate_equals(cluster.capture().find_leaks(), {}, "no object of any captured class may belong to the application after the delete")

    get_logger().log_test_case_step("Compare the cluster with the baseline, in both directions")
    validate_equals_with_retry(
        lambda: baseline.find_attributable_differences(installed, cluster.capture()),
        [],
        "the cluster after the delete must hold every baseline object and no object the install created",
        timeout=CLUSTER_SETTLE_TIMEOUT_SECONDS,
        polling_sleep_time=CLUSTER_SETTLE_INTERVAL_SECONDS,
    )
    get_logger().log_info(f"Objects new since the baseline that the check did not attribute to the application: {cluster.capture().find_new_since(baseline)}")

    get_logger().log_test_case_step("Verify the tarball in the helm directory is untouched")
    validate_equals(package.get_checksum_and_size(tarball_path), tarball_fingerprint, "the tarball must keep its checksum and size")
