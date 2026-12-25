#!/usr/bin/python3
"""Publish a release on Launchpad. Needs launchpadlib (python3-launchpadlib).

Create the credentials for the LAUNCHPAD_CREDENTIALS secret:
    launchpad_release.py authorize credentials.txt

Publish a release. What already exists is kept, so it can be repeated:
    launchpad_release.py publish 4.2.0 soundconverter-4.2.0.tar.gz notes.md

Add --dry-run to only show what would be done, without any credentials.
"""

import argparse
import datetime
import os
import sys

from launchpadlib.credentials import Credentials
from launchpadlib.launchpad import Launchpad

PROJECT = "soundconverter"
SERIES = "trunk"


def authorize(args):
    """Let the user allow access in the browser, and write the credentials."""
    credentials = Credentials("soundconverter-release")
    url = credentials.get_request_token(web_root=args.server)
    print(f"Open this page and choose 'Change Non-Private Data':\n\n{url}\n")
    input("Press Enter when done. ")
    credentials.exchange_request_token_for_access_token(web_root=args.server)
    # only readable by the user, and never overwrite another file
    fd = os.open(args.file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(credentials.serialize())
    print(f"Written to {args.file}. Delete it after adding it as a secret.")


def login(args):
    if args.dry_run:
        return Launchpad.login_anonymously(PROJECT, args.server, version="devel")
    serialized = os.environ.get("LAUNCHPAD_CREDENTIALS")
    if not serialized:
        sys.exit("The LAUNCHPAD_CREDENTIALS secret is not set.")
    credentials = Credentials.from_string(serialized)
    return Launchpad(credentials, None, None, args.server, version="devel")


def publish(args):
    with open(args.notes, encoding="utf-8") as file:
        notes = file.read().strip()
    with open(args.tarball, "rb") as file:
        tarball = file.read()
    filename = os.path.basename(args.tarball)

    publish_release(login(args), args.version, filename, tarball, notes, args.dry_run)


def publish_release(launchpad, version, filename, tarball, notes, dry_run=False):
    project = launchpad.projects[PROJECT]
    milestone = project.getMilestone(name=version)
    release = milestone.release if milestone else None

    if milestone is None:
        print(f"creating milestone {version}")
        if not dry_run:
            series = project.getSeries(name=SERIES)
            milestone = series.newMilestone(name=version)

    if release is None:
        print(f"creating release {version}")
        if not dry_run:
            now = datetime.datetime.now(datetime.timezone.utc)
            release = milestone.createProductRelease(date_released=now, changelog=notes)
    else:
        print(f"release {version} already exists")

    # the files have no name, but it is the end of their link
    files = release.files if release else []
    if any(f"/+file/{filename}" in file.self_link for file in files):
        print(f"{filename} already exists")
    else:
        print(f"uploading {filename} ({len(tarball)} bytes)")
        if not dry_run:
            release.add_file(
                filename=filename,
                description="source",
                content_type="application/gzip",
                file_content=tarball,
                file_type="Code Release Tarball",
            )

    if milestone is not None and milestone.is_active:
        print(f"closing milestone {version}")
        if not dry_run:
            milestone.is_active = False
            milestone.lp_save()

    print(f"https://launchpad.net/{PROJECT}/{SERIES}/{version}")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--server", default="production", help="'staging' or 'qastaging' for tests"
    )
    commands = parser.add_subparsers(required=True)

    command = commands.add_parser("authorize")
    command.add_argument("file")
    command.set_defaults(function=authorize)

    command = commands.add_parser("publish")
    command.add_argument("version")
    command.add_argument("tarball")
    command.add_argument("notes")
    command.add_argument("--dry-run", action="store_true")
    command.set_defaults(function=publish)

    args = parser.parse_args()
    args.function(args)


if __name__ == "__main__":
    main()
