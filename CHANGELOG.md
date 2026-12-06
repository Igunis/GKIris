# Changelog

## 0.3.0 - 2026-12-06

The first tagged release of GKIris.

### Highlights

- Indexes Android kernel source and identifies supported system-call and driver interfaces.
- Connects source candidates with final `.config`, Kbuild, compilation, AST, and ELF evidence when
  those inputs are available.
- Reports handlers for file operations, ioctl, procfs, sysfs, configfs, sockets, Netlink, block
  devices, sysctl, and related interface families.
- Extracts public endpoint candidates and ioctl command encodings without treating source evidence
  as proof of runtime accessibility.
- Produces structured JSON, CSV inventories, summaries, evidence audits, and optional runtime probe
  reports.
- Includes reviewed evaluation cases for GKI and manufacturer kernel sources, independent lexical
  baselines, and deterministic performance checks.

### Repository changes

- Renamed the project to GKIris and added the project logo.
- Added English and Korean documentation.
- Organized evaluation cases, snapshots, gold data, manual reviews, checks, and tests by role.
- Excluded generated output, caches, local environments, package artifacts, and temporary files
  from Git.

### Known limits

- GKIris is not a vulnerability scanner.
- A source-level registration path does not prove successful initialization or user-space access on
  a running device.
- Build and linkage conclusions require matching artifacts from the analyzed build.
