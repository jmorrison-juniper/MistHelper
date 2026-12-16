"""Constants that bound the device inventory requests and name the claims that the result cannot prove."""

ALL_DEVICE_TYPES = "all"  # Explicit type filter, because the SDK default returns access points only
MAX_PAGE_SIZE = 1000  # Largest page size that Mist accepts for one request
MAX_PAGES = 100  # Hard ceiling on the number of pages that one discovery may read
MAX_RECORDS = 10000  # Hard ceiling on the number of devices that one discovery may accept
NOT_PROVEN_LIMITS: tuple[str, ...] = (
    "consistent snapshot",
    "write authorization",
    "complete dependencies",
    "device-level permission",
)  # Claims that a list of candidate devices cannot prove
