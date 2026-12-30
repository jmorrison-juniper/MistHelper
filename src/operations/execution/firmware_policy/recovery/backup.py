"""Save complete settings and verify private backups before any Mist settings change."""

from __future__ import annotations

import ctypes  # Call the Windows file API only in the Windows-only open path
import hashlib
import json
import logging
import os
import re
import stat
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from io import BufferedReader
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..sdk import PolicyError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BackupPin:
    """Pin one completely parsed backup file to its raw bytes and to its canonical record checksum."""

    path: Path
    raw: str  # SHA-256 of each raw byte that the complete parse read
    checksum: str  # Canonical checksum of the records that the parse compared with the saved settings


@dataclass
class BackupProof:
    """Bind a durable recovery file to one unchanged, single-use plan."""

    pin: BackupPin
    records: list[dict[str, Any]] = field(repr=False)
    binding: str = ""
    consumed: bool = False
    lock: Any = field(default_factory=threading.Lock, repr=False, compare=False)
    fingerprint: tuple[int, ...] = field(default=(), repr=False)

    @property
    def path(self) -> Path:
        """Return the one recovery file that the pin names."""
        return self.pin.path  # Keep a single source for the location

    def verify(self, backup: PolicyBackup, records: list[dict[str, Any]], binding: str) -> None:
        """Reject another plan, a consumed proof, changed records, or a changed durable backup."""
        with self.lock:  # Prevent concurrent callers from consuming one prepared operation twice.
            if self.consumed or self.records != records or self.binding != binding:
                raise PolicyError("The recovery proof is consumed or belongs to another plan.")
            if backup.digest(records) != self.pin.checksum:  # A record that changed in memory fails here
                raise PolicyError("The settings backup does not match the original settings.")
            self.fingerprint = backup.reread(self.pin)  # Equal raw bytes prove the records that the parse accepted
            self.consumed = True  # Never reuse a proof after the apply boundary.

    def ensure(self, backup: PolicyBackup) -> None:
        """Require the verified complete recovery file to remain private before each write."""
        try:
            BackupAccess.verify(backup.root, directory=True)
            if not self.consumed or PrivateFile.identity(self.path) != self.fingerprint:  # One handle for both checks
                raise PolicyError("The verified recovery backup changed. Changes can remain.")
        except OSError:
            raise PolicyError("The verified recovery backup is unavailable. Changes can remain.") from None


