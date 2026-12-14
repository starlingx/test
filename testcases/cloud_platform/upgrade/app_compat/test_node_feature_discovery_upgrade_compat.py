"""node-feature-discovery platform-upgrade compatibility test.

Verify that node-feature-discovery (NFD) survives a platform release upgrade and rollback and keeps
publishing the feature.node.* labels on every node. NFD is an upstream application that is not part
of the platform install baseline, so unlike the other app-compat tests this one installs it first
when it is not already present, then checks it three times - before the upgrade, after it, and after
the rollback.

node-feature-discovery is updated in place by the platform during deploy activate; it is not
removed first.

The release the system starts on comes from the platform itself, so the same test body runs from
whichever older release the lab was installed with, up to the configured target release. The test
fails at once, before touching the lab, unless the target release is newer than the release the
platform runs.

NFD runs one nfd-master and an nfd-worker DaemonSet on every node it schedules on. The functional
signal is that the master and a worker on each of those nodes are ready and that every node still
advertises the stable feature labels it had at baseline (compared as a set, not a count).
"""

from packaging.version import Version
from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.upgrade.application_health_keywords import ApplicationHealthKeywords
from keywords.cloud_platform.upgrade.node_feature_discovery_compat_check_keywords import NodeFeatureDiscoveryCompatCheckKeywords
from keywords.cloud_platform.upgrade.software_deploy_sequence_keywords import SoftwareDeploySequenceKeywords
from keywords.cloud_platform.upgrade.upgrade_recovery_keywords import UpgradeRecoveryKeywords

APP_KEY = "node-feature-discovery"

# The deploy alarms clear a little after an upgrade or a rollback finishes, so both checks retry.
ALARM_CLEAR_TIMEOUT_SECONDS = 300
ALARM_CLEAR_POLL_SECONDS = 10

# The application version follows the platform release a little after each step finishes, so both
# version checks retry.
VERSION_MATCH_TIMEOUT_SECONDS = 300
VERSION_MATCH_POLL_SECONDS = 3

# Labels that cannot be required to survive a platform release change, so they are left out of the
# before/after comparison (on both sides). This set is specific to this upgrade/rollback test: a
# release change replaces the kernel and the boot-time module set, which legitimately changes these
# labels without any fault in NFD itself.
#
#   - storage-nonrotationaldisk: the ceph-common rbdmap service loads the kernel 'nbd' module late
#     and non-deterministically at boot, which exposes empty rotational=0 block devices; NFD turns
#     that into this label although the real disks are rotational. It comes and goes with boot
#     timing (up to ~15 minutes after a reboot).
#   - kernel-version.major/minor/revision: NFD derives them with a regular expression that only
#     accepts '<major>.<minor>.<revision>' optionally followed by '-<suffix>'. A Debian 13 kernel
#     release string such as '6.18.15_deb13-rt-amd64' has a '_deb13' part right after the revision,
#     so it does not match and only kernel-version.full is published. The parsing code is the same
#     across the NFD versions involved; the kernel naming is what changed.
#   - rdma.available: a static NFD rule that requires both the ib_uverbs and rdma_ucm kernel modules
#     to be loaded, which depends on the kernel and its module configuration.
VOLATILE_FEATURE_NODE_LABELS = frozenset(
    {
        "feature.node.kubernetes.io/storage-nonrotationaldisk",
        "feature.node.kubernetes.io/kernel-version.major",
        "feature.node.kubernetes.io/kernel-version.minor",
        "feature.node.kubernetes.io/kernel-version.revision",
        "feature.node.kubernetes.io/rdma.available",
    }
)


def get_major_minor(release: str) -> str:
    """Return the major.minor part of a platform release.

    The application version carries only major.minor of the platform release ("26.03-1"), so a
    starting release that includes a patch level ("26.03.100") is reduced before it is looked for
    in the application version.

    Args:
        release (str): the platform release, for example "26.03.100" or "26.10".

    Returns:
        str: the major.minor part, for example "26.03".
    """
    return ".".join(release.split(".")[:2])


