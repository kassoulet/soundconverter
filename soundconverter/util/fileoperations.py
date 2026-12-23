#!/usr/bin/python3
#
# SoundConverter - GNOME application for converting between audio formats.
# Copyright 2004 Lars Wirzenius
# Copyright 2005-2025 Gautier Portet
# Copyright 2020-2025 Sezanzeb
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; version 3 of the License.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA 02111-1307
# USA

import os
import re
import urllib.error
import urllib.parse
import urllib.request

from gi.repository import Gio, GLib

from soundconverter.interface.mainloop import gtk_iteration
from soundconverter.util.logger import logger


def unquote_filename(filename):
    """Transform an URL encoded filename to a non-encoded one.

    E.g. '%20' will be changed to ' '
    """
    return urllib.parse.unquote(str(filename))


def beautify_uri(uri):
    """Convert an URI to a normal path.

    Also returns the prefix, for example 'file://'"""
    match = split_uri(uri)
    if match[0] is not None:
        # take the path part from the uri
        path = match[1]
        path = unquote_filename(path)
    else:
        # no uri, take as is, return any existing %20 strings without
        # modifying them.
        path = uri
    return path


def vfs_walk(uri, parents=()):
    """Similar to os.path.walk, but with Gio.

    uri -- the base folder uri.
    parents -- ids of the folders that are being walked, to detect symlink loops
    return a list of uri.
    """
    filelist = []

    try:
        folder_id = vfs_file_id(uri)
        if folder_id is not None:
            if folder_id in parents:
                logger.debug(f"not following recursive link: '{uri}'")
                return filelist
            parents = (*parents, folder_id)

        # Only ask for what is needed, others may require to read each file.
        # Symlinks are followed.
        dirlist = Gio.file_parse_name(uri).enumerate_children(
            f"{Gio.FILE_ATTRIBUTE_STANDARD_NAME},{Gio.FILE_ATTRIBUTE_STANDARD_TYPE}",
            Gio.FileQueryInfoFlags.NONE,
            None,
        )

        for file_info in dirlist:
            file_type = file_info.get_file_type()
            child_uri = dirlist.get_child(file_info).get_uri()

            if file_type == Gio.FileType.DIRECTORY:
                filelist.extend(vfs_walk(child_uri, parents))
                gtk_iteration()

            if file_type == Gio.FileType.REGULAR:
                filelist.append(child_uri)

    except Exception as e:
        # this is impossible to write unittests for, because this only happens
        # when the owner of this directory is e.g. root
        logger.error('Failed to walk "%s": "%s"', uri, e)

    return filelist


def vfs_getparent(path):
    """Get folder name."""
    gfile = Gio.file_parse_name(path)
    return gfile.get_parent()


def vfs_unlink(filename):
    """Delete a gnomevfs file."""
    gfile = Gio.file_parse_name(filename)
    return gfile.delete(None)


def vfs_file_id(uri):
    """Get a string that identifies a file, however its path is written.

    Returns None if the file doesn't exist or the backend has no such thing.
    """
    try:
        info = Gio.file_parse_name(uri).query_info(
            Gio.FILE_ATTRIBUTE_ID_FILE, Gio.FileQueryInfoFlags.NONE, None
        )
    except GLib.Error:
        return None
    return info.get_attribute_string(Gio.FILE_ATTRIBUTE_ID_FILE)


def vfs_is_same_file(uri_a, uri_b):
    """Check if both URIs lead to the same file."""
    if Gio.file_parse_name(uri_a).equal(Gio.file_parse_name(uri_b)):
        return True
    file_id = vfs_file_id(uri_a)
    return file_id is not None and file_id == vfs_file_id(uri_b)


def vfs_rename(original, newname, overwrite=False):
    """Rename a gnomevfs file."""
    gforiginal = Gio.file_parse_name(original)
    gfnew = Gio.file_parse_name(newname)
    if not gfnew.get_parent().query_exists(None):
        fgnew_uri = gfnew.get_parent().get_uri()
        logger.debug(f"Creating folder: '{fgnew_uri}'")
        Gio.File.make_directory_with_parents(gfnew.get_parent(), None)
    flags = Gio.FileCopyFlags.OVERWRITE if overwrite else Gio.FileCopyFlags.NONE
    gforiginal.move(gfnew, flags, None, None, None)


def vfs_exists(filename):
    """Check if file or URI exists."""
    if not is_uri(filename):
        # gio does not support relative path syntax
        filename = os.path.realpath(filename)
    gfile = Gio.file_parse_name(filename)
    return gfile.query_exists(None)


def split_uri(uri):
    """Match a regex to the uri that results in:

    [0]: scheme and authority, might be None if not an uri
    [1]: filename. This still has to be unquoted!
    """
    if not isinstance(uri, str):
        raise ValueError(f"cannot split {type(uri)} {uri}")

    match = re.match(r"^([a-zA-Z]+://([^/]+?)?)?(/.*)", uri)
    if match is None:
        # not an uri
        return None, uri
    return match[1], match[3]


def is_uri(uri):
    return split_uri(uri)[0] is not None


def filename_to_uri(filename, prefix="file://"):
    """Convert a filename to a valid uri.

    Parameters
    ----------
    filename : string
        Filename can be a relative or absolute path, or an URI. If an URI,
        only characters that are not escaped yet will be escaped.
    prefix : string
        for example 'file://'
    """
    match = split_uri(filename)
    if match[0]:
        # it's an URI! For file:// URIs, be consistent with Gio's vfs_walk
        # which leaves '(' and ')' unescaped. Use quote with safe="()/" to
        # keep parentheses plain while still encoding other chars like "'".
        # For non-file URIs (ssh, ftp, etc.) keep original quoting to preserve
        # authority/port strings like "another-port" used in tests.
        if match[0].startswith("file://"):
            filename = unquote_filename(match[1])
            # safe "/" and "()" to leave parens plain (matches Gio), others encoded
            return match[0] + urllib.parse.quote(filename, safe="/()")
        # fallback to urllib quoting (preserves non-file scheme/authority)
        filename = unquote_filename(match[1])
        return match[0] + urllib.parse.quote(filename)
    # convert to absolute path
    filename = os.path.realpath(filename)
    # Use quote with safe "()" to leave parentheses plain, matching Gio's
    # vfs_walk encoding, while still encoding "'" and "#" etc.
    # This keeps NTFS handling consistent without needing Gio.
    return prefix + urllib.parse.quote(filename, safe="/()")


# GStreamer gnomevfssrc helpers


def vfs_encode_filename(filename):
    return filename_to_uri(filename)


def file_encode_filename(filename):
    return Gio.get_local_path_from_uri(filename).replace(" ", r"\ ")