BACKUP_DIRECTORY = ".firmware-policy-backups"
FILE_ATTRIBUTE_REPARSE_POINT = 0x400  # Windows attribute bit that marks a link or junction
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000  # Open the reparse point itself, not its target
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000  # Allow the open to succeed for a directory, which verification then refuses
GENERIC_READ = 0x80000000  # Request read access only
FILE_SHARE_READ = 0x1  # Let other readers keep reading the backup
FILE_SHARE_WRITE = 0x2  # Keep the sharing mode of the earlier Python open
OPEN_EXISTING = 3  # Open only an existing name, never create one
INVALID_HANDLE_VALUE = (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1  # Windows value for a failed open


SE_FILE_OBJECT = 1  # Object type for a file or directory handle
OWNER_SECURITY_INFORMATION = 0x1  # Request the owner SID
DACL_SECURITY_INFORMATION = 0x4  # Request the discretionary access list
ACCESS_ALLOWED_ACE_TYPE = 0  # Allow ACE whose SID follows the mask
ACCESS_DENIED_ACE_TYPE = 1  # Deny ACE whose SID follows the mask
ACL_SIZE_INFORMATION_CLASS = 2  # Ask GetAclInformation for the ACE count
TOKEN_QUERY = 0x0008  # Right to read the current process token
TOKEN_USER_CLASS = 1  # Ask GetTokenInformation for the account SID
ACE_MASK_OFFSET = 4  # The access mask follows the one-byte type, one-byte flags, and two-byte size
ACE_SID_OFFSET = 8  # The SID follows the header and the access mask


class AclSizeInformation(ctypes.Structure):
    """Mirror the Windows ACL_SIZE_INFORMATION record that holds the ACE count."""

    _fields_ = [  # Three DWORD fields in the order that Windows defines them
        ("AceCount", ctypes.c_uint32),
        ("AclBytesInUse", ctypes.c_uint32),
        ("AclBytesFree", ctypes.c_uint32),
    ]


class WindowsAclReader:
    """Return the owner, the current account, and each DACL rule for one open Windows handle."""

    class Libraries:
        """Load kernel32 and advapi32 once per process, with the argument types that the backup checks need."""

        _instance: WindowsAclReader.Libraries | None = None  # The process-wide pair, created by the first check
        _guard = threading.Lock()  # Keep two first checks from loading the same libraries twice
        kernel: Any  # Kernel32 for file handles, process pseudo handles, and memory release
        advapi: Any  # Advapi32 for security descriptors, SID text, and process tokens

        def __init__(self) -> None:
            """Load both libraries and declare their argument types once."""
            if sys.platform != "win32":
                raise PolicyError("The Windows API libraries are unavailable on this platform.")
            logger.info("Load Windows kernel32 and advapi32 for private backup checks")  # Trace the one-time load
            self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # Load kernel32 with error support
            self.advapi = ctypes.WinDLL("advapi32", use_last_error=True)  # Load advapi32 with error support
            self._declare_prototypes()  # Declare argument types before any check calls these functions
            logger.debug("Loaded Windows kernel32 and advapi32 for private backup checks")  # Confirm the load

        def _declare_prototypes(self) -> None:
            """Declare the argument and return types of each function that the backup checks call."""
            from ctypes import wintypes  # Declare Windows handle types only on Windows

            self.kernel.CreateFileW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.c_void_p,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.c_void_p,
            ]  # Declare each argument so the handle is not truncated
            self.kernel.CreateFileW.restype = ctypes.c_void_p  # Return the handle as a pointer-sized value
            self.kernel.GetCurrentProcess.restype = ctypes.c_void_p  # Keep the pseudo handle at full pointer width
            self.advapi.GetSecurityInfo.restype = ctypes.c_uint32  # Status is a Win32 error code
            self.advapi.GetSecurityInfo.argtypes = [  # Keep the file handle at full pointer width
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            self.advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
            self.advapi.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]

        @classmethod
        def load(cls) -> WindowsAclReader.Libraries:
            """Return the process-wide pair, loading it only on the first call."""
            with cls._guard:  # Serialize the first load when two checks run at the same time
                if cls._instance is None:  # Load only when no pair exists yet
                    cls._instance = cls()  # Construct the pair once for this process
                return cls._instance  # Reuse the same pair for every later check

    @staticmethod
    def read_descriptor(descriptor: int) -> dict[str, Any]:
        """Read the security descriptor of an open CRT descriptor, without a child process."""
        if sys.platform != "win32":
            raise PolicyError("The Windows ACL reader is unavailable on this platform.")
        import msvcrt  # Convert the CRT descriptor to a Windows handle only on Windows

        libraries = WindowsAclReader.Libraries.load()  # Reuse the process-wide kernel32 and advapi32 pair
        kernel = libraries.kernel  # Kernel32 releases the descriptor memory in the finally block
        advapi = libraries.advapi  # Read the security descriptor and token
        handle = msvcrt.get_osfhandle(descriptor)  # Native handle of the already bound file
        owner = ctypes.c_void_p()  # Receives the owner SID pointer
        dacl = ctypes.c_void_p()  # Receives the DACL pointer, which is null for a null DACL
        security = ctypes.c_void_p()  # Receives the descriptor memory that must be freed
        status = advapi.GetSecurityInfo(  # Read owner and DACL from the handle itself
            handle,
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            ctypes.byref(owner),
            None,
            ctypes.byref(dacl),
            None,
            ctypes.byref(security),
        )
        if status != 0:
            logger.error("Windows security descriptor read failed with code %s", status)  # Log the code only
            raise PolicyError("Windows backup ownership and access could not be verified.")
        try:
            return WindowsAclReader.document(advapi, owner, dacl)  # Build the rule document while memory is live
        finally:
            kernel.LocalFree(security)  # Free the descriptor memory that GetSecurityInfo allocated

    @staticmethod
    def document(advapi: Any, owner: ctypes.c_void_p, dacl: ctypes.c_void_p) -> dict[str, Any]:
        """Assemble the owner, current account, null-DACL flag, and rule list from one descriptor."""
        null_dacl = not dacl.value  # A missing DACL grants every account full access
        return {
            "owner": WindowsAclReader.sid_string(advapi, owner.value),  # Owner that the check compares
            "current": WindowsAclReader.current_sid(advapi),  # Account that runs this process
            "null_dacl": null_dacl,  # Reject a null DACL in the caller
            "rules": [] if null_dacl else WindowsAclReader.rules(advapi, int(dacl.value or 0)),  # Every ACE, in order
        }

    @staticmethod
    def sid_string(advapi: Any, sid: int | None) -> str:
        """Convert one binary SID to its S-1-... text form."""
        if not sid:
            raise PolicyError("A Windows backup account identifier is invalid.")
        kernel = WindowsAclReader.Libraries.load().kernel  # Release the text buffer that Windows allocated
        text = ctypes.c_wchar_p()  # Receives the converted SID text
        if not advapi.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
            raise PolicyError("A Windows backup account identifier is invalid.")
        try:
            return str(text.value)  # Copy the text before the buffer is freed
        finally:
            kernel.LocalFree(ctypes.cast(text, ctypes.c_void_p))  # Free the text buffer

    @staticmethod
    def current_sid(advapi: Any) -> str:
        """Return the SID of the account that runs this process."""
        kernel = WindowsAclReader.Libraries.load().kernel  # Current-process pseudo handle and CloseHandle
        token = ctypes.c_void_p()  # Receives the process token handle
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
            raise PolicyError("The Windows account identity is unavailable. Backup access cannot be verified.")
        try:
            needed = ctypes.c_uint32()  # Receives the buffer size for the user record
            advapi.GetTokenInformation(token, TOKEN_USER_CLASS, None, 0, ctypes.byref(needed))  # Size query
            buffer = ctypes.create_string_buffer(needed.value)  # Buffer large enough for TOKEN_USER
            if not advapi.GetTokenInformation(token, TOKEN_USER_CLASS, buffer, needed, ctypes.byref(needed)):
                raise PolicyError("The Windows account identity is unavailable. Backup access cannot be verified.")
            sid = ctypes.c_void_p.from_buffer(buffer).value  # The SID pointer is the first field of TOKEN_USER
            return WindowsAclReader.sid_string(advapi, sid)  # Convert the current account SID to text
        finally:
            kernel.CloseHandle(token)  # Release the process token handle

    @staticmethod
    def rules(advapi: Any, dacl: int) -> list[dict[str, Any]]:
        """Return each allow or deny ACE in order, and refuse any ACE type it cannot evaluate."""
        count_info = AclSizeInformation()  # Receives the number of ACEs in the list
        if not advapi.GetAclInformation(
            ctypes.c_void_p(dacl), ctypes.byref(count_info), ctypes.sizeof(count_info), ACL_SIZE_INFORMATION_CLASS
        ):
            raise PolicyError("The Windows backup access rules are unavailable or invalid.")
        rules: list[dict[str, Any]] = []  # Ordered ACE records for the caller
        for index in range(count_info.AceCount):
            ace = ctypes.c_void_p()  # Receives the pointer to this ACE
            if not advapi.GetAce(ctypes.c_void_p(dacl), index, ctypes.byref(ace)):
                raise PolicyError("The Windows backup access rules are unavailable or invalid.")
            if not ace.value:  # A missing ACE pointer cannot be evaluated
                raise PolicyError("The Windows backup access rules are unavailable or invalid.")
            address = int(ace.value)  # Narrow the pointer to an integer for the memory reads below
            ace_type = ctypes.c_uint8.from_address(address).value  # Read the ACE type from its header
            if ace_type not in (ACCESS_ALLOWED_ACE_TYPE, ACCESS_DENIED_ACE_TYPE):
                raise PolicyError("A Windows backup access rule uses an unsupported type.")  # Fail closed
            mask = ctypes.c_uint32.from_address(
                address + ACE_MASK_OFFSET
            ).value  # Rights that this ACE grants or denies
            sid = WindowsAclReader.sid_string(advapi, address + ACE_SID_OFFSET)  # Trustee of this ACE
            rules.append({"sid": sid, "allowed": ace_type == ACCESS_ALLOWED_ACE_TYPE, "rights": mask})
        return rules


