"""Read the owner and access rules of a Windows file in process, without a shell or a module load."""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from pathlib import Path
from typing import Any

from ..sdk import PolicyError

logger = logging.getLogger(__name__)  # Module logger keeps each ACL read traceable.

SE_FILE_OBJECT = 1  # Name the file object type for the security API.
OWNER_SECURITY_INFORMATION = 0x1  # Request the owner SID of the file.
DACL_SECURITY_INFORMATION = 0x4  # Request the discretionary access list of the file.
ACL_SIZE_INFORMATION = 2  # Ask for the access entry count of an access list.
TOKEN_QUERY = 0x0008  # Open the current token only to read its user.
TOKEN_USER = 1  # Select the user SID from the token.
ACCESS_ALLOWED_ACE_TYPE = 0  # Entry that grants the mask to its SID.
ACCESS_DENIED_ACE_TYPE = 1  # Entry that denies the mask to its SID.
ACE_SID_OFFSET = 8  # A 4-byte header and a 4-byte mask precede the SID.
PERMITTED_ACE_TYPES = (ACCESS_ALLOWED_ACE_TYPE, ACCESS_DENIED_ACE_TYPE)  # Refuse every other entry type.

_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)  # Load the security API once for this module.
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # Load the handle and memory API once for this module.
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE  # Keep the pseudo-handle at full pointer width.
_advapi32.OpenProcessToken.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
]  # Pass handles whole.
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]  # Close the token handle at full width.


class AclSizeInformation(ctypes.Structure):
    """Hold the entry count reported for an access list."""

    _fields_ = [  # Match the layout of ACL_SIZE_INFORMATION.
        ("AceCount", wintypes.DWORD),
        ("AclBytesInUse", wintypes.DWORD),
        ("AclBytesFree", wintypes.DWORD),
    ]


class AceHeader(ctypes.Structure):
    """Read the type of one access entry before its layout is used."""

    _fields_ = [  # Match the layout of ACE_HEADER.
        ("AceType", ctypes.c_ubyte),
        ("AceFlags", ctypes.c_ubyte),
        ("AceSize", ctypes.c_ushort),
    ]


class SidAndAttributes(ctypes.Structure):
    """Hold the user SID pointer of a token."""

    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]  # Match SID_AND_ATTRIBUTES.


class TokenUser(ctypes.Structure):
    """Hold the user record of the current token."""

    _fields_ = [("User", SidAndAttributes)]  # Match TOKEN_USER.


class WindowsAclReader:
    """Return the owner, current account, null-DACL state, and access entries of one file."""

    @staticmethod
    def read(path: Path) -> dict[str, Any]:
        """Return the document that the private-access decision checks, or refuse the read."""
        logger.info("Read the Windows owner and access entries of a private backup")  # Mark the security read.
        owner = ctypes.c_void_p()  # Receive the owner SID pointer.
        dacl = ctypes.c_void_p()  # Receive the discretionary access list pointer.
        descriptor = ctypes.c_void_p()  # Receive the buffer that owns both pointers.
        status = _advapi32.GetNamedSecurityInfoW(  # Read the owner and DACL with no command text.
            str(path),
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            ctypes.byref(owner),
            None,
            ctypes.byref(dacl),
            None,
            ctypes.byref(descriptor),
        )
        if status != 0:  # Refuse the read, because a missing answer must not pass.
            logger.error("The Windows security API returned %s for a private backup", status)
            raise PolicyError("Windows backup ownership and access could not be verified.")
        try:  # The descriptor buffer must be released on every path after the read.
            document: dict[str, Any] = {
                "owner": WindowsAclReader.sid_text(owner),  # Convert the owner SID for the comparison.
                "current": WindowsAclReader.current_sid(),  # Name the account that runs this process.
                "null_dacl": not dacl.value,  # A missing DACL grants every account access.
                "rules": WindowsAclReader.rules(dacl),  # Convert each access entry for the comparison.
            }
        finally:
            _kernel32.LocalFree(descriptor)  # Release the buffer that GetNamedSecurityInfoW allocated.
        logger.debug("Read %s Windows access entries for a private backup", len(document["rules"]))
        return document

    @staticmethod
    def sid_text(pointer: ctypes.c_void_p) -> str:
        """Convert one SID pointer to its text form and release the text buffer."""
        text = wintypes.LPWSTR()  # Receive the text form of the SID.
        if not _advapi32.ConvertSidToStringSidW(pointer, ctypes.byref(text)):  # Convert the binary SID.
            raise PolicyError("Windows backup ownership and access could not be verified.")
        try:  # The text buffer must be released after it is copied.
            return str(text.value)
        finally:
            _kernel32.LocalFree(text)  # Release the buffer allocated by the conversion.

    @staticmethod
    def current_sid() -> str:
        """Return the user SID of the token that runs this process."""
        token = wintypes.HANDLE()  # Receive the current process token.
        if not _advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
            raise PolicyError("Windows backup ownership and access could not be verified.")
        try:  # The token handle must close on every path after it opens.
            needed = wintypes.DWORD()  # Receive the buffer size that the token requires.
            _advapi32.GetTokenInformation(token, TOKEN_USER, None, 0, ctypes.byref(needed))
            buffer = ctypes.create_string_buffer(needed.value)  # Allocate the size the token reported.
            if not _advapi32.GetTokenInformation(token, TOKEN_USER, buffer, needed, ctypes.byref(needed)):
                raise PolicyError("Windows backup ownership and access could not be verified.")
            user = ctypes.cast(buffer, ctypes.POINTER(TokenUser)).contents  # Read the user record in place.
            return WindowsAclReader.sid_text(ctypes.c_void_p(user.User.Sid))  # Convert the user SID.
        finally:
            _kernel32.CloseHandle(token)  # Release the token handle.

    @staticmethod
    def rules(dacl: ctypes.c_void_p) -> list[dict[str, Any]]:
        """Convert each access entry of a DACL, and refuse any entry type it does not understand."""
        if not dacl.value:  # A null DACL has no entries, and the caller refuses it separately.
            return []
        info = AclSizeInformation()  # Receive the entry count of the list.
        if not _advapi32.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), ACL_SIZE_INFORMATION):
            raise PolicyError("Windows backup ownership and access could not be verified.")
        rules: list[dict[str, Any]] = []  # Collect one document entry for each access entry.
        for index in range(info.AceCount):  # Visit every access entry in the order that Windows stores it.
            entry = ctypes.c_void_p()  # Receive the pointer to one entry.
            if not _advapi32.GetAce(dacl, index, ctypes.byref(entry)):
                raise PolicyError("Windows backup ownership and access could not be verified.")
            address = entry.value or 0  # Read the entry address as an integer for the layout offsets.
            header = ctypes.cast(entry, ctypes.POINTER(AceHeader)).contents  # Read the type of this entry.
            if header.AceType not in PERMITTED_ACE_TYPES:  # Refuse conditional and audit entries, unproven.
                raise PolicyError("The Windows backup contains an access entry type that cannot be verified.")
            mask = ctypes.c_uint32.from_address(address + 4).value  # Read the rights mask after the header.
            sid = ctypes.c_void_p(address + ACE_SID_OFFSET)  # Locate the SID that follows the mask.
            rules.append(
                {
                    "sid": WindowsAclReader.sid_text(sid),  # Name the account this entry applies to.
                    "allowed": header.AceType == ACCESS_ALLOWED_ACE_TYPE,  # Mark grants separately from denials.
                    "rights": mask,  # Keep the rights mask for the broad-access comparison.
                }
            )
        return rules
