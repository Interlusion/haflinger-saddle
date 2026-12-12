# Releasing

| Meta | Value |
| :- | :- |
| **Date** | 2026-12-12 |
| **Status** | Draft |
| **Author** | loxy (drafted with Claude) |

How a release of Haflinger Saddle is made. A release is a tag, `vX.Y.Z`, on a commit of `main`; what it brings is in the [changelog](../../CHANGELOG.md), and the versions of Haflinger and what it brings that its tests ran with are pinned in `pyproject.toml`.

## Versions

While the app is at 0.x, a release that adds or changes what the app does raises the minor version, `0.5.0` to `0.6.0`, and one that only fixes raises the patch version, `0.6.0` to `0.6.1`. The version is in `haflinger_saddle/__init__.py`, where Frappe reads it.

## The changelog

Each pull request that changes what an operator or a user sees adds its line under "Unreleased" in `CHANGELOG.md`, under Added, Changed, Fixed or Removed, in the operator's words, with the requirement where there is one. A step the update needs beyond `bench update`, such as reading intakes again, goes under "Upgrading".

## The tested versions

The app's dependencies in `pyproject.toml` pin, by exact version, Haflinger and each package it needs that ERPNext's image lacks (ADR-002), so that the tests, the test site's and pytest's, run with the versions of these that a site installs. Dependabot raises them, each after a week, Haflinger only within its minor version: its next minor version is raised by hand after reading its changelog ([development](development.md#updating)); `scripts/check-pins.sh` fails where the packages the app adds to the test site differ from the pins, as when Haflinger needs a new one or ERPNext's image brings one already, and names what to change.

## Making the release

1. A branch `chore/version-X-Y-Z` from `main` with one commit, `chore: version X.Y.Z`: the version in `haflinger_saddle/__init__.py`, and "Unreleased" in `CHANGELOG.md` as `## X.Y.Z (YYYY-MM-DD)` with a new empty "Unreleased" above it.

2. Its pull request merged once the checks pass.

3. The tag, annotated, on the merge commit by its ID, which `git log --merges` names, as another pull request may be merged after it; the version in `haflinger_saddle/__init__.py` at that commit is `X.Y.Z`:

   ```bash
   git switch main && git pull --ff-only
   git tag -a vX.Y.Z -m "Haflinger Saddle X.Y.Z" <merge commit>
   git push origin vX.Y.Z
   ```

4. Those who build benches with the app told of the release, with what its "Upgrading" says.

A fixed version of a pinned package for a vulnerability, as Dependabot proposes it at once, gets a patch release as soon as its pull request is merged: sites get it only with a release. So does a fix for a vulnerability in the app itself, as the next release from `main` ([security policy](../../SECURITY.md)).