class BackupAccess:
    """Prove platform-specific ownership and private access without changing permissions."""

    @staticmethod
    def identity(status: os.stat_result) -> tuple[int, ...]:
        """Compare file index, size, times, and change time, taken only from one source of stat values."""
        return (status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns)

    @staticmethod
    def open_bound(path: Path, validated: os.stat_result) -> int:
        """Open a descriptor that must still be the validated regular file with one link."""
        descriptor = BackupAccess.open_no_follow(path)  # Open the name without following any link
        bound = False  # Set only after every binding check passes
        try:
            opened = os.fstat(descriptor)  # Status of the handle that the caller will use
            if getattr(opened, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                raise PolicyError("Windows backup access requires verified attributes without reparse points.")
            if (opened.st_dev, opened.st_ino) != (validated.st_dev, validated.st_ino):
                raise PolicyError(
                    "The backup path changed while it was opened."
                )  # A swapped name is not the validated file
            if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
                raise PolicyError("The backup must be a private regular file with one link.")  # Same rule as verify
            bound = True  # Every check passed, so the caller owns the descriptor
        finally:
            if not bound:
                os.close(descriptor)  # Never leak a handle that failed the binding check
        return descriptor

    @staticmethod
    def open_no_follow(path: Path) -> int:
        """Open the name itself, refusing to follow a symbolic link or a reparse point."""
        if sys.platform == "win32":
            return BackupAccess.open_windows_reparse_point(path)  # Open the reparse point, not its target
        if not hasattr(os, "O_NOFOLLOW"):
            raise PolicyError("This platform cannot open a backup without following links. No backup is read.")
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)  # Refuse links and never block on a FIFO
        return os.open(path, flags)  # Read-only open of the checked name

    @staticmethod
    def open_windows_reparse_point(path: Path) -> int:
        """Return a CRT descriptor for the reparse point itself, so the caller can refuse it."""
        if sys.platform != "win32":
            raise PolicyError("The Windows reparse-point open is unavailable on this platform.")
        import msvcrt  # Convert the Windows handle to a descriptor only on Windows

        kernel = WindowsAclReader.Libraries.load().kernel  # Call the documented Windows file API
        flags = FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS  # Open the link itself
        handle = kernel.CreateFileW(
            str(path), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, flags, None
        )  # Read-only open that never follows a reparse point
        if handle in (None, INVALID_HANDLE_VALUE):
            raise ctypes.WinError(ctypes.get_last_error())  # Surface the Windows error as an OSError
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDONLY)  # Hand the same handle to the descriptor API
        except OSError:
            kernel.CloseHandle(handle)  # Release the handle when conversion fails
            raise

    @staticmethod
    def windows_document(path: Path) -> dict[str, Any]:
        """Read the owner, the current account, and the DACL rules from a handle bound to this path."""
        descriptor: int | None = None  # Set only after the no-follow open succeeds
        try:
            descriptor = BackupAccess.open_no_follow(path)  # Open the reparse point itself, never its target
            return WindowsAclReader.read_descriptor(descriptor)  # Read the ACL from that same handle
        except OSError:
            raise PolicyError("Windows backup ownership and access could not be verified.") from None
        finally:
            if descriptor is not None:
                os.close(descriptor)  # Release the handle after the single read

    @staticmethod
    def windows(path: Path, descriptor: int | None = None) -> None:
        """Permit only the current owner, SYSTEM, the local Administrators group, and OWNER RIGHTS."""
        logger.info("Verify Windows private backup ownership and access")
        if descriptor is None:  # A path check, for example of a directory, opens its own handle
            document = BackupAccess.windows_document(path)
        else:  # The caller holds a handle, so the access list must come from that same file
            document = WindowsAclReader.read_descriptor(descriptor)
        current = BackupAccess.sid(document.get("current"))
        if document.get("owner") != current or document.get("null_dacl") is not False:
            raise PolicyError("The Windows backup has another owner or unrestricted access.")
        rules = document.get("rules")
        if not isinstance(rules, list) or not 1 <= len(rules) <= 4096:
            raise PolicyError("The Windows backup access rules are unavailable or invalid.")
        # OWNER RIGHTS (S-1-3-4) applies only to the owner, which the check above proves is the current account.
        for rule in rules:
            BackupAccess.windows_rule(rule, {current, "S-1-5-18", "S-1-5-32-544", "S-1-3-4"})
        logger.debug("Verified %s Windows private backup access rules", len(rules))

    @staticmethod
    def windows_rule(rule: Any, permitted: set[str]) -> None:
        """Reject malformed rules and every nonprivileged account access grant."""
        if not isinstance(rule, dict) or set(rule) != {"sid", "allowed", "rights"}:
            raise PolicyError("A Windows backup access rule is invalid.")
        sid = BackupAccess.sid(rule["sid"])
        allowed, rights = rule["allowed"], rule["rights"]
        if not isinstance(allowed, bool) or not isinstance(rights, int) or isinstance(rights, bool):
            raise PolicyError("A Windows backup access rule has invalid rights.")
        if not 0 <= rights <= 0xFFFFFFFF or (allowed and rights and sid not in permitted):
            raise PolicyError("The Windows backup permits access from another account.")

    @staticmethod
    def sid(value: Any) -> str:
        """Require an untranslated security identifier before an access comparison."""
        if not isinstance(value, str) or not re.fullmatch(r"S-\d+(?:-\d+){1,15}", value):
            raise PolicyError("A Windows backup account identifier is invalid.")
        return value

    @staticmethod
    def shape(status: os.stat_result, directory: bool = False) -> None:
        """Refuse a wrong type, a second link, or a reparse point from the status values alone."""
        expected = stat.S_ISDIR(status.st_mode) if directory else stat.S_ISREG(status.st_mode)
        if not expected or (not directory and status.st_nlink != 1):
            raise PolicyError("The backup must be a private regular file with one link.")
        if sys.platform == "win32":
            attributes = getattr(status, "st_file_attributes", stat.FILE_ATTRIBUTE_REPARSE_POINT)
            if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise PolicyError("Windows backup access requires verified attributes without reparse points.")

    @staticmethod
    def verify(
        path: Path, directory: bool = False, status: os.stat_result | None = None, descriptor: int | None = None
    ) -> None:
        """Require an owned private directory or an owned regular file with one link."""
        status = path.lstat() if status is None else status
        BackupAccess.shape(status, directory)  # Check the type and the links before the owner and the access
        if sys.platform == "win32":
            BackupAccess.windows(path, descriptor)  # Read the access list from the handle of the caller, if it has one
        elif status.st_uid != os.getuid() or status.st_mode & 0o077:
            raise PolicyError("The backup belongs to a different account or permits access from another account.")


