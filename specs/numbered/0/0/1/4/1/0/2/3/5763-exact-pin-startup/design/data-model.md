# Data Model: Preserve Exact Dependency Pins

This feature adds no stored records or schema.

The dependency check uses these existing values:

- **Requirement**: A package name and its version rule from `requirements.txt`.
- **Installed package**: A package name and its installed version.
- **Upgrade decision**: Whether startup skips a latest-version upgrade, attempts a repair, or keeps the existing flexible-requirement behavior.

An exact pin protects an installed package only when its version meets the requirement.
