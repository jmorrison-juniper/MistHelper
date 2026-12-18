"""Read a Windows file security descriptor in process, from an already bound file handle."""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Any

from ..sdk import PolicyError

logger = logging.getLogger(__name__)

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

    @staticmethod
    def read_descriptor(descriptor: int) -> dict[str, Any]:
        """Read the security descriptor of an open CRT descriptor, without a child process."""
        if sys.platform != "win32":
            raise PolicyError("The Windows ACL reader is unavailable on this platform.")
        import msvcrt  # Convert the CRT descriptor to a Windows handle only on Windows

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # Release memory that Windows allocated
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)  # Read the security descriptor and token
        handle = msvcrt.get_osfhandle(descriptor)  # Native handle of the already bound file
        owner = ctypes.c_void_p()  # Receives the owner SID pointer
        dacl = ctypes.c_void_p()  # Receives the DACL pointer, which is null for a null DACL
        security = ctypes.c_void_p()  # Receives the descriptor memory that must be freed
        advapi.GetSecurityInfo.restype = ctypes.c_uint32  # Status is a Win32 error code
        advapi.GetSecurityInfo.argtypes = [  # Keep the file handle at full pointer width
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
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
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # Release the text buffer that Windows allocated
        text = ctypes.c_wchar_p()  # Receives the converted SID text
        advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
        if not advapi.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
            raise PolicyError("A Windows backup account identifier is invalid.")
        try:
            return str(text.value)  # Copy the text before the buffer is freed
        finally:
            kernel.LocalFree(ctypes.cast(text, ctypes.c_void_p))  # Free the text buffer

    @staticmethod
    def current_sid(advapi: Any) -> str:
        """Return the SID of the account that runs this process."""
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # Current-process pseudo handle and CloseHandle
        advapi.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        kernel.GetCurrentProcess.restype = ctypes.c_void_p  # Keep the pseudo handle at full pointer width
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