@dataclass(frozen=True)
class PrivateRead:
    """Give a reader one verified stream and the identity that must hold for the complete read."""

    stream: BufferedReader
    identity: tuple[int, ...]


class PrivateFile:
    """Check and read one private backup file through one handle, so no change fits between two checks."""

    @staticmethod
    def open(path: Path) -> int:
        """Return one handle that itself proves its type, its single link, its owner, and its private access."""
        validated = path.lstat()  # Status of the checked name before the open
        BackupAccess.shape(validated)  # Refuse a link, a directory, or a device before any open
        descriptor = BackupAccess.open_bound(path, validated)  # Refuse a name that changed during the open
        private = False  # Set only after the owner and access check passes
        try:
            BackupAccess.verify(path, status=os.fstat(descriptor), descriptor=descriptor)  # Ask the open handle
            private = True  # The handle passed every check, so the caller owns it
        finally:
            if not private:
                os.close(descriptor)  # Never leak a handle that failed the access check
        return descriptor

    @staticmethod
    def identity(path: Path) -> tuple[int, ...]:
        """Prove private access and read the identity from one handle, never from two separate opens."""
        descriptor = PrivateFile.open(path)  # The access check passed on this handle
        try:
            return BackupAccess.identity(os.fstat(descriptor))  # Handle values, because path reports can lag
        finally:
            os.close(descriptor)  # Release the handle before the caller continues

    @staticmethod
    @contextmanager
    def reading(root: Path, path: Path) -> Iterator[PrivateRead]:
        """Open one private file, then refuse the read when the file or its name changed meanwhile."""
        BackupAccess.verify(root, directory=True)  # The directory must be private before its file opens
        descriptor = PrivateFile.open(path)  # This handle proves the type, the link, the owner, and the access
        with os.fdopen(descriptor, "rb") as stream:  # The stream owns the handle and closes it
            source = PrivateRead(stream, BackupAccess.identity(os.fstat(descriptor)))  # Identity before the first byte
            yield source  # The caller reads every byte from this one handle
            after = BackupAccess.identity(os.fstat(descriptor))  # Identity after the last byte
            if source.identity != after or PrivateFile.identity(path) != after:  # The name must still hold this file
                raise PolicyError("The backup file changed while it was read.")

    @staticmethod
    def digest(root: Path, path: Path) -> tuple[str, tuple[int, ...]]:
        """Hash every raw byte of one private file and return the identity that held for the read."""
        with PrivateFile.reading(root, path) as source:  # Keep every owner, access, link, and identity check
            raw = hashlib.file_digest(source.stream, "sha256").hexdigest()  # Read the file in bounded chunks
        return raw, source.identity  # The identity is proven only after the block ends without an error


