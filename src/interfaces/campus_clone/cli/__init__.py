"""Read-only interactive selection of MSP, source, and destination scopes for a campus fabric clone.

This package holds the selection step only. It lists MSPs, organizations, and sites through
read-only providers that the composition boundary injects. It never imports another campus clone
package, and it never calls a write function. A completed selection never authorizes a write.
Cloning, the full plan, device and component selection, confirmation, and writes are not available
in this package.
"""
