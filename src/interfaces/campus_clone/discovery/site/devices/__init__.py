"""Read-only site device inventory, split into schema, rules, behavior, and a wiring root.

The `schema` package holds immutable data shapes and constants. The `rules` package holds checks
that behavior modules call. The `behavior` package holds the page validator, the paged inventory
reader, and the selection resolver. Behavior modules never import each other. The `wiring` module
is the only place that connects them to the Mist SDK.

Import the concrete names from the submodule that defines them.
"""