class PolicyBackup:
    """Create a private, unique settings bundle and prove its read-back contents."""

    def __init__(self, data_directory: Path) -> None:
        """Locate the ignored product data root without touching an earlier backup."""
        self.root = data_directory.resolve() / BACKUP_DIRECTORY  # Keep backups inside product data storage.

    @staticmethod
    def digest(records: list[dict[str, Any]]) -> str:
        """Hash canonical complete records so verification detects content changes."""
        try:
            digest = hashlib.sha256(b"[")  # Match the legacy canonical list without aggregate serialization.
            encoder = json.JSONEncoder(sort_keys=True, separators=(",", ":"), allow_nan=False)
            for index, record in enumerate(records):  # Bound serialization to each record.
                if index:
                    digest.update(b",")  # Separate records as the legacy canonical list does
                digest.update(encoder.encode(record).encode("utf-8"))  # One C encode per record, same bytes
            digest.update(b"]")
        except (TypeError, ValueError) as error:
            logger.error("Firmware policy backup contains invalid JSON values: %s", type(error).__name__)
            raise PolicyError("The complete settings cannot be serialized into a valid backup.") from None
        return digest.hexdigest()  # Record integrity without revealing settings.

    def save(self, records: list[dict[str, Any]]) -> BackupPin:
        """Write every target's settings before the workflow can send its first change."""
        logger.info("Save firmware policy backup for %s settings records", len(records))
        document = {  # Retain complete settings, not only the targeted auto-upgrade policy.
            "created_at": datetime.now(UTC).isoformat(),
            "record_count": len(records),
            "sha256": self.digest(records),
            "records": records,
        }
        path = self._create_file(document)  # Exclusive creation preserves every previous backup.
        pin = self.verify(path, records)  # The write alone does not satisfy the backup gate.
        logger.debug("Verified firmware policy backup for %s settings records", len(records))
        return pin  # Later checks compare the raw bytes with this one complete parse.

    def _create_file(self, document: dict[str, Any]) -> Path:
        """Restrict local permissions and flush the unique bundle before verification."""
        try:
            if self.root.is_symlink():
                raise PolicyError("The private backup directory must not be a symbolic link.")
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)  # Do not use public product-output permissions.
            if os.name != "nt":
                self.root.chmod(0o700)  # Restrict this feature-owned private directory.
            BackupAccess.verify(self.root, directory=True)
            path = self.root / f"{uuid4()}.json"  # A new bundle cannot overwrite an earlier backup.
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # Refuse an existing path.
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                BackupAccess.verify(path)
                json.dump(document, stream, sort_keys=True, allow_nan=False)  # Serialize full settings privately.
                stream.flush()  # Send the complete JSON to the operating system.
                os.fsync(stream.fileno())  # Flush the file before any cloud write.
            return path  # The caller must verify the content before using it.
        except (OSError, TypeError, ValueError) as error:
            logger.error("Firmware policy backup write failed: %s", type(error).__name__)
            raise PolicyError("The settings backup could not be written. No settings change is permitted.") from None

    def verify(self, path: Path, expected: list[dict[str, Any]]) -> BackupPin:
        """Parse the complete bundle, compare every original setting and identifier, and pin its raw bytes."""
        logger.info("Verify firmware policy backup for %s settings records", len(expected))
        try:
            if path.is_symlink() or path.parent != self.root:
                raise PolicyError("The backup file is outside the private backup directory.")
            BackupAccess.verify(path)
            from .bundle import BundleFiles  # Defer the dependency because bundles use the backup writer.

            try:
                document = BundleFiles(self).read(path.stem)  # Validate each record and the private descriptor.
            except PolicyError:
                raise PolicyError(
                    "The settings backup could not be verified and does not match the original settings."
                ) from None
            valid = (  # Verify all records, their count, and their canonical checksum.
                document.records == expected and document.checksum == self.digest(expected)
            )
            if not valid:
                raise PolicyError("The settings backup does not match the original settings.")
        except (OSError, TypeError, ValueError) as error:
            logger.error("Firmware policy backup read failed: %s", type(error).__name__)
            raise PolicyError("The settings backup could not be verified. No settings change is permitted.") from None
        logger.debug("Verified %s complete settings backup records", len(expected))
        return BackupPin(path, document.raw, document.checksum)  # Bind the bytes that this one parse accepted

    def reread(self, pin: BackupPin) -> tuple[int, ...]:
        """Require the pinned raw bytes again, because equal bytes prove equal records without a second parse."""
        logger.info("Read the pinned firmware policy backup again")  # Mark the start of one complete raw read
        if pin.path.parent != self.root:  # A pin can never move the check to another directory
            raise PolicyError("The backup file is outside the private backup directory.")
        try:
            raw, identity = PrivateFile.digest(self.root, pin.path)  # Repeat every access, link, and identity check
        except OSError as error:
            logger.error("Firmware policy backup read failed: %s", type(error).__name__)  # Name the type only
            raise PolicyError("The settings backup could not be verified. No settings change is permitted.") from None
        if raw != pin.raw:  # One changed byte refuses the operation
            raise PolicyError("The settings backup does not match the original settings.")
        logger.debug("Matched the raw bytes of the pinned firmware policy backup")  # Report the result without a value
        return identity  # The apply stage compares each later write with this identity
