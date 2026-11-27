from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_greater_than_or_equal, validate_not_none, validate_str_contains
from keywords.cloud_platform.fault_management.alarm_show.alarm_show_keywords import AlarmShowKeywords
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.fault_management.alarms.objects.alarm_list_object import AlarmListObject
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.linux.df.df_keywords import DfKeywords

FS_THRESHOLD_ALARM_ID = "100.104"
FS_ALARM_REASON_TEXT = ".*File System threshold exceeded ; *threshold.*"
FS_ALARM_REPAIR_ACTION = "Reduce usage or resize filesystem"
CRITICAL_USAGE_PERCENTAGE = 94
FILL_FILE_NAME = "hd-fillup.zeros"


def verify_filesystem_usage_alarm(ssh_connection: SSHConnection, mount_point: str, fill_file: str) -> None:
    """Fill a file system on the active controller and verify the critical alarm, the host state and the recovery.

    Args:
        ssh_connection (SSHConnection): ssh connection to the active controller.
        mount_point (str): Mount point of the file system to fill.
        fill_file (str): Path of the fill file created under the mount point.
    """
    host_list_keywords = SystemHostListKeywords(ssh_connection)
    host_name = host_list_keywords.get_active_controller().get_host_name()
    file_keywords = FileKeywords(ssh_connection)
    alarm_keywords = AlarmListKeywords(ssh_connection)

    expected_alarm = AlarmListObject()
    expected_alarm.set_alarm_id(FS_THRESHOLD_ALARM_ID)
    expected_alarm.set_entity_id(f"host={host_name}.filesystem={mount_point}")
    expected_alarm.set_severity("critical")
    expected_alarm.set_reason_text(FS_ALARM_REASON_TEXT)

    get_logger().log_setup_step(f"Verify no critical alarm {FS_THRESHOLD_ALARM_ID} is present for {mount_point} on {host_name}")
    alarm_keywords.wait_for_alarms_cleared([expected_alarm])

    get_logger().log_test_case_step(f"Fill {mount_point} on {host_name} up to {CRITICAL_USAGE_PERCENTAGE}%")
    file_keywords.fill_disk_to_percentage(mount_point, CRITICAL_USAGE_PERCENTAGE, FILL_FILE_NAME)
    file_keywords.sync_files()
    usage_percentage = DfKeywords(ssh_connection).get_disk_usage(mount_point).get_first_entry().get_usage_percentage()
    validate_greater_than_or_equal(usage_percentage, CRITICAL_USAGE_PERCENTAGE, f"{mount_point} usage after the fill")

    get_logger().log_test_case_step(f"Verify a critical alarm {FS_THRESHOLD_ALARM_ID} is raised for {mount_point} on {host_name}")
    alarm = alarm_keywords.wait_for_alarms_to_appear([expected_alarm])[0]

    get_logger().log_test_case_step(f"Verify {host_name} goes to degraded state")
    host_list_keywords.wait_for_host_availability(host_name, ["degraded"])

    get_logger().log_test_case_step("Verify all alarm entries are fully represented")
    validate_not_none(alarm.get_time_stamp(), "Alarm timestamp")
    repair_action = AlarmShowKeywords(ssh_connection).alarm_show(alarm.get_uuid()).get_alarm_show_object().get_proposed_repair_action()
    validate_not_none(repair_action, "Alarm proposed repair action")
    validate_str_contains(repair_action, FS_ALARM_REPAIR_ACTION, "Alarm proposed repair action")

    get_logger().log_test_case_step(f"Remove the fill file and verify the alarm is cleared and {host_name} recovers")
    validate_equals(file_keywords.delete_file(fill_file), False, f"{fill_file} is removed")
    alarm_keywords.wait_for_alarms_cleared([expected_alarm])
    host_list_keywords.wait_for_host_availability(host_name, ["available"])


@mark.p2
def test_drbd_filesystem_usage_alarm(request: FixtureRequest) -> None:
    """Verify the alarm raised when a drbd file system usage crosses the critical threshold.

    Fills /var/lib/postgresql on the active controller and checks the critical
    file system alarm, the host state and the recovery after the space is freed.

    Preconditions:
        - No critical alarm 100.104 for /var/lib/postgresql on the active controller

    Setup:
        - Establish SSH connection to the active controller

    Test Steps:
        - Fill /var/lib/postgresql on the active controller up to the critical threshold
        - Verify a critical alarm 100.104 is raised for /var/lib/postgresql
        - Verify the active controller goes to degraded state
        - Verify the alarm entries are fully represented (timestamp, proposed repair action)
        - Remove the fill file and verify the alarm is cleared and the host recovers

    Teardown:
        - Remove the fill file

    Args:
        request (FixtureRequest): pytest fixture for managing test setup and teardown.
    """
    mount_point = "/var/lib/postgresql"
    fill_file = f"{mount_point}/{FILL_FILE_NAME}"

    get_logger().log_setup_step("Establish SSH connection to the active controller")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    def remove_fill_file() -> bool:
        get_logger().log_teardown_step(f"Remove {fill_file}")
        return FileKeywords(ssh_connection).delete_file(fill_file)

    request.addfinalizer(remove_fill_file)

    verify_filesystem_usage_alarm(ssh_connection, mount_point, fill_file)


