import os
import re
import secrets
import shlex
import shutil
import time
from typing import Optional

from jinja2 import Template

from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry, validate_less_than_or_equal
from keywords.base_keyword import BaseKeyword
from keywords.files.object.file_match_output import FileMatchOutput
from keywords.files.object.head_files_output import HeadFilesOutput
from keywords.linux.df.df_keywords import DfKeywords


class FileKeywords(BaseKeyword):
    """
    Class for file keywords.
    """

    def __init__(self, ssh_connection: SSHConnection):
        self.ssh_connection = ssh_connection

    def generate_file_from_template(self, template_file: str, replacement_dictionary: dict, target_file_name: str, target_remote_location: str) -> str:
        """
        Generates a file from a Jinja2 template and uploads it to the remote host.

        Args:
            template_file (str): Path to the Jinja2 template file.
            replacement_dictionary (dict): Dictionary of placeholder keys and replacement values.
            target_file_name (str): Name of the generated file.
            target_remote_location (str): Remote directory path where the file will be uploaded.

        Returns:
            str: Remote path of the uploaded file.
        """
        with open(template_file, "r") as f:
            rendered = Template(f.read()).render(replacement_dictionary)
        log_folder = ConfigurationManager.get_logger_config().get_test_case_resources_log_location()
        local_path = os.path.join(log_folder, target_file_name)
        with open(local_path, "w") as f:
            f.write(rendered)
        get_logger().log_info(f"Generated file from template: {local_path}")
        target_remote_file = f"{target_remote_location}/{target_file_name}"
        self.upload_file(local_path, target_remote_file)
        return target_remote_file

    def download_file(self, remote_file_path: str, local_file_path: str) -> bool:
        """
        Method to download a file from the remote host on which the SSH connection is established.

        Args:
            remote_file_path (str): Absolute path of the file to download.
            local_file_path (str): Absolute path (incl file name) to be copied to.

        Returns:
            bool: True if download is successful, False otherwise.

        Raises:
            KeywordException: if unable to copy file.
        """
        try:
            sftp_client = self.ssh_connection.get_sftp_client()
            sftp_client.get(remote_file_path, local_file_path)
        except Exception as e:
            get_logger().log_error(f"Exception while downloading remote file [{remote_file_path}] to [{local_file_path}]. {e}")
            raise KeywordException(f"Exception while downloading remote file [{remote_file_path}] to [{local_file_path}]. {e}")
        return True

    def upload_file(self, local_file_path: str, remote_file_path: str, overwrite: bool = True) -> bool:
        """
        Method to upload a file.

        It will upload from the local host to the remote host on which the SSH connection
        is established.

        Args:
            local_file_path (str): Absolute path for the file to be uploaded.
            remote_file_path (str): Absolute path (incl file name) to upload to.
            overwrite (bool): Whether to overwrite if it already exists.

        Returns:
            bool: True if upload is successful, False otherwise.

        Raises:
            KeywordException: if unable to upload file.
        """
        try:
            if overwrite or not self.file_exists(remote_file_path):
                sftp_client = self.ssh_connection.get_sftp_client()
                sftp_client.put(local_file_path, remote_file_path)
        except Exception as e:
            get_logger().log_error(f"Exception while uploading local file [{local_file_path}] to [{remote_file_path}]. {e}")
            raise KeywordException(f"Exception while uploading local file [{local_file_path}] to [{remote_file_path}]. {e}")
        return True

    def file_exists(self, file_name: str) -> bool:
        """
        Checks if the file exists.

        Args:
            file_name (str): the filename.

        Returns:
            bool: True if exists, False otherwise.

        Raises:
            KeywordException: If no SFTP client can be obtained (e.g. the host is unreachable). This is
                deliberately not reported as "file does not exist".
        """
        # Obtain the client outside the try block: only a failing stat() means the file is missing.
        # A connection failure must surface as its own error, not as a false "does not exist".
        sftp_client = self.ssh_connection.get_sftp_client()
        try:
            sftp_client.stat(file_name)
        except IOError:
            get_logger().log_info(f"{file_name} does not exist.")
            return False

        get_logger().log_info(f"{file_name} exists.")
        return True

    def is_valid_gzip(self, file_path: str) -> bool:
        """
        Checks whether a file is a valid, uncorrupted gzip archive.

        Runs 'gzip -t' (test mode), which decompresses the archive to verify
        its integrity without writing any output. A truncated or corrupt file
        (e.g. left behind by a partial download) exits non-zero. The return
        code is inspected without validating it, so a bad file returns False
        rather than raising.

        Args:
            file_path (str): Absolute path to the file to test.

        Returns:
            bool: True if the file is a valid gzip archive, False otherwise.
        """
        get_logger().log_info(f"Testing gzip integrity of {file_path}")
        self.ssh_connection.send(f"gzip -t {shlex.quote(file_path)}")
        is_valid = self.ssh_connection.get_return_code() == 0
        if is_valid:
            get_logger().log_info(f"{file_path} is a valid gzip archive.")
        else:
            get_logger().log_info(f"{file_path} is not a valid gzip archive.")
        return is_valid

    def create_file_with_echo(self, file_name: str, content: str) -> bool:
        """
        Creates a file based on its content with the echo command.

        Note: Only suitable for simple single-line content without special characters.

        Args:
            file_name (str): the file name.
            content (str): content to be added in the file.

        Returns:
            bool: True if create successful, False otherwise.
        """
        self.ssh_connection.send(f"echo '{content}' > {file_name}")
        return self.file_exists(file_name)

    def create_file_with_heredoc(self, file_path: str, content: str, delimiter: str = "EOF", is_sudo: bool = False) -> bool:
        """
        Create file with heredoc.

        Args:
            file_path (str): path to the file
            content (str): content of the file
            delimiter (str): heredoc delimiter (default: EOF)
            is_sudo (bool): whether to use sudo for file creation (default: False)

        Returns:
            bool: True if file created successfully
        """
        cmd = f"cat > {file_path} << '{delimiter}'\n{content}\n{delimiter}"
        if is_sudo:
            self.ssh_connection.send_as_sudo(cmd)
            return self.validate_file_exists_with_sudo(file_path)
        else:
            self.ssh_connection.send(cmd)
            return self.file_exists(file_path)

    def delete_file(self, file_name: str) -> bool:
        """
        Deletes the file.

        Args:
            file_name (str): the file name.

        Returns:
            bool: True if delete successful, False otherwise.
        """
        self.ssh_connection.send_as_sudo_non_interactive(f"rm {shlex.quote(file_name)}")
        return self.file_exists(file_name)

    def delete_file_if_present(self, file_name: str) -> bool:
        """Delete a file only if it exists ("check first, then act").

        Safe for cleanup: skips missing/empty paths instead of running 'rm' on a
        non-existent file (plain 'rm' would error). Follows the check-first
        pattern using file_exists() rather than swallowing an rm failure.

        Args:
            file_name (str): The file path to delete. Empty/None is treated as nothing to do.

        Returns:
            bool: True if the file is absent after the call (deleted or never existed),
                False if the file still exists after attempting deletion.
        """
        if not file_name:
            return True
        if not self.file_exists(file_name):
            get_logger().log_info(f"{file_name} not present; nothing to delete")
            return True
        return not self.delete_file(file_name)

    def delete_directory(self, directory_path: str) -> bool:
        """Remove directory and all its contents.

        Args:
            directory_path (str): Directory path to remove.

        Returns:
            bool: True if delete successful, False otherwise.
        """
        cleanup_cmd = f"rm -rf {shlex.quote(directory_path)}"
        self.ssh_connection.send(cleanup_cmd)
        return not self.file_exists(directory_path)

    def get_files_in_dir(self, file_dir: str, is_sudo: bool = False) -> list[str]:
        """
        Gets a list of filenames in the given dir.

        Args:
            file_dir (str): the directory.
            is_sudo (bool): run the list command in bash as sudo.

        Returns:
            list[str]: list of filenames.
        """
        if is_sudo:
            output = self.ssh_connection.send_as_sudo(f"ls {file_dir}")
            return [line.strip() for line in output if line.strip() and not line.strip().endswith("$")]

        sftp_client = self.ssh_connection.get_sftp_client()
        return sftp_client.listdir(file_dir)

    def get_directory_size_kb(self, directory_path: str, exclude_dirs: Optional[list[str]] = None, is_sudo: bool = True) -> int:
        """Return the apparent size of a directory in KiB using ``du -sk``.

        Optionally applies one or more ``--exclude`` patterns, mirroring how the
        platform backup playbook estimates the size of the directories it will
        archive. This lets a test independently reconcile the size the playbook
        reports for a directory (e.g. ``/opt/dc-vault``) against the directory's
        real size with the same exclusions applied.

        Args:
            directory_path (str): Absolute path of the directory to measure.
            exclude_dirs (Optional[list[str]]): Paths/patterns to pass as ``--exclude``. Defaults to None.
            is_sudo (bool): Run ``du`` with sudo (required for root-owned paths such
                as ``/opt/dc-vault``). Defaults to True.

        Returns:
            int: Directory size in KiB (the first column of ``du -sk``).

        Raises:
            KeywordException: If the ``du`` output cannot be parsed into an integer.
        """
        exclude_args = ""
        if exclude_dirs:
            exclude_args = " " + " ".join(f"--exclude {shlex.quote(pattern)}" for pattern in exclude_dirs)
        command = f"du -sk {shlex.quote(directory_path)}{exclude_args} | awk 'NR==1{{print $1}}'"

        if is_sudo:
            output = self.ssh_connection.send_as_sudo_non_interactive(f"bash -c {shlex.quote(command)}")
        else:
            output = self.ssh_connection.send(command)

        for line in output:
            stripped = line.strip()
            if stripped.isdigit():
                return int(stripped)
        raise KeywordException(f"Could not parse directory size from du output for [{directory_path}]: {output}")

    def read_large_file(self, file_name: str, grep_pattern: str = None) -> list[str]:
        """
        Function to read large files and filter.

        We are timing out when reading files over 10000 lines. This function will read the lines in batches.
        The grep pattern will filter lines using grep. If none is specified, all lines are returned.

        Args:
            file_name (str): the full path and filename ex. /var/log/user.log.
            grep_pattern (str): the pattern to use to filter lines ex. 'ptp4l\\|phc2sys'.

        Returns:
            list[str]: The output of the file.
        """
        total_output = []
        start_line = 1  # start at line 1
        end_line = 10000  # we can handle 10000 lines without issue
        end_time = time.time() + 300

        grep_arg = ""
        if grep_pattern:
            grep_arg = f"| grep {grep_pattern}"

        while time.time() < end_time:
            output = self.ssh_connection.send(f"sed -n '{start_line},{end_line}p' {file_name} {grep_arg}")
            if not output:  # if we get no more output we are at end of file
                break
            total_output.extend(output)
            start_line = end_line + 1
            end_line = end_line + 10000

        return total_output

    def read_file(self, file_path: str) -> list[str]:
        """
        Read the contents of a file.

        Args:
            file_path (str): The absolute path to the file.

        Returns:
            list[str]: The lines of the file.
        """
        return self.ssh_connection.send(f"cat {file_path}")

    def read_file_with_sudo(self, file_path: str) -> list[str]:
        """
        Read the contents of a file using sudo.

        Args:
            file_path (str): The absolute path to the file.

        Returns:
            list[str]: The lines of the file.
        """
        return self.ssh_connection.send_as_sudo(f"cat {file_path}")

    def read_file_patterns(self, file_patterns: list[str], max_file_bytes: int = 4096, use_sudo: bool = False) -> HeadFilesOutput:
        """Read many small files in one SSH command using ``head -v``.

        Patterns that match nothing are expected on heterogeneous hardware, so a
        missing file is ignored and only the files that exist are returned. Every
        other failure, such as a permission error or a failed SSH command, raises.

        Args:
            file_patterns (list[str]): Absolute paths or glob patterns to expand remotely.
            max_file_bytes (int): Maximum bytes read from each matching file.
            use_sudo (bool): Read as root, for root-only files such as some ``/sys/module`` parameters.
                Defaults to False.

        Returns:
            HeadFilesOutput: Parsed path-to-content mapping.

        Raises:
            ValueError: If no patterns are given, a pattern contains unsupported characters, or the limit is not positive.
            KeywordException: If ``head`` exits with a status other than 0 (all files read)
                or 1 (some files missing), or reports an error other than a missing file.
        """
        if not file_patterns or max_file_bytes <= 0:
            raise ValueError("File patterns and a positive byte limit are required")
        if any(not re.fullmatch(r"/[A-Za-z0-9_./*?\[\]-]+", pattern) for pattern in file_patterns):
            raise ValueError("File patterns must be absolute paths with supported characters")
        command = f"head -v -c {max_file_bytes} -- {' '.join(file_patterns)} 2>&1"
        if use_sudo:
            # The inner shell keeps head's diagnostics on stdout; the sudo wrapper discards only sudo's own stderr.
            raw_output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(command)}")
        else:
            raw_output = self.ssh_connection.send(command)
        output = HeadFilesOutput(raw_output)
        return_code = self.ssh_connection.get_return_code()
        # head exits 1 when any pattern is unmatched, which is expected here.
        if return_code not in (0, 1) or output.get_errors():
            raise KeywordException(f"Failed to read files {file_patterns}: return code {return_code}, errors {output.get_errors()}")
        return output

    def read_file_with_pattern_range(self, file_path: str, start: str, end: str, grep_pattern: str = None) -> list[str]:
        """
        Read the contents of a file between start and end patterns.

        Args:
            file_path (str): The absolute path to the file.
            start (str): The absolute path to the file.
            end (str): The absolute path to the file.
            grep_pattern (str): the pattern to use to filter lines.

        Returns:
            list[str]: The output of the file.
        """
        grep_arg = ""
        if grep_pattern:
            grep_arg = f"| grep {grep_pattern}"
        return self.ssh_connection.send(f"sed -n '/{start}/,/{end}/p' {file_path} {grep_arg}")

    def get_file_line_count(self, file_path: str) -> int:
        """Return the current number of lines in a file.

        Intended to bookmark a log file before an operation so that only lines
        appended afterwards are read later (see read_file_from_line). Using a line
        offset avoids depending on log-line timestamp formats, which vary between
        components.

        Args:
            file_path (str): Absolute path to the file (e.g. '/var/log/sysinv.log').

        Returns:
            int: Number of lines currently in the file, or 0 if it is empty or absent.
        """
        output = self.ssh_connection.send(f"wc -l < {shlex.quote(file_path)} 2>/dev/null || echo 0")
        if not output:
            return 0
        return int(output[0].strip() or 0)

    def read_file_from_line(self, file_path: str, start_line: int, grep_pattern: str = None) -> list[str]:
        """Read lines of a file starting after a given line number.

        Reads from line 'start_line + 1' to the end of the file, optionally
        filtering with a fixed-string (literal) grep. Pair with get_file_line_count
        taken before an operation to read only newly appended lines, independent of
        any timestamp format in the file. The path and pattern are shell-quoted and
        the grep uses '-F' so regex metacharacters (e.g. '.') match literally; a
        trailing '|| true' keeps a non-matching grep from surfacing as a failure.

        Args:
            file_path (str): Absolute path to the file (e.g. '/var/log/sysinv.log').
            start_line (int): Number of pre-existing lines to skip; reading begins at the next line.
            grep_pattern (str): Optional literal string to filter matching lines.

        Returns:
            list[str]: The matching lines appended after start_line, or an empty list if none.
        """
        pipeline = f"tail -n +{start_line + 1} {shlex.quote(file_path)} 2>/dev/null"
        if grep_pattern:
            pipeline += f" | grep -F -- {shlex.quote(grep_pattern)}"
        pipeline += " || true"
        return self.ssh_connection.send(pipeline)

    def get_file_line_count_with_sudo(self, file_path: str) -> int:
        """Return the current number of lines in a root-only file.

        Sudo counterpart of get_file_line_count, for files that sysadmin cannot
        read directly (for example logs under /var/log/dcmanager).

        Args:
            file_path (str): Absolute path to the file.

        Returns:
            int: Number of lines currently in the file, or 0 if it is empty or absent.
        """
        count_command = f"wc -l < {shlex.quote(file_path)} 2>/dev/null || echo 0"
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(count_command)}")
        for line in output:
            stripped = line.strip()
            if stripped.isdigit():
                return int(stripped)
        return 0

    def read_file_from_line_with_sudo(self, file_path: str, start_line: int, grep_pattern: str = None) -> list[str]:
        """Read lines of a root-only file starting after a given line number.

        Sudo counterpart of read_file_from_line. Pair it with
        get_file_line_count_with_sudo taken before an operation to read only the
        lines appended afterwards. The grep, when given, is a fixed-string match.

        Args:
            file_path (str): Absolute path to the file.
            start_line (int): Number of pre-existing lines to skip; reading begins at the next line.
            grep_pattern (str): Optional literal string to filter matching lines.

        Returns:
            list[str]: The matching lines appended after start_line, or an empty list if none.
        """
        pipeline = f"tail -n +{start_line + 1} {shlex.quote(file_path)} 2>/dev/null"
        if grep_pattern:
            pipeline += f" | grep -F -- {shlex.quote(grep_pattern)}"
        pipeline += " || true"
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(pipeline)}")
        return [line for line in output if line.strip()]

    def find_in_tgz(self, file_path: str, grep_pattern: str, is_sudo: bool = False) -> int:
        """
        Searches for a string in tgz file

        Args:
            file_path (str): The absolute path to the file.
            grep_pattern (str): Pattern to be searched.
            is_sudo (bool): Read the tarball with sudo. Required when the tarball
                lives under a root-only directory (e.g. /opt/dc-vault/backups).
                Defaults to False.

        Returns:
            int: Number of matches found.
        """
        if is_sudo:
            # Wrap the whole pipeline in `bash -c` so it runs under a single sudo;
            # otherwise only `tar` is elevated and sudo's password prompt leaks
            # into the pipe and corrupts the count.
            pipeline = f"tar -tf {shlex.quote(file_path)} | grep {shlex.quote(grep_pattern)} | wc -l"
            output = self.ssh_connection.send_as_sudo_non_interactive(f"bash -c {shlex.quote(pipeline)}")
            for line in output:
                stripped = line.strip()
                if stripped.isdigit():
                    return int(stripped)
            return 0

        matches = int(self.ssh_connection.send(f"tar -tf {file_path} | grep {grep_pattern} | wc -l")[0].strip("\n"))
        return matches

    def validate_file_exists_with_sudo(self, path: str) -> bool:
        """
        Validates whether a file or directory exists at the specified path using sudo.

        Args:
            path (str): The path to the file or directory.

        Returns:
            bool: True if the file/directory exists, False otherwise.

        Raises:
            KeywordException: If there is an error executing the SSH command.
        """
        try:
            # Non-interactive sudo discards stderr, so rely on the return code.
            # The path is left unquoted so callers can pass glob patterns.
            self.ssh_connection.send_as_sudo_non_interactive(f"ls -d {path}")
            return self.ssh_connection.get_return_code() == 0

        except Exception as e:
            get_logger().log_error(f"Failed to check file existence at {path}: {e}")
            raise KeywordException(f"Failed to check file existence at {path}: {e}")

    def concatenate_files_with_sudo(self, file1_path: str, file2_path: str, output_path: str) -> bool:
        """
        Concatenate two files and store the result in a specified location using sudo.

        Args:
            file1_path (str): Path to the first file.
            file2_path (str): Path to the second file.
            output_path (str): Path where the concatenated result should be stored.

        Returns:
            bool: True if concatenation is successful, False otherwise.

        Raises:
            KeywordException: If there is an error executing the command.
        """
        try:
            cmd = f"cat {file1_path} {file2_path} > {output_path}"
            self.ssh_connection.send_as_sudo(cmd)
            return self.validate_file_exists_with_sudo(output_path)
        except Exception as e:
            get_logger().log_error(f"Failed to concatenate files {file1_path} and {file2_path} to {output_path}: {e}")
            raise KeywordException(f"Failed to concatenate files {file1_path} and {file2_path} to {output_path}: {e}")

    def create_directory(self, dir_path: str) -> bool:
        """
        Create a directory if it does not already exist (non-sudo).

        Args:
            dir_path (str): Absolute path to the directory to create.

        Returns:
            bool: True if directory exists or was created successfully.
        """
        if self.file_exists(dir_path):
            get_logger().log_info(f"Directory already exists: {dir_path}")
            return True

        self.ssh_connection.send(f"mkdir -p {dir_path}")
        return self.file_exists(dir_path)

    def create_private_directory(self, dir_path: str) -> None:
        """Create a directory that only the current user can read, write or enter (mode 700).

        For files such as private keys that other users on the host must not read. The mode is
        set even if the directory already exists.

        Args:
            dir_path (str): Absolute path to the directory to create.
        """
        quoted_path = shlex.quote(dir_path)
        self.ssh_connection.send(f"mkdir -p {quoted_path} && chmod 700 {quoted_path}")
        self.validate_success_return_code(self.ssh_connection)

    def create_directory_with_sudo(self, dir_path: str) -> bool:
        """
        Create a directory using sudo if it does not already exist.

        Args:
            dir_path (str): Absolute path to the directory to create.

        Returns:
            bool: True if directory exists or was created successfully.
        """
        if self.validate_file_exists_with_sudo(dir_path):
            get_logger().log_info(f"Directory already exists: {dir_path}")
            return True

        self.ssh_connection.send_as_sudo_non_interactive(f"mkdir -p {shlex.quote(dir_path)}")
        return self.validate_file_exists_with_sudo(dir_path)

    def delete_folder_with_sudo(self, folder_path: str) -> bool:
        """
        Deletes the folder.

        Args:
            folder_path (str): path to the folder.

        Returns:
            bool: True if delete successful, False otherwise.
        """
        self.ssh_connection.send_as_sudo(f"rm -r -f {folder_path}")
        return self.validate_file_exists_with_sudo(folder_path)

    def rename_file(self, old_file_name: str, new_file_name: str):
        """
        Renames the file.

        Args:
            old_file_name (str): path to file to be renamed
            new_file_name (str): path to be set for renamed file
        """
        self.ssh_connection.send_as_sudo(f"mv {old_file_name} {new_file_name}")

    def move_file(self, source: str, destination: str, sudo: bool = False) -> None:
        """
        Move file or directory from source to destination.

        Args:
            source (str): Source file or directory path.
            destination (str): Destination file or directory path.
            sudo (bool): Whether to use sudo privileges. Defaults to False.
        """
        if sudo:
            self.ssh_connection.send_as_sudo_non_interactive(f"mv {source} {destination}")
        else:
            self.ssh_connection.send(f"mv {source} {destination}")
        self.validate_success_return_code(self.ssh_connection)

    def write_secret_file(self, secret: str) -> str:
        """Write a secret to an owner-only file on the target host over SFTP.

        Tools such as sshpass can read a secret from a file, so the secret is never part
        of a command line. The SSH connection logs every command it sends, and ps shows them.
        The parameter name ends in "secret" so the keyword log masks the value.

        Args:
            secret (str): Secret to write.

        Returns:
            str: Path of the secret file on the target host.
        """
        secret_file = f"/tmp/.secret_{secrets.token_hex(8)}"
        sftp_client = self.ssh_connection.get_sftp_client()
        try:
            with sftp_client.open(secret_file, "w") as secret_handle:
                secret_handle.chmod(0o600)
                secret_handle.write(secret)
        except Exception:
            # Do not leave a partly written secret behind on the target host.
            self.remove_secret_file(secret_file)
            raise
        return secret_file

    def read_secret_file(self, file_path: str) -> list[str]:
        """Read a file that holds secrets over SFTP, so its contents are not written to the SSH log.

        Use this instead of read_file for files such as bootstrap overrides that hold
        keys or passwords; read_file runs cat, whose output the SSH connection logs.

        Args:
            file_path (str): Path of the file on the target host.

        Returns:
            list[str]: The file lines, without line endings.
        """
        with self.ssh_connection.get_sftp_client().open(file_path, "r") as file_handle:
            return file_handle.read().decode().splitlines()

    def remove_secret_file(self, file_path: str) -> None:
        """Remove a secret file written by write_secret_file.

        Cleanup is best effort. A failure is logged as a warning and not raised, so it
        cannot hide the error from the operation that used the secret file.

        Args:
            file_path (str): Path of the secret file on the target host.
        """
        try:
            self.ssh_connection.get_sftp_client().remove(file_path)
        except FileNotFoundError:
            get_logger().log_debug(f"Secret file {file_path} does not exist, nothing to remove")
        except Exception as e:
            # Teardown is best effort. A dead SFTP session can raise paramiko or socket errors, not only OSError.
            get_logger().log_warning(f"Could not remove secret file {file_path}: {e}")

    def rsync_to_remote_server(self, local_dest_path: str, remote_server: str, remote_user: str, remote_password: str, remote_path: str, recursive: bool = False, rsync_options: str = "") -> None:
        """
        Rsync a file or directory to a remote server from the target host.

        This method runs rsync on the host associated with the current SSHConnection
        (self.ssh_connection). It initiates an outbound connection to the remote server
        using sshpass for authentication, allowing flexible copying of files or directories
        to external sources from the target host.

        Default rsync options are '-avz' (archive mode, verbose, compression). Additional options
        can be appended if needed to support scenarios like progress display, bandwidth throttling, or cleanup.

        Args:
            local_dest_path (str): Absolute path on the target host where the file or directory should be copied.
            remote_server (str): Remote server IP address or hostname.
            remote_user (str): Username to authenticate with the remote server.
            remote_password (str): Password to authenticate with the remote server.
            remote_path (str): Absolute path to the file or directory on the remote server.
            recursive (bool, optional): Whether to copy directories recursively by adding 'r' to options. Defaults to False.
            rsync_options (str, optional): Additional rsync command-line options (e.g., "--progress", "--bwlimit=10000"). Defaults to "".

        Raises:
            KeywordException: If the rsync operation fails due to SSH, rsync, or connection issues.
        """
        opts = "-avz"
        if recursive:
            opts += "r"

        if rsync_options:
            opts += f" {rsync_options}"

        # Handle IPv6 addresses by wrapping them in brackets
        if ":" in remote_server and not remote_server.startswith("["):
            remote_server = f"[{remote_server}]"

        password_file = None
        try:
            password_file = self.write_secret_file(remote_password)
            cmd = f"sshpass -f {password_file} rsync {opts} -e 'ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10' {local_dest_path} {remote_user}@{remote_server}:{remote_path}"

            get_logger().log_info(f"Executing rsync command: {cmd}")

            self.ssh_connection.send(cmd)
            self.validate_success_return_code(self.ssh_connection)
        except Exception as e:
            get_logger().log_error(f"Failed to rsync file from {local_dest_path} to {remote_user}@{remote_server}:{remote_path}: {e}")
            raise KeywordException(f"Failed to rsync file from {local_dest_path} to {remote_user}@{remote_server}:{remote_path}: {e}") from e
        finally:
            if password_file:
                self.remove_secret_file(password_file)

    def rsync_from_remote_server(self, remote_server: str, remote_user: str, remote_password: str, remote_path: str, local_dest_path: str, recursive: bool = False, rsync_options: str = "", command_timeout: int = None) -> None:
        """
        Rsync a file or directory from a remote server to the target host.

        This method runs rsync on the host associated with the current SSHConnection
        (self.ssh_connection). It initiates an outbound connection to the remote server
        using sshpass for authentication, allowing flexible copying of files or directories
        from external sources to the target host.

        Default rsync options are '-avz' (archive mode, verbose, compression). Additional options
        can be appended if needed to support scenarios like progress display, bandwidth throttling, or cleanup.

        Args:
            remote_server (str): Remote server IP address or hostname.
            remote_user (str): Username to authenticate with the remote server.
            remote_password (str): Password to authenticate with the remote server.
            remote_path (str): Absolute path to the file or directory on the remote server.
            local_dest_path (str): Absolute path on the target host where the file or directory should be copied.
            recursive (bool, optional): Whether to copy directories recursively by adding 'r' to options. Defaults to False.
            rsync_options (str, optional): Additional rsync command-line options (e.g., "--progress", "--bwlimit=10000"). Defaults to "".
            command_timeout (int, optional): SSH command timeout in seconds. Defaults to None (framework default).

        Raises:
            KeywordException: If the rsync operation fails due to SSH, rsync, or connection issues.
        """
        opts = "-avz"
        if recursive:
            opts += "r"

        if rsync_options:
            opts += f" {rsync_options}"

        # Handle IPv6 addresses by wrapping them in brackets
        if ":" in remote_server and not remote_server.startswith("["):
            remote_server = f"[{remote_server}]"

        password_file = None
        try:
            password_file = self.write_secret_file(remote_password)
            cmd = f"sshpass -f {password_file} rsync {opts} -e 'ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10' {remote_user}@{remote_server}:{remote_path} {local_dest_path}"

            get_logger().log_info(f"Executing rsync command: {cmd}")

            self.ssh_connection.send(cmd, command_timeout=command_timeout)
            self.validate_success_return_code(self.ssh_connection)
        except Exception as e:
            get_logger().log_error(f"Failed to rsync file from {remote_user}@{remote_server}:{remote_path} to {local_dest_path}: {e}")
            raise KeywordException(f"Failed to rsync file from {remote_user}@{remote_server}:{remote_path} to {local_dest_path}: {e}") from e
        finally:
            if password_file:
                self.remove_secret_file(password_file)

        return True

    def copy_file(self, src_file: str, dest_file: str, sudo: bool = False):
        """Copies a file from the source path to the destination path.

        Args:
            src_file  (str): The source file path.
            dest_file (str): The destination file path.
            sudo (bool): Whether to use sudo privileges. Defaults to False.
        """
        if sudo:
            self.ssh_connection.send_as_sudo(f"cp {src_file} {dest_file}")
        else:
            self.ssh_connection.send(f"cp {src_file} {dest_file}")

    def make_executable(self, file_path: str) -> None:
        """Make file executable.

        Args:
            file_path (str): Path to file to make executable.
        """
        self.ssh_connection.send(f"chmod +x {file_path}")
        self.validate_success_return_code(self.ssh_connection)

    def create_file_to_fill_disk_space(self, dest_dir: str = "/opt/dc-vault", file_size: int = None) -> str:
        """Create a large file in a directory, either of a fixed size or to fill the disk.

        Two modes:
          - ``file_size`` provided: create a file of exactly ``file_size`` MB. The
            created file's size is validated directly (not the remaining disk
            space), so this works regardless of how large the underlying
            filesystem is. Used to push a directory past a size precheck.
          - ``file_size`` omitted: fill the filesystem backing ``dest_dir`` until
            it is nearly full (``dd`` stops at ENOSPC), leaving too little space
            for a backup to succeed.

        Args:
            dest_dir (str): Directory where the file is created.
            file_size (int): Size of the file to create in MB. When None, the disk is filled.

        Returns:
            str: Created file path.
        """
        path_to_file = f"{dest_dir}/giant_test_file"
        # dd on a large/empty filesystem can take well over the default SSH read
        # window; give it a generous command timeout so the write is not cut off.
        dd_command_timeout = 600

        if file_size:
            get_logger().log_info(f"Creating file '{path_to_file}' with fixed size {file_size} MB")
            self.ssh_connection.send_as_sudo(f"dd if=/dev/zero of={path_to_file} bs=1M count={file_size}", command_timeout=dd_command_timeout)

            def get_created_file_size_mb() -> int:
                size_bytes = self.ssh_connection.send_as_sudo(f"stat -c %s {path_to_file}")[0].strip("\n")
                return int(int(size_bytes) / (1024 * 1024))

            validate_equals_with_retry(get_created_file_size_mb, file_size, f"Created file '{path_to_file}' size in MB", timeout=10, polling_sleep_time=1)
            return path_to_file

        def get_remaining_space() -> int:
            get_space_cmd = f"echo $(($(stat -f --format=\"%a*%S\" {dest_dir}))) | awk '{{print int($1 / (1024*1024))}}'"
            return int(self.ssh_connection.send_as_sudo(get_space_cmd)[0].strip("\n"))

        available_space_mb = get_remaining_space()
        get_logger().log_info(f"Filling '{dest_dir}' (approx {available_space_mb} MB free) to leave the disk nearly full")
        # No count: dd writes until the filesystem is full (ENOSPC), which is the
        # reliable way to leave minimal free space regardless of quotas.
        self.ssh_connection.send_as_sudo(f"dd if=/dev/zero of={path_to_file} bs=1M", command_timeout=dd_command_timeout)

        remaining = get_remaining_space()
        validate_less_than_or_equal(remaining, 256, f"Remaining size is {remaining} MB. Expected <= 256 MB")
        return path_to_file

    def fill_disk_to_percentage(self, dest_dir: str, target_percentage: int, file_name: str = "collect_fill_file") -> str:
        """Fill the filesystem backing ``dest_dir`` up to a target usage percentage.

        Reads current usage via ``DfKeywords`` and writes a single file sized to
        bring usage up to ``target_percentage``. If usage is already at or above
        the target, no file is written and the (non-existent) path is still
        returned so callers can delete it unconditionally in teardown.

        Args:
            dest_dir (str): Directory on the target filesystem to fill.
            target_percentage (int): Desired filesystem usage percentage (e.g. 77).
            file_name (str): Name of the fill file created in ``dest_dir``.

        Returns:
            str: Path of the fill file (``<dest_dir>/<file_name>``).
        """
        path_to_file = f"{dest_dir}/{file_name}"
        usage = DfKeywords(self.ssh_connection).get_disk_usage(dest_dir).get_first_entry()
        total_kb = usage.get_total_kb()
        used_kb = usage.get_used_kb()
        current_pct = usage.get_usage_percentage()
        get_logger().log_info(f"'{dest_dir}' usage is {current_pct}% (used {used_kb} KB of {total_kb} KB); target {target_percentage}%")

        if current_pct >= target_percentage:
            get_logger().log_info(f"'{dest_dir}' already at/above {target_percentage}%; no fill needed")
            return path_to_file

        target_used_kb = int(total_kb * target_percentage / 100)
        fill_mb = int((target_used_kb - used_kb) / 1024)
        if fill_mb <= 0:
            return path_to_file

        dd_command_timeout = 600
        get_logger().log_info(f"Writing {fill_mb} MB to '{path_to_file}' to reach {target_percentage}% usage")
        self.ssh_connection.send_as_sudo(f"dd if=/dev/zero of={path_to_file} bs=1M count={fill_mb}", command_timeout=dd_command_timeout)
        new_pct = DfKeywords(self.ssh_connection).get_disk_usage(dest_dir).get_first_entry().get_usage_percentage()
        get_logger().log_info(f"'{dest_dir}' usage after fill: {new_pct}%")
        return path_to_file

    def remove_reserved_blocks(self, device: str) -> int:
        """Remove reserved blocks from filesystem to enable disk space filling."""
        output = self.ssh_connection.send_as_sudo(f"tune2fs -l {device} | grep 'Reserved block count'")
        reserved = int(output[0].split()[-1])
        self.ssh_connection.send_as_sudo(f"tune2fs -r 0 {device}")
        return reserved

    def restore_reserved_blocks(self, device: str, reserved: int) -> None:
        """Restore reserved blocks to filesystem."""
        self.ssh_connection.send_as_sudo(f"tune2fs -r {reserved} {device}")

    def validate_file_content(self, file_path: str, expected_lines: list[str]) -> bool:
        """
        Validates that file contains all expected lines.

        Args:
            file_path (str): Path to the file to validate.
            expected_lines (list[str]): List of expected lines in the file.

        Returns:
            bool: True if all expected lines are present, False otherwise.
        """
        actual_content = self.read_file(file_path)
        for expected_line in expected_lines:
            found = any(expected_line in line.strip() for line in actual_content)
            if not found:
                get_logger().log_error(f"Expected line '{expected_line}' not found in {file_path}")
                return False
        return True

    def sync_files(self) -> None:
        """Sync all created files befor triggering Kernel crash"""
        self.ssh_connection.send("sync")
        self.validate_success_return_code(self.ssh_connection)

    def upload_files_to_directory(self, resources: list[tuple[str, str]], remote_dir: str) -> list[str]:
        """Upload multiple files to a remote directory.

        Creates the remote directory if it does not exist, then uploads each
        file to the specified location.

        Args:
            resources (list[tuple[str, str]]): List of (local_path, remote_filename) tuples.
            remote_dir (str): Remote directory where files will be uploaded.

        Returns:
            list[str]: List of remote file paths that were uploaded.

        Raises:
            KeywordException: If the remote directory cannot be created.
        """
        if not self.create_directory(remote_dir):
            raise KeywordException(f"Failed to create remote directory: {remote_dir}")
        remote_paths = []
        for local_path, remote_filename in resources:
            remote_path = f"{remote_dir}/{remote_filename}"
            get_logger().log_info(f"Uploading '{local_path}' to '{remote_path}'")
            self.upload_file(local_path, remote_path)
            remote_paths.append(remote_path)
        return remote_paths

    def compress_and_remove_directory(self, local_dir: str) -> Optional[str]:
        """Archive a local directory to a ``.tar.gz`` and remove the original.

        Creates a gzip-compressed tar archive of *local_dir* using
        ``shutil.make_archive``, logs the output path, then removes the
        original directory with ``shutil.rmtree``.  If *local_dir* does not
        exist the method logs a warning and returns ``None`` — this makes it
        safe to call idempotently from both setup (compress stale results)
        and teardown (compress current run).

        Args:
            local_dir (str): Absolute path to the local directory to compress,
                e.g. ``/var/log/automation/<run-id>/<test>/system_logs``.

        Returns:
            Optional[str]: Absolute path to the created ``.tar.gz`` file, or
                ``None`` if *local_dir* did not exist.
        """
        if not os.path.isdir(local_dir):
            get_logger().log_info(f"compress_and_remove_directory: '{local_dir}' does not exist — nothing to compress")
            return None

        base_dir = os.path.dirname(local_dir)
        archive_name = os.path.basename(local_dir)
        archive_base = os.path.join(base_dir, archive_name)

        get_logger().log_info(f"Compressing '{local_dir}/' → '{archive_base}.tar.gz'")
        archive_path = shutil.make_archive(archive_base, "gztar", root_dir=base_dir, base_dir=archive_name)
        get_logger().log_info(f"Compressed archive: {archive_path}")
        shutil.rmtree(local_dir)
        get_logger().log_info(f"Removed source directory: {local_dir}")
        return archive_path

    def remove_line_matching(self, file_path: str, pattern: str) -> None:
        """Remove all lines matching a pattern from a remote file.

        Uses sed to delete lines in-place on the remote host.

        Args:
            file_path (str): Remote file path.
            pattern (str): Regex pattern for sed to match lines to delete.
        """
        self.ssh_connection.send(f"sed -i '\\|{pattern}|d' {file_path}")
        self.validate_success_return_code(self.ssh_connection)

    def replace_line_matching(self, file_path: str, pattern: str, replacement: str) -> None:
        """Replace lines matching a pattern in a remote file.

        Uses sed to perform in-place substitution on the remote host.

        Args:
            file_path (str): Remote file path.
            pattern (str): Regex pattern for sed to match.
            replacement (str): Replacement string.
        """
        self.ssh_connection.send(f"sed -i 's|{pattern}|{replacement}|' {file_path}")
        self.validate_success_return_code(self.ssh_connection)

    def append_to_file(self, file_path: str, content: str) -> None:
        """Append content to a remote file.

        Args:
            file_path (str): Remote file path.
            content (str): Content to append (may contain newlines).
        """
        self.ssh_connection.send(f"printf '%s\n' '{content}' >> {file_path}")
        self.validate_success_return_code(self.ssh_connection)

    def grep_file_with_sudo(self, file_path: str, pattern: str) -> str:
        """Read matching lines from a root-owned config file using sudo grep.

        Fills the gap between read_large_file (grep but no sudo) and
        read_file_with_sudo (sudo but no grep). Useful for large config
        files where reading the entire file would exceed SSH buffer limits.

        Args:
            file_path (str): Absolute path to the config file.
            pattern (str): Grep-compatible regex pattern.

        Returns:
            str: Matching lines from the file, or empty string if no match.
        """
        output = self.ssh_connection.send_as_sudo(f"grep -E '{pattern}' {file_path} || true")
        raw = "\n".join(output) if isinstance(output, list) else str(output)
        return raw

    def get_file_matches(self, file_path: str, pattern: str) -> FileMatchOutput:
        """Get the lines of a root-owned file that match a pattern.

        Runs: sudo grep -E '<pattern>' <file_path>

        Args:
            file_path (str): Absolute path of the file to search.
            pattern (str): Extended regular expression to search for.

        Returns:
            FileMatchOutput: The parsed matching lines, empty when nothing matches.
        """
        return FileMatchOutput(self.grep_file_with_sudo(file_path, pattern))

    def read_file_as_base64(self, file_path: str) -> str:
        """Read a file and return its content as base64-encoded string.

        Args:
            file_path (str): Path to the file to read.

        Returns:
            str: Base64-encoded content of the file.
        """
        output = self.ssh_connection.send(f"base64 -w0 {file_path}")
        self.validate_success_return_code(self.ssh_connection)
        return "".join(output).strip() if isinstance(output, list) else output.strip()

    def path_exists(self, path: str) -> bool:
        """Return whether the given path exists on the host.

        'ls -d' is run against the path and its result is turned into an EXISTS or MISSING token so
        that the result can be read without depending on the exit code of the ssh call.

        Args:
            path (str): the path to check.

        Returns:
            bool: True when the path exists, False otherwise.
        """
        output = self.ssh_connection.send(f"ls -d {shlex.quote(path)} 2>/dev/null && echo EXISTS || echo MISSING")
        output_text = "\n".join(output) if isinstance(output, list) else output
        return "EXISTS" in output_text
