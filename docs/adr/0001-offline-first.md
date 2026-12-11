# ADR-0001: Offline-first capture and processing

- **Status:** Accepted
- **Decision:** The phone captures autonomously and processing occurs later on the workstation. No live server, gRPC or remote backend is required.

## Context

The project must work during pedestrian walks without relying on mobile coverage or a network-connected workstation. The compute-intensive stages are naturally suited to deferred processing.

## Consequences

- UCP must be self-contained and recoverable.
- The phone must receive reference map data before capture.
- Map updates are transferred as explicit packages.
- Transfer and import are asynchronous/manual operations.
- No real-time remote monitoring is available in the first version.