@mark.p3
def test_static_filesystem_usage_alarm(request: FixtureRequest) -> None:
    """Verify the alarm raised when a static file system (/boot) usage crosses the critical threshold.

    Fills /boot on the active controller and checks the critical file system
    alarm, the host state and the recovery after the space is freed.

    Preconditions:
        - No critical alarm 100.104 for /boot on the active controller

    Setup:
        - Establish SSH connection to the active controller

    Test Steps:
        - Fill /boot on the active controller up to the critical threshold
        - Verify a critical alarm 100.104 is raised for /boot, it can take about 5 minutes
        - Verify the active controller goes to degraded state
        - Verify the alarm entries are fully represented (timestamp, proposed repair action)
        - Remove the fill file and verify the alarm is cleared and the host recovers

    Teardown:
        - Remove the fill file

    Args:
        request (FixtureRequest): pytest fixture for managing test setup and teardown.
    """
    mount_point = "/boot"
    fill_file = f"{mount_point}/{FILL_FILE_NAME}"

    get_logger().log_setup_step("Establish SSH connection to the active controller")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    def remove_fill_file() -> bool:
        get_logger().log_teardown_step(f"Remove {fill_file}")
        return FileKeywords(ssh_connection).delete_file(fill_file)

    request.addfinalizer(remove_fill_file)

    verify_filesystem_usage_alarm(ssh_connection, mount_point, fill_file)


@mark.p2
@mark.lab_has_compute
def test_compute_unlock_with_full_var_log(request: FixtureRequest) -> None:
    """Verify that a compute node can still be unlocked when /var/log is near full.

    Fills /var/log on a locked compute, checks the critical file system alarm,
    and checks the compute unlocks and goes enabled while /var/log is still near full.

    Preconditions:
        - No critical alarm 100.104 for /var/log on the compute

    Setup:
        - Establish SSH connection to the active controller and select a compute

    Test Steps:
        - Lock a compute host
        - Fill /var/log on the host to 94% of its total size, with the fill file under /var/log/puppet
        - Verify a critical alarm 100.104 is raised for /var/log
        - Unlock the host and verify it goes unlocked and enabled (available or degraded) with /var/log near 100%
        - Verify the critical alarm 100.104 for /var/log is still present after the unlock
        - Remove the fill file and verify the alarm is cleared

    Teardown:
        - Remove the fill file
        - Unlock the compute if it is still locked

    Args:
        request (FixtureRequest): pytest fixture for managing test setup and teardown.
    """
    mount_point = "/var/log"
    fill_dir = f"{mount_point}/puppet"
    fill_file = f"{fill_dir}/{FILL_FILE_NAME}"

    get_logger().log_setup_step("Establish SSH connection to the active controller and select a compute")
    lab_connection_keywords = LabConnectionKeywords()
    ssh_connection = lab_connection_keywords.get_active_controller_ssh()
    compute_name = SystemHostListKeywords(ssh_connection).get_computes()[0].get_host_name()
    get_logger().log_info(f"Selected compute: {compute_name}")
    lock_keywords = SystemHostLockKeywords(ssh_connection)
    alarm_keywords = AlarmListKeywords(ssh_connection)

    expected_alarm = AlarmListObject()
    expected_alarm.set_alarm_id(FS_THRESHOLD_ALARM_ID)
    expected_alarm.set_entity_id(f"host={compute_name}.filesystem={mount_point}")
    expected_alarm.set_severity("critical")
    expected_alarm.set_reason_text(FS_ALARM_REASON_TEXT)

    def remove_fill_file() -> bool:
        get_logger().log_teardown_step(f"Remove {fill_file} on {compute_name}")
        return FileKeywords(lab_connection_keywords.get_compute_ssh(compute_name)).delete_file(fill_file)

    def unlock_compute() -> None:
        get_logger().log_teardown_step(f"Unlock {compute_name} if it is still locked")
        lock_keywords.ensure_host_unlocked(compute_name, exclude_alarm_ids=[FS_THRESHOLD_ALARM_ID])

    request.addfinalizer(unlock_compute)
    request.addfinalizer(remove_fill_file)

    get_logger().log_setup_step(f"Verify no critical alarm {FS_THRESHOLD_ALARM_ID} is present for {mount_point} on {compute_name}")
    alarm_keywords.wait_for_alarms_cleared([expected_alarm])

    get_logger().log_test_case_step(f"Lock {compute_name}")
    lock_keywords.lock_host(compute_name)

    get_logger().log_test_case_step(f"Fill {mount_point} on {compute_name} up to {CRITICAL_USAGE_PERCENTAGE}% with a file under {fill_dir}")
    compute_ssh = lab_connection_keywords.get_compute_ssh(compute_name)
    FileKeywords(compute_ssh).fill_disk_to_percentage(fill_dir, CRITICAL_USAGE_PERCENTAGE, FILL_FILE_NAME)

    get_logger().log_test_case_step(f"Verify a critical alarm {FS_THRESHOLD_ALARM_ID} is raised for {mount_point}")
    alarm_keywords.wait_for_alarms_to_appear([expected_alarm])

    get_logger().log_test_case_step(f"Unlock {compute_name} with {mount_point} near 100%")
    # The critical alarm can make the host degraded, so the unlock accepts available or degraded.
    validate_equals(lock_keywords.unlock_host_without_alarm_check(compute_name), True, f"Unlock of {compute_name} with {mount_point} near full")

    get_logger().log_test_case_step(f"Verify the critical alarm {FS_THRESHOLD_ALARM_ID} for {mount_point} is still present after the unlock")
    alarm_keywords.wait_for_alarms_to_appear([expected_alarm])

    get_logger().log_test_case_step("Remove the fill file and verify the alarm is cleared")
    validate_equals(FileKeywords(lab_connection_keywords.get_compute_ssh(compute_name)).delete_file(fill_file), False, f"{fill_file} is removed")
    alarm_keywords.wait_for_alarms_cleared([expected_alarm])