@mark.p2
@mark.lab_is_duplex
def test_node_feature_discovery_upgrade_rollback(request: FixtureRequest) -> None:
    """Verify node-feature-discovery survives a platform upgrade and rollback.

    Args:
        request (FixtureRequest): Pytest request used to register the ordered teardown.

    Test Steps:
        - Read the release the platform is on and the release to upgrade to, and fail at once when
          the target release is not newer
        - Verify the target release load is uploaded
        - Record the state node-feature-discovery is in before the test
        - Install node-feature-discovery if it is not already applied (upstream app, not part of
          the install baseline)
        - Verify it is applied at its baseline version with healthy pods, nfd-master and an
          nfd-worker ready on every node the worker DaemonSet is scheduled on (fail when there is
          none, naming the state of every host), and feature labels published on those nodes
        - Upgrade the platform, leaving the deploy at activate-done so it can be rolled back
        - Verify it was updated to the target-release version by the platform, pods are healthy,
          nfd is ready, every baseline feature label is still present, and no application or
          deploy alarms are raised
        - Roll the platform back and verify it is on the starting release
        - Verify it is restored to its exact baseline version with healthy pods, nfd ready, no
          application or deploy alarms and every baseline feature label present
        - Teardown restores the starting release first, then returns node-feature-discovery to the
          state it was found in (applied: left alone; uploaded: removed again; absent: removed and
          deleted)
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    deploy = SoftwareDeploySequenceKeywords(ssh_connection)
    health = ApplicationHealthKeywords(ssh_connection)
    nfd = NodeFeatureDiscoveryCompatCheckKeywords(ssh_connection)
    recovery = UpgradeRecoveryKeywords(ssh_connection)
    compat_config = ConfigurationManager.get_app_upgrade_compat_config()

    app_name = compat_config.get_app_name(APP_KEY)
    namespace = compat_config.get_namespace(APP_KEY)
    base_application_path = ConfigurationManager.get_app_config().get_base_application_path()
    tar_file_path = f"{base_application_path}{app_name}*.tgz"
    from_version = deploy.get_running_release()
    to_version = compat_config.get_to_version()
    from_app_version = get_major_minor(from_version)
    to_app_version = get_major_minor(to_version)
    get_logger().log_info(f"node-feature-discovery compatibility: {from_version} -> {to_version} -> {from_version}")

    # Nothing may be changed on a lab that cannot be upgraded to the target: NFD would be installed
    # and the failure would only show up at the deploy start. Only an older starting release can
    # be upgraded to the target release.
    validate_equals(Version(to_version) > Version(from_version), True, f"the target release {to_version} is newer than the starting release {from_version}")

    # The target load must be uploaded: resolving it now fails in seconds, naming what is missing,
    # before NFD is installed and the baseline checks run. It is the same resolution the upgrade
    # step performs with the same value.
    get_logger().log_setup_step("Verify the target release load is uploaded")
    deploy.get_release_id_for_version(to_version)

    # The state NFD is in now is what teardown returns it to. It is read before anything is
    # installed, and the cleanup is registered before the install, so an install that stops half-way
    # (uploaded but not applied) is still undone. Finalizers run in reverse order, so this one is
    # registered first to run last: the platform is back on the starting release before NFD is
    # removed from it.
    baseline_status = nfd.get_app_status(app_name)

    def return_nfd_to_the_state_it_was_found_in() -> None:
        get_logger().log_teardown_step(f"Return {app_name} to the state it was found in")
        nfd.restore_baseline(app_name, baseline_status)

    request.addfinalizer(return_nfd_to_the_state_it_was_found_in)

    def restore_the_starting_release() -> None:
        get_logger().log_teardown_step(f"Restore the starting release {from_version}")
        recovery.restore_to_release(from_version)

    request.addfinalizer(restore_the_starting_release)

    # Install-if-missing: NFD is an upstream app that is not in the install baseline, so unlike the
    # other app-compat tests the baseline cannot assume it is already applied.
    get_logger().log_test_case_step(f"Install {app_name} if it is not applied and verify it at the baseline")
    nfd.ensure_applied(app_name, tar_file_path)

    # Baseline: the application is up and working on the release we start from.
    health.wait_for_app_applied(app_name)
    baseline_app_version = health.get_app_version(app_name)
    validate_str_contains(baseline_app_version, from_app_version, f"node-feature-discovery is a {from_app_version} version at baseline")
    health.wait_for_pods_present_and_healthy(namespace, "node-feature-discovery pods are present and healthy at baseline")
    # The worker DaemonSet exists only once NFD is applied, so the nodes are known here; the test fails
    # when there are none. Labels are compared for these baseline nodes, which must stay ready in every phase.
    worker_nodes = nfd.wait_for_nfd_ready(namespace)
    baseline_labels = nfd.wait_for_feature_labels(worker_nodes, ignored_labels=VOLATILE_FEATURE_NODE_LABELS)

    # Upgrade the platform, stopping short of completing the deploy so it can be rolled back.
    get_logger().log_test_case_step(f"Upgrade the platform to {to_version}, leaving the deploy at activate-done, and verify {app_name}")
    deploy.deploy_upgrade(to_version, leave_at_activate_done=True)
    validate_str_contains(deploy.get_running_release(), to_version, f"platform is on {to_version} after upgrade")

    # The application should have been updated by the platform, and still work. The labels must
    # all come back even though the hosts rebooted and the new release may publish more of them.
    health.wait_for_app_applied(app_name)

    def app_version_matches_target() -> bool:
        observed_version = health.get_app_version(app_name)
        get_logger().log_info(f"node-feature-discovery version observed after upgrade: {observed_version}")
        return to_app_version in observed_version

    validate_equals_with_retry(app_version_matches_target, True, f"node-feature-discovery is a {to_app_version} version after upgrade", timeout=VERSION_MATCH_TIMEOUT_SECONDS, polling_sleep_time=VERSION_MATCH_POLL_SECONDS)
    health.wait_for_pods_present_and_healthy(namespace, "node-feature-discovery pods are present and healthy after upgrade")
    validate_equals_with_retry(health.get_app_or_deploy_alarm_count, 0, "no application or deploy alarms after upgrade", timeout=ALARM_CLEAR_TIMEOUT_SECONDS, polling_sleep_time=ALARM_CLEAR_POLL_SECONDS)
    nfd.wait_for_nfd_ready(namespace, required_nodes=worker_nodes)
    nfd.wait_for_feature_labels(worker_nodes, expected=baseline_labels, ignored_labels=VOLATILE_FEATURE_NODE_LABELS)

    # Roll the platform back, and the application should return to where it started.
    get_logger().log_test_case_step(f"Roll the platform back to {from_version} and verify {app_name}")
    deploy.deploy_rollback()
    validate_str_contains(deploy.get_running_release(), from_version, f"platform is on {from_version} after rollback")

    health.wait_for_app_applied(app_name)
    validate_equals_with_retry(lambda: health.get_app_version(app_name), baseline_app_version, "node-feature-discovery returned to its exact baseline version after rollback", timeout=VERSION_MATCH_TIMEOUT_SECONDS, polling_sleep_time=VERSION_MATCH_POLL_SECONDS)
    health.wait_for_pods_present_and_healthy(namespace, "node-feature-discovery pods are present and healthy after rollback")
    validate_equals_with_retry(health.get_app_or_deploy_alarm_count, 0, "no application or deploy alarms after rollback", timeout=ALARM_CLEAR_TIMEOUT_SECONDS, polling_sleep_time=ALARM_CLEAR_POLL_SECONDS)
    nfd.wait_for_nfd_ready(namespace, required_nodes=worker_nodes)
    nfd.wait_for_feature_labels(worker_nodes, expected=baseline_labels, ignored_labels=VOLATILE_FEATURE_NODE_LABELS)
