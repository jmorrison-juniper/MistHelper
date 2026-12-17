### Added
- Issue #5087 adds an operator-bound authentication module. It verifies the Mist identity from `/api/v1/self`, keeps one Mist client per operator session, and checks organization privileges. The module is not yet wired into the web portal.
